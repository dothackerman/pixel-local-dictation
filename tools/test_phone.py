
from contextlib import redirect_stdout
import fcntl
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

SOURCE = Path(__file__).with_name('phone')
HANG_GUARD_SECONDS = 60
loader = importlib.machinery.SourceFileLoader('phone_module', str(SOURCE))
spec = importlib.util.spec_from_loader(loader.name, loader)
phone = importlib.util.module_from_spec(spec)
loader.exec_module(phone)

RELEASE, APP, TEST = phone.PKG, phone.LAB_APP, phone.TEST
NS = phone.PKG
BUILD = 'commit=' + '1' * 40 + ';hash=' + '2' * 64
LAB, OWNER = 'layout=test;' + BUILD, 'layout=owner;' + BUILD
OTHER_LAB = 'layout=test;commit=' + '3' * 40 + ';hash=' + '4' * 64
LAB_RUN_CLASS = NS + '.labrun.PipelineTest'
LAB_RUN_METHOD = 'savedTakesThroughTheServicePipeline'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def junit_method(test_class, method, *receipts):
    fields = f'INSTRUMENTATION_STATUS: class={test_class}\nINSTRUMENTATION_STATUS: test={method}\n'
    evidence = ''.join(f'INSTRUMENTATION_STATUS: stream={line}\n\nINSTRUMENTATION_STATUS_CODE: 0\n' for line in receipts)
    return fields + 'INSTRUMENTATION_STATUS_CODE: 1\n' + evidence + fields + 'INSTRUMENTATION_STATUS_CODE: 0\n'


VERBS = ('status', 'device', 'app', 'check', 'install', 'push', 'pull', 'run', 'measure', 'logs', 'crash', 'stop',
         'uninstall')
TOPICS = ('visit', 'guided', 'present', 'owner')


def tar_bytes(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w') as archive:
        for path, data in files.items():
            info = tarfile.TarInfo(path)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class FakeDevice:


    def __init__(self):
        self.builds = {}
        self.contents = {}
        self.packages = {RELEASE: {'installed': False, 'versionCode': 12, 'versionName': '1',
                                   'apk_path': '/data/app/r/base.apk', 'uid': 10100,
                                   'granted': ['android.permission.RECORD_AUDIO'], 'pid': None,
                                   'first_install': '2026-10-01 08:00:00', 'last_update': '2026-11-20 08:00:00'},
                         APP: {'installed': False, 'versionCode': 12, 'versionName': '1',
                               'apk_path': '/data/app/x/base.apk', 'uid': 10123, 'granted': ['android.permission.RECORD_AUDIO'],
                               'pid': None, 'first_install': '2026-11-25 08:00:00'},
                         TEST: {'installed': False, 'versionCode': 0, 'versionName': None,
                                'apk_path': '/data/app/y/base.apk', 'uid': 10124, 'granted': [], 'pid': None}}
        for futo in phone.FUTO:
            self.packages[futo] = {'installed': False}
        self.data = {'files/lab/variant.json': b'{}', 'files/lab/encoder.onnx': b'onnx',
                     'files/benchmark/take1.wav': b'RIFF', 'shared_prefs/p.xml': b'<x/>',
                     'no_backup/history/1.json': b'{"text":"lab"}', 'files/dictionary/revision.json': b'[]'}
        self.release_data = {'files/lab/encoder.onnx': b'onnx', 'files/dictionary/revision.json': b'["Oriol"]',
                             'no_backup/history/1.json': b'{"text":"owner"}', 'shared_prefs/settings.xml': b'<s/>'}
        self.fail = set()
        self.ime_state = {'enabled': True, 'selected': False, 'bound': False, 'input_shown': False}
        self.release_ime = {'enabled': True, 'selected': False, 'bound': False, 'input_shown': False}
        self.calls = []
        self.during_run = lambda: None
        self.report = None
        self.summary = 'OK (1 test)\nINSTRUMENTATION_CODE: -1\n'
        self.place(self.build(APP, LAB, True, b'lab app'))
        self.place(self.build(TEST, LAB, True, b'lab tests'))

    def build(self, package, marker, debuggable, content, signer='s'):

        self.builds[sha(content)] = {'package': package, 'versionCode': 0 if package == TEST else 12,
                                     'sha256': sha(content), 'signer': signer, 'permissions': [],
                                     'debuggable': debuggable, 'marker': marker}
        return content

    def place(self, content):

        package = self.builds[sha(content)]['package']
        self.contents[package] = content
        self.packages[package].update(installed=True, sha256=sha(content))

    def run_as(self):
        if not self.packages[APP]['installed']:
            raise phone.Failed('run-as: unknown package: ' + APP)
        if not self.builds[self.packages[APP]['sha256']]['debuggable']:
            raise phone.Failed('run-as: package not debuggable: ' + APP)
        self.calls.append(('run_as', APP))

    def of(self, package):
        return self.release_data if package == RELEASE else self.data

    def attempt(self, call):
        if call in self.fail:
            raise phone.Failed(call + ': transport error')

    def connect(self):
        pass

    def props(self):
        return {p: 'v' for p in phone.PROPS}

    def thermal(self):
        return 0

    def driver_libs(self):
        return ['libOpenCL.so']

    def package(self, pkg):
        if pkg not in self.packages:
            raise phone.Refused('package outside scope')
        return dict(self.packages[pkg])

    def ime(self, of=APP):
        return dict(self.release_ime if of == RELEASE else self.ime_state)

    def inventory(self, rel):
        self.run_as()
        files = {k[len(rel) + 1:]: sha(v) for k, v in self.data.items() if k.startswith(rel + '/')}
        return files or None

    def logcat(self, uid, since=None, crash=False):
        self.calls.append(('logcat', uid, since, crash))
        return 'log for uid %s' % uid

    def device_time(self):
        return '10-21 10:00:00.000'

    def apk_info(self, path):
        return dict(self.builds[sha(Path(path).read_bytes())])

    def install(self, path):
        self.attempt('install')
        content = Path(path).read_bytes()
        package = self.builds[sha(content)]['package']
        self.place(content)
        self.calls.append(('install', package))
        if package == RELEASE:
            self.packages[RELEASE]['last_update'] = '2026-11-25 12:00:00'
        if package in (RELEASE, APP):
            self.of(package).update({'code_cache/startup': sha(content).encode(), 'files/profileInstalled': b'1'})

    def uninstall(self, pkg):
        self.packages[pkg]['installed'] = False
        self.packages[pkg].pop('sha256', None)
        self.calls.append(('uninstall', pkg))
        if pkg == APP:
            self.data = {}

    def stop(self):
        self.calls.append(('stop',))

    def push(self, directory, changed, removed):
        self.run_as()
        self.calls.append(('push', tuple(sorted(changed)), tuple(sorted(removed))))
        for item in removed:
            self.data.pop('files/lab/' + item, None)
        for item in changed:
            self.data['files/lab/' + item] = (Path(directory) / item).read_bytes()

    def tar(self, *rels):
        self.run_as()
        self.calls.append(('tar', *rels))
        files = {k: v for k, v in self.data.items() if any(k == r or k.startswith(r + '/') for r in rels)}
        return tar_bytes(files) if files else b''

    def pull_apk(self, remote, local):
        for pkg, info in self.packages.items():
            if info.get('apk_path') == remote:
                Path(local).write_bytes(self.contents[pkg])
                self.calls.append(('pull_apk', pkg))

    def instrument(self, classes, extras, timeout, stdout):
        self.calls.append(('instrument', classes, tuple(extras)))
        self.attempt('instrument')
        self.data['files/lab/result.json'] = b'{"ok":true}'
        self.during_run()
        default = junit_method(LAB_RUN_CLASS, LAB_RUN_METHOD, f'LAB RUN completed: PipelineTest.{LAB_RUN_METHOD}')
        stdout.write((default if self.report is None else self.report) + self.summary)


class PhoneCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.device = FakeDevice()
        self.phone = phone.Phone(self.device, self.root / 'lab')
        self.model = self.root / 'lab/model'
        self.model.mkdir(parents=True)
        (self.model / 'encoder.onnx').write_bytes(b'onnx')

    def call(self, *argv):
        return phone.dispatch(list(argv), self.phone)

    def apk(self, file_name, package, marker, debuggable, **facts):
        path = self.root / file_name
        path.write_bytes(self.device.build(package, marker, debuggable, file_name.encode(), **facts))
        return str(path)

    def did(self, *kinds):
        return [c for c in self.device.calls if c[0] in kinds]

    def refused(self, expected, *argv):
        with self.assertRaises(phone.Refused) as caught:
            self.call(*argv)
        self.assertIn(expected, str(caught.exception))

    def lab_apks(self, tag='lab', marker=LAB):
        return [self.apk(tag + '-app.apk', APP, marker, True), self.apk(tag + '-test.apk', TEST, marker, True)]

    def release_apk(self, tag='release'):
        return self.apk(tag + '.apk', RELEASE, OWNER, False)

    def with_release_installed(self, tag='release'):

        path = self.release_apk(tag)
        self.device.place(Path(path).read_bytes())
        self.phone.remember([self.device.builds[sha(Path(path).read_bytes())]])
        self.device.calls.clear()
        return path

    def without_lab_app(self):

        for package in (APP, TEST):
            self.device.packages[package]['installed'] = False
            self.device.packages[package].pop('sha256', None)

    def lab_beside_release(self):

        self.with_release_installed()
        self.without_lab_app()
        self.call('install', *self.lab_apks())
        self.device.calls.clear()

class PhoneTests(PhoneCase):
    def test_read_only_verbs_expose_only_our_app_and_allowlisted_facts(self):
        info = self.call('app')
        self.assertEqual(set(info), {'release', 'app', 'test', 'ime', 'futo', 'lab'})
        self.assertEqual((info['release']['layout'], info['app']['layout']), (None, 'test'))
        self.assertEqual(set(info['ime']), {'release', 'lab'})
        for key in ('release', 'app', 'test'):
            self.assertNotIn('apk_path', info[key])
        self.assertEqual(set(info['futo']), set(phone.FUTO))
        device = self.call('device')
        self.assertEqual(set(device['props']), set(phone.PROPS))

    def test_pull_reads_test_output_and_recordings_and_refuses_everything_else(self):
        self.device.data.update({'files/timing-receipts/1.jsonl': b'{}'})
        result = self.call('pull', 'files/lab', 'files/benchmark')
        self.assertEqual(result['files'], 3)
        self.assertTrue((Path(result['path']) / 'files/benchmark/take1.wav').exists())
        single = self.call('pull', 'files/benchmark/take1.wav', '--to', str(self.root / 'one'))
        self.assertEqual(single['files'], 1)
        for bad in ('shared_prefs', 'no_backup/history', 'files/dictionary', 'files/timing-receipts',
                    'files/lab/../../shared_prefs', 'files/../shared_prefs/p.xml', '/files/lab'):
            with self.assertRaises(phone.Refused):
                self.call('pull', bad)

    def test_pull_takes_only_what_was_asked_for_from_the_archive(self):
        self.device.tar = lambda *rels: tar_bytes({'files/lab/a': b'1', 'shared_prefs/settings.xml': b'<owner/>'})
        with self.assertRaises(phone.Refused):
            self.call('pull', 'files/lab', '--to', str(self.root / 'out'))
        self.assertFalse((self.root / 'out').exists())

    def test_push_sends_only_changed_files_and_refuses_symlinks_and_other_targets(self):
        source = self.root / 'src'
        (source / 'fixtures').mkdir(parents=True)
        (source / 'fixtures/continuous.wav').write_bytes(b'RIFF')
        (source / 'encoder-probe.json').write_text('{}')
        (source / 'encoder.onnx').write_bytes(b'onnx')
        result = self.call('push', str(source))
        self.assertEqual((result['outcome'], result['files'], result['sent'], result['removed']), ('pushed', 3, 2, 1))
        self.assertEqual(set(self.device.inventory('files/lab')), {'fixtures/continuous.wav', 'encoder-probe.json', 'encoder.onnx'})

        self.assertEqual(self.call('push', str(source))['outcome'], 'unchanged')
        (source / 'encoder-probe.json').write_text('{"v":2}')
        again = self.call('push', str(source))
        self.assertEqual((again['outcome'], again['sent'], again['removed']), ('pushed', 1, 0))
        self.assertEqual(self.did('push')[-1], ('push', ('encoder-probe.json',), ()))
        with self.assertRaises(phone.Refused):
            self.call('push', str(source), '../shared_prefs')
        with self.assertRaises(phone.Refused):
            self.call('push', str(source), 'dictionary')
        (source / 'leak').symlink_to('/etc/hostname')
        with self.assertRaises(phone.Refused):
            self.call('push', str(source))

    def test_run_records_output_logcat_and_lab_inventory(self):
        result = self.call('run', NS + '.NormalBaselineTest', 'provider=webgpu')
        self.assertEqual(result['outcome'], 'passed')
        self.assertIn('result.json', result['lab'])
        folder = Path(result['path'])
        self.assertTrue((folder / 'meta.json').exists() and (folder / 'logcat.txt').exists())
        self.assertEqual(self.did('instrument'), [('instrument', NS + '.NormalBaselineTest', (('provider', 'webgpu'),))])
        self.assertEqual(self.did('logcat')[0][:2], ('logcat', 10123))
        meta = json.loads((folder / 'meta.json').read_text())
        self.assertEqual(set(meta) >= {'verb', 'ts', 'app_sha256', 'test_sha256', 'lab_sha256'}, True)
        for bad in (['run', 'Foo;rm'], ['run', NS + '.NormalBaselineTest', 'noequals'], ['run', NS + '.NormalBaselineTest', '1bad=x']):
            with self.assertRaises(phone.Refused):
                self.call(*bad)

    def test_check_accepts_or_refuses_apks_without_touching_the_phone(self):
        app = self.apk('app.apk', APP, LAB, True)
        test = self.apk('test.apk', TEST, LAB, True, signer='other')
        with self.assertRaises(phone.Refused):
            self.call('check', app, test)
        test = self.apk('test.apk', TEST, LAB, True)
        result = self.call('check', app, test)
        self.assertEqual([r['package'] for r in result], [APP, TEST])
        self.assertEqual(self.device.calls, [])

    def test_install_refuses_network_permissions_foreign_packages_and_live_keyboard(self):
        app = self.apk('app.apk', APP, LAB, True)
        test = self.apk('test.apk', TEST, LAB, True, signer='other')
        with self.assertRaises(phone.Refused):
            self.call('install', app, test)
        test = self.apk('test.apk', TEST, LAB, True)
        self.device.ime_state['bound'] = True
        with self.assertRaises(phone.Refused):
            self.call('install', app, test)
        self.device.ime_state['bound'] = False
        result = self.call('install', app, test)
        self.assertEqual(result['outcome'], 'installed')
        self.assertEqual(result['app_sha256'], sha(b'app.apk'))
        self.assertEqual(self.did('install'), [('install', APP), ('install', TEST)])

    def test_stop_and_uninstall_gates(self):
        self.device.ime_state['input_shown'] = True
        with self.assertRaises(phone.Refused):
            self.call('stop')
        self.device.ime_state['input_shown'] = False
        self.assertEqual(self.call('stop')['outcome'], 'stopped')
        self.device.ime_state['bound'] = True
        self.refused('lab keyboard is in use', 'uninstall')
        self.device.ime_state['bound'] = False
        self.assertEqual(self.call('uninstall')['outcome'], 'uninstalled')
        self.assertFalse(self.device.packages[APP]['installed'])

    def test_uninstall_removes_only_the_lab_app_and_its_test_package(self):
        self.with_release_installed()
        legacy_test = RELEASE + '.test'
        self.device.packages[legacy_test] = {'installed': True}
        result = self.call('uninstall')
        self.assertEqual(self.did('uninstall'), [('uninstall', TEST), ('uninstall', APP)])
        self.assertTrue(self.device.packages[RELEASE]['installed'])
        self.assertTrue(self.device.packages[legacy_test]['installed'])
        self.assertEqual(result, {'outcome': 'uninstalled', 'release_changed': []})

    def test_unknown_verbs_and_extra_arguments_are_refused(self):
        for argv in (['inspect'], ['status', 'x'], ['pull'], ['restore'], ['logs', 'x'], ['forget', 'a'],
                     ['snapshot', 'a'], ['restore', 'a']):
            with self.assertRaises(phone.Refused):
                self.call(*argv)
        self.assertIn('usage', self.call('help'))

class MarkerTests(PhoneCase):


    REFUSED = {
        'a debuggable build with the owner layout': (RELEASE, OWNER, True, ...),
        'a release build with the test layout': (APP, LAB, False, ...),
        'a 0.2.5-like build: debuggable, no marker': (RELEASE, None, True, None),
        'a release build without a marker': (RELEASE, None, False, ...),
        'a malformed marker': (APP, 'layout=test;commit=abc;hash=def', True, ...),
        'a test APK without a marker': (APP, LAB, True, None),
        'a test APK from another build': (APP, LAB, True, OTHER_LAB),
        'a test APK beside a release build': (RELEASE, OWNER, False, LAB),
        'a lab build under the release package': (RELEASE, LAB, True, LAB),
        'a release build under the lab app package': (APP, OWNER, False, ...),
    }

    def pair(self, case):
        package, app_marker, debuggable, test_marker = self.REFUSED[case]
        apks = [self.apk('app.apk', package, app_marker, debuggable)]
        return apks + ([] if test_marker is ... else [self.apk('test.apk', TEST, test_marker, True)])

    def test_check_refuses_each_disagreement_of_marker_and_build(self):
        for case in self.REFUSED:
            with self.subTest(case), self.assertRaises(phone.Refused):
                self.call('check', *self.pair(case))
        self.assertEqual(self.device.calls, [])

    def test_check_accepts_a_lab_build_with_its_tests_and_a_release_build_alone(self):
        lab = self.call('check', self.apk('app.apk', APP, LAB, True), self.apk('test.apk', TEST, LAB, True))
        self.assertEqual([(i['marker'], i['debuggable']) for i in lab], [(LAB, True), (LAB, True)])
        release = self.call('check', self.apk('release.apk', RELEASE, OWNER, False))
        self.assertEqual([(i['marker'], i['debuggable']) for i in release], [(OWNER, False)])

    def test_install_refuses_each_disagreement_and_installs_nothing(self):
        for case in self.REFUSED:
            with self.subTest(case), self.assertRaises(phone.Refused):
                self.call('install', *self.pair(case))
        self.assertEqual(self.did('install'), [])

    def test_run_needs_no_apk_pull_for_a_build_install_recorded(self):
        self.call('install', self.apk('app.apk', APP, LAB, True), self.apk('test.apk', TEST, LAB, True))
        self.device.calls.clear()
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')
        self.assertEqual(self.did('pull_apk'), [])

    def test_an_installed_build_nobody_recorded_is_read_from_its_pulled_apk_once(self):
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')
        self.assertEqual(self.did('pull_apk'), [('pull_apk', APP), ('pull_apk', TEST)])
        self.device.calls.clear()
        self.call('run', NS + '.NormalBaselineTest')
        self.assertEqual(self.did('pull_apk'), [])


class LabBuildGuardTests(PhoneCase):


    def verbs(self):
        folder = self.root / 'push-source'
        folder.mkdir(exist_ok=True)
        (folder / 'new.json').write_text('{}')
        return {'run': ['run', NS + '.NormalBaselineTest'], 'push': ['push', str(folder)],
                'measure': ['measure', LAB_RUN_CLASS]}

    def assert_all_refused(self, expected):
        before = dict(self.device.data)
        for verb, argv in self.verbs().items():
            with self.subTest(verb):
                with self.assertRaises(phone.Refused) as caught:
                    self.call(*argv)
                self.assertIn(expected, str(caught.exception))
        self.assertEqual(self.did('instrument', 'push'), [])
        self.assertEqual(self.device.data, before)

    def test_refused_without_the_lab_app(self):
        self.without_lab_app()
        self.assert_all_refused('lab app is not installed')

    def test_refused_on_a_0_2_5_like_build(self):
        self.device.place(self.device.build(APP, None, True, b'0.2.5'))
        self.assert_all_refused('no build marker')

    def test_refused_on_the_release_build_without_trying_run_as(self):
        self.device.place(self.device.build(APP, OWNER, False, b'release'))
        self.assert_all_refused('release build')

    def test_refused_when_the_test_package_is_missing_or_from_another_build(self):
        self.device.place(self.device.build(TEST, OTHER_LAB, True, b'other tests'))
        self.assert_all_refused('another build')
        self.device.packages[TEST] = {'installed': False}
        self.assert_all_refused('test package is not installed')

    def test_run_and_measure_are_refused_while_the_keyboard_is_in_use(self):
        self.device.ime_state['bound'] = True
        for argv in (['run', NS + '.NormalBaselineTest'], ['measure', LAB_RUN_CLASS]):
            with self.subTest(argv[0]):
                self.refused('in use', *argv)
        self.assertEqual(self.did('instrument'), [])

    def test_run_and_measure_are_refused_while_the_owner_dictates_on_release(self):
        for active in ('bound', 'input_shown'):
            self.device.release_ime[active] = True
            for argv in (['run', NS + '.NormalBaselineTest'], ['measure', LAB_RUN_CLASS]):
                with self.subTest(active=active, verb=argv[0]):
                    self.refused('dictation keyboard is in use', *argv)
            self.device.release_ime[active] = False
        self.assertEqual(self.did('instrument'), [])
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')

    def test_run_refuses_classes_of_the_lab_run_package(self):
        for classes in (NS + '.labrun.PipelineRun', NS + '.LabTest,' + NS + '.labrun.deep.Trace#collect'):
            with self.subTest(classes):
                with self.assertRaises(phone.Refused) as caught:
                    self.call('run', classes)
                self.assertIn('Lab run', str(caught.exception))
        self.assertEqual(self.did('instrument'), [])
        self.assertEqual(self.call('run', NS + '.labrunner.NotALabRun')['outcome'], 'passed')

    def test_run_allows_changes_outside_the_lab_folder(self):
        changed = {'files/dictionary/revision.json': b'["test"]', 'no_backup/history/2.json': b'{}'}
        self.device.during_run = lambda: self.device.data.update(changed)
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')
        self.assertEqual({path: self.device.data[path] for path in changed}, changed)

    def test_run_keeps_junit_summary_semantics(self):
        self.device.summary = 'OK (0 tests)\nINSTRUMENTATION_CODE: -1\nextra footer\n'
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')


class MeasureTests(PhoneCase):


    def test_measure_refuses_classes_outside_the_lab_run_package(self):
        for classes in (NS + '.NormalBaselineTest', LAB_RUN_CLASS + ',' + NS + '.HistoryProcessTest#x',
                        NS + '.labrunner.NotALabRun', NS + '.labrun', 'Foo;rm'):
            with self.subTest(classes):
                self.refused('', 'measure', classes)
        self.refused('only Lab run classes', 'measure', NS + '.NormalBaselineTest')
        self.assertEqual(self.did('instrument'), [])

    def test_measure_runs_the_classes_with_their_extras_and_copies_nothing(self):
        result = self.call('measure', LAB_RUN_CLASS + '#savedTakesThroughTheServicePipeline', 'label=a')
        self.assertEqual(result['outcome'], 'completed')
        self.assertEqual(self.did('instrument'),
                         [('instrument', LAB_RUN_CLASS + '#savedTakesThroughTheServicePipeline', (('label', 'a'),))])
        self.assertEqual(self.did('tar', 'push'), [])

    def test_inputs_are_refused_not_passed_on(self):
        self.refused('inputs= is gone', 'measure', LAB_RUN_CLASS, 'inputs=files/benchmark')
        self.assertEqual(self.did('instrument'), [])

    def test_runner_selection_arguments_are_refused_for_both_verbs(self):
        for verb, test_class in (('measure', LAB_RUN_CLASS), ('run', NS + '.NormalBaselineTest')):
            for key in ('class', 'testFile', 'package', 'notClass', 'numShards', 'tests_regex', 'runnerBuilder'):
                with self.subTest(verb=verb, key=key):
                    self.refused('runner argument is reserved', verb, test_class, key + '=other')
        self.assertEqual(self.did('instrument'), [])

    def test_every_executed_method_requires_its_own_completion_receipt(self):
        self.device.summary = 'OK (2 tests)\nINSTRUMENTATION_CODE: -1\n'
        first = junit_method(LAB_RUN_CLASS, 'first', 'LAB RUN completed: PipelineTest.first')
        done = 'LAB RUN completed: PipelineTest.second'
        for receipts, expected in (((done,), 'completed'),
                                   ((done, done), 'incomplete'),
                                   (('LAB RUN completed: PipelineTest.first',), 'incomplete'),
                                   (('LAB RUN incomplete: PipelineTest.second: Warning: LAB RUN completed',), 'incomplete'),
                                   (('ordinary output reports ' + done,), 'incomplete'),
                                   ((), 'incomplete')):
            report = first + junit_method(LAB_RUN_CLASS, 'second', *receipts)
            with self.subTest(receipts=receipts):
                self.device.report = report
                result = self.call('measure', LAB_RUN_CLASS)
                self.assertEqual(result['outcome'], expected)
        self.device.report = first + junit_method(LAB_RUN_CLASS, 'second', 'LAB RUN completed: PipelineTest.second')
        self.assertEqual(self.call('measure', LAB_RUN_CLASS + '#first,' + LAB_RUN_CLASS + '#other')['outcome'], 'incomplete')
        self.device.summary = 'INSTRUMENTATION_RESULT: shortMsg=Process crashed.\nINSTRUMENTATION_CODE: 0\n'
        self.assertEqual(self.call('measure', LAB_RUN_CLASS)['outcome'], 'incomplete')

    def test_measure_timeout_preserves_partial_output(self):
        partial = junit_method(LAB_RUN_CLASS, LAB_RUN_METHOD, f'LAB RUN completed: PipelineTest.{LAB_RUN_METHOD}')

        def runner(argv, stdout, stderr, text, timeout, input):
            self.assertEqual(argv[-2], 'shell')
            self.assertIn('am instrument -w -r', argv[-1])
            self.assertEqual(stderr, subprocess.PIPE)
            stdout.write(partial)
            raise subprocess.TimeoutExpired(argv, timeout)

        adapter = phone.Device('/sdk', runner=runner)
        adapter.serial = 'test-serial'
        self.device.instrument = adapter.instrument
        result = self.call('measure', LAB_RUN_CLASS)
        folder = Path(result['path'])
        self.assertEqual(result['outcome'], 'incomplete')
        self.assertEqual(result['lab_runs_completed'], 1)
        self.assertEqual((folder / 'instrumentation.txt').read_text(), partial)
        self.assertIn('timed out', (folder / 'instrumentation-error.txt').read_text())

    def test_the_result_names_the_output_files_never_model_files(self):
        def lab_run():
            self.device.data.update({'files/lab/pipeline.json': b'{}', 'files/lab/issue56/probe.json': b'{}',
                                     'files/lab/variant.json': b'{"changed":1}', 'files/lab/encoder.onnx': b'onnx2'})
        self.device.during_run = lab_run
        result = self.call('measure', LAB_RUN_CLASS)
        self.assertEqual(result['outputs'], ['issue56/probe.json', 'pipeline.json', 'result.json', 'variant.json'])
        folder = Path(result['path'])
        self.assertTrue((folder / 'instrumentation.txt').exists() and (folder / 'logcat.txt').exists())
        self.assertEqual(json.loads((folder / 'meta.json').read_text())['verb'], 'measure')


def run_waiting_status():
    home = sys.argv[1]
    device = FakeDevice()
    device.connect = (Path(home) / 'connected').touch
    phone.Device = lambda sdk: device
    phone.WAIT_INTERVAL = 1
    sys.exit(phone.main(['--home', home, 'status']))


class CallerTests(PhoneCase):
    def setUp(self):
        super().setUp()
        self.main = self.root / 'main'
        (self.main / '.git').mkdir(parents=True)

    def main_call(self, *argv):
        output = io.StringIO()
        with patch.object(phone.subprocess, 'run', side_effect=AssertionError('no git, no subprocess')), \
             patch.object(phone, 'Device', return_value=self.device), \
             patch.object(phone.os, 'umask'), redirect_stdout(output):
            status = phone.main(list(argv))
        return status, output.getvalue()

    def test_device_verbs_keep_state_in_the_named_main_checkout(self):
        status, output = self.main_call('--home', str(self.main), 'app')
        self.assertEqual(status, 0)
        self.assertEqual(json.loads((self.main / 'corpus/lab/last.json').read_text()), json.loads(output))

    def test_last_result_is_replaced_atomically_with_the_lock_held(self):
        state = self.main / 'corpus/lab'
        last = state / 'last.json'
        self.main_call('--home', str(self.main), 'status')
        previous = last.read_text()
        replace = phone.os.replace

        def publish(source, destination):
            self.assertEqual(destination, last)
            self.assertEqual(last.read_text(), previous)
            with (state / '.phone.lock').open() as probe, self.assertRaises(BlockingIOError):
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(Path(source).parent, state)
            self.assertIn('release', json.loads(Path(source).read_text()))
            replace(source, destination)

        with patch.object(phone.os, 'replace', side_effect=publish):
            _, output = self.main_call('--home', str(self.main), 'app')
        self.assertEqual(json.loads(last.read_text()), json.loads(output))
        self.assertEqual(sorted(path.name for path in state.glob('.last-*')), [])

    def test_failed_result_publication_preserves_last_and_cleans_up(self):
        state = self.main / 'corpus/lab'
        last = state / 'last.json'
        self.main_call('--home', str(self.main), 'status')
        previous = last.read_text()
        with patch.object(phone.os, 'replace', side_effect=OSError('cannot publish result')), \
             self.assertRaisesRegex(OSError, 'cannot publish result'):
            self.main_call('--home', str(self.main), 'app')
        self.assertEqual(last.read_text(), previous)
        self.assertEqual(sorted(path.name for path in state.glob('.last-*')), [])
        self.assertEqual(self.main_call('--home', str(self.main), 'app')[0], 0)

    def test_device_verbs_refuse_without_a_main_checkout_named(self):
        worktree = self.root / 'worktree'
        worktree.mkdir()
        (worktree / '.git').write_text('gitdir: ' + str(self.main / '.git/worktrees/w'))
        for home in ([], ['--home', 'main'], ['--home', str(worktree)], ['--home', str(self.root / 'none')]):
            with self.subTest(home=home), self.assertRaises(phone.Refused):
                self.main_call(*home, 'app')
        self.assertEqual(self.device.calls, [])
        self.assertFalse((self.main / 'corpus').exists())

    def test_publishing_the_holder_cannot_overwrite_a_link_target(self):
        state = self.main / 'corpus/lab'
        state.mkdir(parents=True)
        lock = state / '.phone.lock'
        other = self.main / 'other'
        other.write_text('untouched')
        for link, error in [(lock.symlink_to, OSError), (lock.hardlink_to, phone.Refused)]:
            with self.subTest(link=link):
                link(other)
                with self.assertRaises(error):
                    self.main_call('--home', str(self.main), 'status')
                self.assertEqual(other.read_text(), 'untouched')
                lock.unlink()
        self.assertEqual(self.device.calls, [])

    def waiting_status(self):
        script = 'from test_phone import run_waiting_status; run_waiting_status()'
        caller = subprocess.Popen([sys.executable, '-c', script, str(self.main)], cwd=SOURCE.parent,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.addCleanup(caller.communicate, timeout=HANG_GUARD_SECONDS)
        self.addCleanup(caller.kill)
        return caller

    def wait_line(self, caller):
        self.assertTrue(select.select([caller.stderr], [], [], HANG_GUARD_SECONDS)[0], 'no wait line')
        line = caller.stderr.readline().decode()
        self.assertRegex(line, r'^[^\r\x1b?]+\n$')
        self.assertNotIn('[y/n]', line)
        return line.rstrip()

    def test_a_busy_call_reports_progress_then_runs_with_its_own_stdout_and_status(self):
        self.assertEqual(phone.WAIT_INTERVAL, 30)
        state = self.main / 'corpus/lab'
        with phone.phone_lock(state, 'app'):
            caller = self.waiting_status()
            first = self.wait_line(caller)
            self.assertRegex(first, r'^phone busy: app started \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d')
            self.assertIn('waiting is normal, do not run again', first)
            self.assertRegex(self.wait_line(caller), r'^waited [1-9]\d*s: app .* still running$')
            self.assertFalse((self.main / 'connected').exists())
        self.assertRegex(self.wait_line(caller), r'^phone free after \d+s$')
        output, errors = caller.communicate(timeout=HANG_GUARD_SECONDS)
        self.assertEqual((caller.returncode, errors), (0, b''))
        self.assertTrue((self.main / 'connected').exists())
        self.assertEqual(json.loads(output), {'connected': True, 'model': phone.MODEL})
        self.assertEqual(json.loads((state / 'last.json').read_text()), json.loads(output))

    def test_stopping_a_waiter_never_reaches_the_device(self):
        state = self.main / 'corpus/lab'
        with phone.phone_lock(state, 'measure'):
            caller = self.waiting_status()
            self.assertIn('measure started', self.wait_line(caller))
            caller.terminate()
            output, _ = caller.communicate(timeout=HANG_GUARD_SECONDS)
            self.assertEqual((caller.returncode, output), (-signal.SIGTERM, b''))
        self.assertFalse((self.main / 'connected').exists())
        self.assertFalse((state / 'last.json').exists())

    def test_check_and_help_need_no_lock_or_state(self):
        app, test = self.apk('app.apk', APP, LAB, True), self.apk('test.apk', TEST, LAB, True)
        for home in ([], ['--home', str(self.main)]):
            with self.subTest(home=home):
                status, output = self.main_call(*home, 'check', app, test)
                self.assertEqual(status, 0)
                self.assertEqual([i['package'] for i in json.loads(output)], [APP, TEST])
                self.assertIn('status', self.main_call(*home, 'help')[1])
                self.assertIn('2.4 GB', self.main_call(*home, 'help', 'pull')[1])
                self.assertIn('deletes test output', self.main_call(*home, 'push', '--help')[1])
        self.assertEqual(self.device.calls, [])
        self.assertFalse((self.main / 'corpus').exists())

    def test_a_second_home_or_a_caller_flag_is_no_verb(self):
        for argv in (['--home', str(self.main), '--home', str(self.main), 'app'], ['--home', str(self.main), '--caller', 'x']):
            with self.subTest(argv), self.assertRaises(phone.Refused):
                self.main_call(*argv)


class ScriptedRunner:


    def __init__(self, answers):
        self.answers = answers
        self.argv = []

    def __call__(self, argv, capture_output, text, timeout, input=None):
        self.argv.append(argv)
        for key, (code, out, err) in self.answers.items():
            if key in ' '.join(argv):
                return subprocess.CompletedProcess(argv, code, out if text else out.encode(), err if text else err.encode())
        return subprocess.CompletedProcess(argv, 0, '' if text else b'', '' if text else b'')


class AdapterArgvTests(unittest.TestCase):
    def device(self, answers=None):
        runner = ScriptedRunner({'devices': (0, 'List of devices attached\nSERIAL123\tdevice\n', ''),
                                 'ro.product.model': (0, phone.MODEL + '\n', ''), **(answers or {})})
        return phone.Device('/sdk', runner=runner), runner

    def test_every_argv_starts_with_adb_and_serial_and_scopes_to_our_package(self):
        device, runner = self.device({'pm path': (0, 'package:/data/app/x/base.apk\n', ''),
                                      'sha256sum': (0, 'c' * 64 + '  /data/app/x/base.apk\n', ''),
                                      'dumpsys package': (0, 'versionCode=12 versionName=1\n userId=10123\n', ''),
                                      'pidof': (1, '', '')})
        device.package(APP)
        device.logcat(10123, since='10-21 10:00:00.000')
        device.private('ls files/lab')
        for argv in runner.argv[2:]:
            self.assertEqual(argv[:3], ['/sdk/platform-tools/adb', '-s', 'SERIAL123'])
        joined = ['\x00'.join(a) for a in runner.argv]
        self.assertTrue(any('--uid\x0010123' in j for j in joined))
        self.assertTrue(all('run-as %s sh -c' % APP in j for j in joined if 'run-as' in j))
        self.assertFalse(any('logcat' in j and '--uid' not in j and 'crash' not in j for j in joined))

    def test_missing_package_is_an_answer_not_a_failure(self):
        device, runner = self.device({'pm path': (1, '', '')})
        self.assertEqual(device.package(phone.FUTO[1]), {'installed': False})
        self.assertEqual(device.package(TEST), {'installed': False})

    def test_release_version_code_distinguishes_zero_from_unreadable_evidence(self):
        for version_line, version_code in (('versionCode=0 minSdk=36', 0), ('', None),
                                           ('versionCode=unknown', None), ('versionCode=12invalid', None)):
            with self.subTest(version_line=version_line), tempfile.TemporaryDirectory() as state:
                dump = f'  {version_line}\n  appId=10100\n  lastUpdateTime=2026-11-20 08:00:00\n'
                device, runner = self.device({
                    'pm path ' + RELEASE: (0, 'package:/data/app/r/base.apk\n', ''),
                    'dumpsys package ' + RELEASE: (0, dump, ''),
                    'sha256sum': (0, 'c' * 64 + '  /data/app/r/base.apk\n', ''),
                })
                self.assertEqual(version_code, device.package(RELEASE)['versionCode'])
                if version_code is None:
                    with self.assertRaisesRegex(phone.Failed, 'cannot read release versionCode'):
                        phone.dispatch(['uninstall'], phone.Phone(device, Path(state)))
                    self.assertFalse(any('uninstall' in argv for argv in runner.argv))

    def test_uid_is_parsed_from_grapheneos_dump_or_refused_never_guessed_as_root(self):
        answers = {'pm path': (0, 'package:/data/app/x/base.apk\n', ''), 'sha256sum': (0, 'c' * 64 + '  x\n', ''),
                   'pidof': (1, '', '')}
        for dump, expected in (('  versionCode=12\n    appId=10123\n', 10123), ('  versionCode=12\n    userId=10456\n', 10456)):
            device, _ = self.device({**answers, 'dumpsys package': (0, dump, '')})
            self.assertEqual(device.package(APP)['uid'], expected)
        device, _ = self.device({**answers, 'dumpsys package': (0, '  versionCode=12\n  versionName=null\n', '')})
        with self.assertRaises(phone.Failed):
            device.package(APP)
        with self.assertRaises(phone.Refused):
            device.logcat(0)
        with self.assertRaises(phone.Refused):
            device.logcat(None)

    def test_failures_name_the_command_redact_serial_and_adb_path_and_distinguish_from_refusals(self):
        device, runner = self.device({'am force-stop': (1, '', 'error: /sdk/platform-tools/adb SERIAL123 boom')})
        with self.assertRaises(phone.Failed) as caught:
            device.stop()
        self.assertNotIn('SERIAL123', str(caught.exception))
        self.assertNotIn('/sdk/platform-tools', str(caught.exception))
        self.assertTrue(str(caught.exception).startswith('shell am force-stop'))
        with self.assertRaises(phone.Refused):
            device.package('com.other.app')

    def test_two_devices_or_wrong_model_are_rejected_before_any_command(self):
        device, runner = self.device({'devices': (0, 'List of devices attached\nA\tdevice\nB\tdevice\n', '')})
        with self.assertRaises(phone.Failed):
            device.shell('id')
        device, runner = self.device({'ro.product.model': (0, 'Pixel 7\n', '')})
        with self.assertRaises(phone.Refused):
            device.shell('id')
        self.assertEqual(len(runner.argv), 2)

    def test_unauthorized_phone_failure_names_its_state_not_its_serial(self):
        device, runner = self.device({'devices': (0, 'List of devices attached\nSECRET9\tunauthorized\n', '')})
        with self.assertRaises(phone.Failed) as caught:
            device.shell('id')
        message = str(caught.exception)
        self.assertIn('unauthorized', message)
        self.assertIn('USB debugging', message)
        self.assertNotIn('SECRET9', message)

    def test_apk_facts_include_the_build_marker_and_debuggability(self):
        marker = 'layout=test;commit=' + '3' * 40 + ';hash=' + '4' * 64
        entry = ('          E: meta-data (line=108)\n'
                 '            A: http://schemas.android.com/apk/res/android:name(0x01010003)="ch.og.dictation.build" (Raw: "ch.og.dictation.build")\n'
                 '            A: http://schemas.android.com/apk/res/android:value(0x01010024)="%s" (Raw: "%s")\n' % (marker, marker))
        other = ('              E: meta-data (line=155)\n'
                 '                A: http://schemas.android.com/apk/res/android:name(0x01010003)="androidx.startup.X" (Raw: "x")\n'
                 '                A: http://schemas.android.com/apk/res/android:value(0x01010024)="androidx.startup" (Raw: "androidx.startup")\n')
        with tempfile.TemporaryDirectory() as folder:
            sdk, apk = Path(folder) / 'sdk', Path(folder) / 'app.apk'
            (sdk / 'build-tools/37.0.0').mkdir(parents=True)
            for tool in ('aapt2', 'apksigner'):
                (sdk / 'build-tools/37.0.0' / tool).touch()
            apk.write_bytes(b'apk')
            for case, badging_tail, tree, expected in (
                    ('lab build', 'application-debuggable\n', other + entry, (True, marker)),
                    ('release', '', entry.replace('layout=test', 'layout=owner'), (False, marker.replace('test', 'owner'))),
                    ('0.2.5-like', 'application-debuggable\n', other, (True, None))):
                def tools(argv, **_):
                    out = {'badging': "package: name='ch.og.dictation' versionCode='12' versionName='0.2.5'\n" + badging_tail,
                           'xmltree': 'N: android=http://schemas.android.com/apk/res/android\n  E: manifest\n' + tree,
                           'verify': 'Signer #1 certificate SHA-256 digest: ' + 'a' * 64 + '\n'}[argv[2] if 'dump' in argv else argv[1]]
                    return subprocess.CompletedProcess(argv, 0, out, '')
                with self.subTest(case), patch.object(phone.subprocess, 'run', side_effect=tools):
                    info = phone.Device(sdk).apk_info(apk)
                    self.assertEqual((info['debuggable'], info['marker']), expected)

    def test_the_crash_buffer_keeps_the_lab_apps_lines_only(self):
        crash = ('E AndroidRuntime: Process: %s, PID: 1\nE AndroidRuntime: at owner.Frame\n' % RELEASE
                 + '\n'.join('x%d' % i for i in range(50))
                 + '\nE AndroidRuntime: Process: %s:checkpoint_producer, PID: 2\nE AndroidRuntime: at lab.Frame\n' % APP)
        device, _ = self.device({'logcat': (0, crash, '')})
        text = device.logcat(None, crash=True)
        self.assertIn('lab.Frame', text)
        self.assertNotIn('owner.Frame', text)

    def test_tar_validation_rejects_traversal_links_and_foreign_dirs(self):
        requested = ['files/lab']
        self.assertEqual(phone.validate_tar(tar_bytes({'files/lab/a': b'1'}), requested), ['files/lab/a'])
        for path in ('files/lab/../x', '/files/lab/x', 'cache/x', 'shared_prefs/x.xml'):
            with self.subTest(path), self.assertRaises(phone.Refused):
                phone.validate_tar(tar_bytes({path: b''}), requested)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w') as archive:
            link = tarfile.TarInfo('files/lab/link')
            link.type = tarfile.SYMTYPE
            link.linkname = '/etc/passwd'
            archive.addfile(link)
        with self.assertRaises(phone.Refused):
            phone.validate_tar(buffer.getvalue(), requested)

    def test_install_never_downgrades_and_package_facts_hold_the_first_install_time(self):
        dump = '  versionCode=12\n    userId=10123\n    firstInstallTime=2026-10-01 08:00:00\n    lastUpdateTime=2026-11-25 09:00:00\n'
        device, runner = self.device({'pm path': (0, 'package:/data/app/x/base.apk\n', ''), 'pidof': (1, '', ''),
                                      'sha256sum': (0, 'c' * 64 + '  x\n', ''), 'dumpsys package': (0, dump, '')})
        self.assertEqual(device.package(APP)['first_install'], '2026-10-01 08:00:00')
        device.install('/host/app.apk')
        self.assertEqual(runner.argv[-1][3:], ['install', '-r', '/host/app.apk'])

    def test_release_facts_come_from_the_package_manager_and_release_is_never_uninstalled_or_run_as(self):
        dump = ('  versionCode=12\n    userId=10100\n    firstInstallTime=2026-10-01 08:00:00\n'
                '    lastUpdateTime=2026-11-25 09:00:00\n')
        device, runner = self.device({'pm path': (0, 'package:/data/app/r/base.apk\n', ''), 'pidof': (1, '', ''),
                                      'sha256sum': (0, 'c' * 64 + '  x\n', ''), 'dumpsys package': (0, dump, '')})
        facts = device.package(RELEASE)
        self.assertEqual((facts['sha256'], facts['versionCode'], facts['last_update']), ('c' * 64, 12, '2026-11-25 09:00:00'))
        self.assertNotIn('signing', facts)
        self.assertTrue(any(argv[3:] == ['shell', 'dumpsys package ' + RELEASE] for argv in runner.argv))
        for call in (lambda: device.uninstall(RELEASE), lambda: device.uninstall('com.other.app'), lambda: device.ime('com.other.app')):
            with self.assertRaises(phone.Refused):
                call()
        device.private('ls files/lab')
        device.stop()
        joined = [' '.join(argv) for argv in runner.argv]
        self.assertIn('am force-stop ' + APP, joined[-1])
        self.assertFalse(any('run-as %s ' % RELEASE in j for j in joined), 'the lab app is the default')


class LabInstallTests(PhoneCase):


    def setUp(self):
        super().setUp()
        self.release = self.with_release_installed()
        self.without_lab_app()
        self.release_before = (dict(self.device.release_data), dict(self.device.packages[RELEASE]))

    def assert_release_untouched(self):
        self.assertEqual((self.device.release_data, self.device.packages[RELEASE]), self.release_before)
        self.assertNotIn(('run_as', RELEASE), self.device.calls)

    def test_the_lab_app_installs_beside_release_and_copies_nothing(self):
        lab = dict(self.device.data)
        result = self.call('install', *self.lab_apks())
        self.assertEqual(self.did('pull_apk', 'install'), [('install', APP), ('install', TEST)])
        self.assertEqual((result['outcome'], result['release_changed']), ('installed', []))
        self.assertEqual(self.device.data, {**lab, 'code_cache/startup': sha(b'lab-app.apk').encode(),
                                            'files/profileInstalled': b'1'}, 'lab data is left as it is')
        self.assertFalse((self.root / 'lab/visits').exists())
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')
        self.assert_release_untouched()

    def test_a_later_lab_build_goes_over_the_first(self):
        self.call('install', *self.lab_apks())
        self.device.data['no_backup/history/1.json'] = b'{"text":"written by a test"}'
        self.call('install', *self.lab_apks('lab2', OTHER_LAB))
        self.assertEqual(self.device.packages[APP]['sha256'], sha(b'lab2-app.apk'))
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')
        self.assert_release_untouched()

    def test_a_failed_install_leaves_release_alone(self):
        self.device.fail = {'install'}
        with self.assertRaises(phone.Failed):
            self.call('install', *self.lab_apks())
        self.assert_release_untouched()

    def test_a_lab_build_goes_on_only_with_its_test_apk_and_never_as_a_promotion(self):
        app, test = self.lab_apks()
        self.refused('test APK', 'install', app)
        self.refused('--promote', 'install', app, test, '--promote')
        self.assertEqual(self.did('install'), [])

    def test_a_lab_build_on_a_phone_without_release(self):
        self.device.packages[RELEASE] = {'installed': False}
        self.assertEqual(self.call('install', *self.lab_apks())['release_changed'], [])
        self.refused('--promote', 'install', self.release_apk())

    def test_the_lab_app_installs_beside_an_unmarked_build_without_touching_it(self):
        self.device.place(self.device.build(RELEASE, None, True, b'unmarked app'))
        before = (dict(self.device.release_data), dict(self.device.packages[RELEASE]))
        self.assertEqual(self.call('install', *self.lab_apks())['release_changed'], [])
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')
        self.assertEqual((self.device.release_data, self.device.packages[RELEASE]), before)
        self.assertNotIn(('run_as', RELEASE), self.device.calls)

    def test_refused_over_a_release_build_in_the_lab_app_package(self):
        self.device.place(self.device.build(APP, OWNER, False, b'a release build as lab app'))
        self.refused('owner layout', 'install', *self.lab_apks())
        self.assertEqual(self.did('install'), [])


class ReleaseUpdateTests(PhoneCase):


    FACTS = {'uid': 10100, 'first_install': '2026-10-01 08:00:00', 'microphone_granted': True,
             'keyboard_enabled': True, 'keyboard_selected': False}

    def test_release_promotion_refuses_an_installed_apk_without_a_marker(self):
        self.device.place(self.device.build(RELEASE, None, True, b'unmarked app'))
        copy = self.root / 'lab/snapshots/old/snapshot.json'
        copy.parent.mkdir(parents=True)
        copy.write_text('unreadable legacy record')
        release = self.release_apk()
        for flags in ([], ['--promote']):
            with self.subTest(flags=flags):
                self.refused('installed app APK has no build marker', 'install', release, *flags)
        self.assertEqual(self.did('install'), [])
        self.assertNotIn(('run_as', RELEASE), self.device.calls)
        self.assertEqual(copy.read_text(), 'unreadable legacy record')

    def test_another_release_is_a_promotion_and_reports_package_facts(self):
        self.with_release_installed()
        other = self.release_apk('release-2')
        self.refused('--promote', 'install', other)
        self.assertEqual(self.did('install'), [])
        result = self.call('install', other, '--promote')
        self.assertEqual(self.did('install', 'uninstall'), [('install', RELEASE)])
        self.assertEqual((result['promoted'], result['release_sha256']), (True, sha(b'release-2.apk')))
        self.assertEqual((result['facts'], result['facts_before'], result['facts_changed']), (self.FACTS, self.FACTS, []))
        self.assertNotIn(('run_as', RELEASE), self.device.calls)

    def test_package_facts_that_changed_are_named(self):
        self.with_release_installed()
        install = self.device.install

        def update(path):
            install(path)
            self.device.packages[RELEASE].update(granted=[], uid=10999)
            self.device.release_ime['enabled'] = False
        self.device.install = update
        self.assertEqual(self.call('install', self.release_apk('release-2'), '--promote')['facts_changed'],
                         ['keyboard_enabled', 'microphone_granted', 'uid'])

    def test_a_release_update_leaves_the_lab_app_alone(self):
        self.lab_beside_release()
        lab = dict(self.device.data)
        self.call('install', self.release_apk('release-2'), '--promote')
        self.assertEqual(self.device.data, lab)
        self.assertEqual(self.call('run', NS + '.NormalBaselineTest')['outcome'], 'passed')

    def test_a_release_update_is_refused_while_the_dictation_keyboard_is_in_use(self):
        self.with_release_installed()
        self.device.ime_state['bound'] = True
        self.device.release_ime['bound'] = True
        self.refused('dictation keyboard is in use', 'install', self.release_apk('release-2'), '--promote')
        self.device.release_ime['bound'] = False
        self.assertEqual(self.call('install', self.release_apk('release-2'), '--promote')['outcome'], 'installed')


class ReleaseInstalledTests(PhoneCase):


    def setUp(self):
        super().setUp()
        self.release = self.with_release_installed()

    def test_a_release_mark_that_cannot_be_read_fails_instead_of_passing(self):
        for field in ('sha256', 'versionCode', 'last_update'):
            with self.subTest(field):
                self.device.packages[RELEASE][field] = None
                self.without_lab_app()
                with self.assertRaises(phone.Failed) as caught:
                    self.call('install', *self.lab_apks())
                self.assertIn(field, str(caught.exception))
                self.assertEqual(self.did('install'), [])
                self.device.packages[RELEASE][field] = {'sha256': sha(b'release.apk'), 'versionCode': 12,
                                                        'last_update': '2026-11-20 08:00:00'}[field]

    def test_app_reports_release_facts_from_the_package_manager_and_logs_are_the_lab_apps(self):
        info = self.call('app')
        self.assertEqual((info['release']['layout'], info['app']['layout'], info['test']['installed']), ('owner', 'test', True))
        self.assertEqual({key: info['release'][key] for key in ('sha256', 'versionCode', 'last_update')},
                         {'sha256': sha(b'release.apk'), 'versionCode': 12, 'last_update': '2026-11-20 08:00:00'})
        self.assertEqual(self.call('logs')['logs'], 'log for uid 10123')
        self.assertNotIn(('run_as', RELEASE), self.device.calls)

    def test_logs_use_the_release_uid_when_the_lab_app_is_absent(self):
        self.without_lab_app()
        since = '11-20 08:00:00.000'
        uid = self.device.packages[RELEASE]['uid']
        self.assertEqual(self.call('logs', '--since', since)['logs'], 'log for uid %s' % uid)
        self.assertEqual(self.device.calls, [('logcat', uid, since, False)])
        self.device.calls.clear()
        self.device.packages[RELEASE]['installed'] = False
        self.refused('neither the lab app nor release is installed', 'logs')
        self.assertEqual(self.device.calls, [])

    def test_the_same_release_installs_again_and_another_one_only_as_a_promotion(self):
        result = self.call('install', self.release)
        self.assertEqual((result['outcome'], result['promoted']), ('installed', False))
        other = self.release_apk('release-2')
        self.refused('--promote', 'install', other)
        self.assertEqual(self.call('install', other, '--promote')['promoted'], True)
        self.refused('--promote', 'install', self.release)
        fallback = self.call('install', self.release, '--promote')
        self.assertEqual((fallback['promoted'], fallback['release_sha256'], fallback['facts_changed']),
                         (True, sha(b'release.apk'), []))

    def test_a_whole_visit_and_every_other_verb_leave_release_alone(self):
        owner, package = dict(self.device.release_data), dict(self.device.packages[RELEASE])
        self.without_lab_app()
        self.device.data = {}
        source = self.root / 'model-and-fixture'
        shutil.copytree(self.model, source)
        (source / 'fixture.wav').write_bytes(b'RIFF')
        self.call('install', *self.lab_apks())
        for argv in (['push', str(source), '--model'], ['run', NS + '.NormalBaselineTest'], ['pull', 'files/lab'],
                     ['measure', LAB_RUN_CLASS], ['stop'], ['app'], ['logs'], ['crash']):
            with self.subTest(argv[0]):
                self.call(*argv)
        self.assertEqual(self.call('uninstall')['release_changed'], [])
        self.assertNotIn(('run_as', RELEASE), self.device.calls)
        self.assertEqual((self.device.release_data, self.device.packages[RELEASE]), (owner, package))
        self.assertNotIn(RELEASE, [call[1] for call in self.did('install', 'uninstall', 'pull_apk')])


class ModelSafePushTests(PhoneCase):


    def setUp(self):
        super().setUp()
        self.lab_beside_release()
        self.device.data['files/lab/receipts.jsonl'] = b'{"run":1}'
        self.source = self.root / 'src'
        self.source.mkdir()
        (self.source / 'variant.json').write_text('{"v":2}')
        (self.source / 'fixture.wav').write_bytes(b'RIFF')

    def push(self, *flags):
        return self.call('push', str(self.source), *flags)

    def test_a_model_file_the_directory_lacks_is_kept_and_test_output_is_removed(self):
        result = self.push()
        self.assertEqual((result['sent'], result['removed'], result['model_files_kept']), (2, 1, 1))
        self.assertEqual(self.device.inventory('files/lab'),
                         {'variant.json': sha(b'{"v":2}'), 'fixture.wav': sha(b'RIFF'), 'encoder.onnx': sha(b'onnx')})
        self.assertEqual(self.push()['outcome'], 'unchanged')

    def test_overwriting_a_model_file_is_refused_and_nothing_is_sent(self):
        (self.source / 'encoder.onnx').write_bytes(b'another model')
        with self.assertRaises(phone.Refused) as caught:
            self.push()
        self.assertIn('encoder.onnx', str(caught.exception))
        self.assertIn('--model', str(caught.exception))
        self.assertEqual(self.did('push'), [])
        self.assertEqual(self.device.data['files/lab/receipts.jsonl'], b'{"run":1}')

    def test_the_model_flag_overwrites_and_deletes_and_the_kept_copy_recovers(self):
        (self.source / 'encoder.onnx').write_bytes(b'another model')
        self.push('--model')
        self.assertEqual(self.device.data['files/lab/encoder.onnx'], b'another model')
        (self.source / 'encoder.onnx').unlink()
        self.assertEqual(self.push('--model')['model_files_kept'], 0)
        self.assertNotIn('files/lab/encoder.onnx', self.device.data)
        (self.source / 'encoder.onnx').write_bytes(b'onnx')
        self.refused('--model', 'push', str(self.source))
        self.push('--model')
        self.assertEqual(self.device.data['files/lab/encoder.onnx'], b'onnx')

    def test_the_lab_apps_first_model_copy_needs_the_model_flag_and_is_kept_afterwards(self):
        self.device.data.pop('files/lab/encoder.onnx')
        (self.source / 'encoder.onnx').write_bytes(b'onnx')
        self.refused('--model', 'push', str(self.source))
        self.assertEqual(self.push('--model')['sent'], 3)
        (self.source / 'encoder.onnx').unlink()
        self.assertEqual(self.push()['model_files_kept'], 1)
        self.assertEqual(self.device.data['files/lab/encoder.onnx'], b'onnx')

    def test_a_file_outside_the_kept_model_copy_is_not_protected(self):
        (self.source / 'variant.json').write_text('{"v":3}')
        self.assertEqual(self.push()['sent'], 2)
        (self.source / 'variant.json').unlink()
        self.assertEqual(self.push()['removed'], 1)

    def test_push_has_no_target_but_the_lab_folder(self):
        for argv in (['push', str(self.source), 'dictionary'], ['push', str(self.source), '../shared_prefs'], ['push', '--model']):
            with self.assertRaises(phone.Refused):
                self.call(*argv)
        self.assertEqual(self.did('push'), [])


class UsageTests(PhoneCase):
    def page(self, *names):
        return ' '.join(self.call('help', *names)['usage'].split())

    def assert_page_holds(self, name, *texts):
        for text in texts:
            with self.subTest(name=name, text=text):
                self.assertIn(text, self.page(name))

    def test_help_fits_one_screen_and_lists_every_verb_and_topic(self):
        lines = self.call('help')['usage'].splitlines()
        self.assertLessEqual(len(lines), 24)
        self.assertLessEqual(max(map(len, lines)), 80)
        listed = {line.split()[0] for line in lines if line.startswith('  ')}
        self.assertEqual(listed, {*VERBS, *TOPICS})

    def test_help_states_usage_the_call_rules_and_the_exit_statuses(self):
        self.assert_page_holds('help', 'usage: phone', RELEASE, APP, 'alone on its command line',
                               'no pipe or redirect', 'Calls queue', 'corpus/lab/last.json',
                               'install, stop and uninstall ask once', 'Exit status: 0', '3 refused', '1 failed')
        self.assertNotIn('one call at a time', self.page('help'))

    def test_every_verb_and_topic_has_its_own_page_of_one_screen(self):
        pages = [self.call('help', name)['usage'] for name in VERBS + TOPICS]
        self.assertEqual(len(set(pages)), len(pages))
        for name, page in zip(VERBS + TOPICS, pages):
            with self.subTest(name):
                self.assertLessEqual(len(page.splitlines()), 24)
                self.assertLessEqual(max(map(len, page.splitlines())), 100)
        for name, page in zip(VERBS, pages):
            with self.subTest(name):
                self.assertTrue(page.startswith(f'usage: phone {name}'), page)

    def test_warnings_sit_at_the_verb_they_concern(self):
        self.assert_page_holds('push', 'deletes test output in files/lab that DIR lacks', 'pull receipts first',
                               '--model only to push the kept copy', 'when the owner asked for a model change',
                               'corpus/lab/model --model once')
        self.assert_page_holds('pull', 'speech model in files/lab is about 2.4 GB', 'Pull single files',
                               'corpus/lab/pull/', '.prev.jsonl')
        self.assert_page_holds('check', 'right after building', 'without a build marker is never installed or run')
        self.assert_page_holds('measure', 'only when the owner asked for the measurement', 'Reports completed',
                               'files/lab/labrun-inputs', 'ch.og.dictation.labrun')
        self.assert_page_holds('install', '--promote', 'release keyboard', 'Asks once')
        for verb in ('run', 'measure'):
            self.assert_page_holds(verb, 'while either keyboard is in use')

    def test_each_procedure_and_the_owners_work_is_one_help_call(self):
        self.assert_page_holds('visit', 'install APP.apk TEST.apk', 'push DIR', 'until uninstall',
                               'named phone batch', 'device_classes.py')
        self.assert_page_holds('guided', 'GuidedVisitTest', 'steps=A7', 'steps=A8', 'extended=true')
        self.assert_page_holds('present', 'PhoneReadyTest', 'one batched run', 'before asking')
        self.assert_page_holds('owner', 'agents never do', 'Grant the lab app the microphone once',
                               'For keyboard-handoff tests, keep FUTO selected.',
                               'Android\'s on-screen keyboard settings, disable "Local dictation" and enable '
                               '"Local dictation lab"',
                               'Afterwards, enable "Local dictation" and disable "Local dictation lab"')

    def test_the_help_omits_what_is_retired(self):
        pages = ' '.join(self.page(name) for name in ('help', *VERBS, *TOPICS))
        for gone in ('--switch', 'One-time switch', '0.2.5', 'snapshot', 'restore', 'forget', 'allow-uninstall',
                     'fingerprinted', 'inputs=', 'main checkout only', 'files/NAME', 'timing-receipts', ' user '):
            with self.subTest(gone):
                self.assertNotIn(gone, pages)

    def test_a_verb_answers_help_flags_with_its_page_and_touches_nothing(self):
        for verb in VERBS:
            for flag in ('--help', '-h'):
                with self.subTest(verb=verb, flag=flag):
                    self.assertEqual(self.call(verb, flag), self.call('help', verb))
        self.assertEqual(self.device.calls, [])

    def test_an_unknown_help_topic_is_refused(self):
        self.refused('see phone help', 'help', 'inspect')
        self.refused('see phone help', 'help', 'push', 'pull')

    def test_arguments_of_the_lifecycle_verbs(self):
        for argv in (['install'], ['install', '--promote'], ['install', 'a', 'b', 'c'], ['forget', 'a'],
                     ['push'], ['measure'], ['run']):
            with self.subTest(argv), self.assertRaises(phone.Refused):
                self.call(*argv)

    def test_retired_switch_commands_are_refused_before_app_data_access(self):
        for marker, debuggable in ((None, True), (OWNER, False)):
            with self.subTest(marker=marker):
                content = f'release debuggable={debuggable}'.encode()
                self.device.place(self.device.build(RELEASE, marker, debuggable, content))
                self.refused('unknown command', 'snapshot', '--switch', 'old')
                self.refused('unknown command', 'restore', '--switch', 'old')
                self.refused('path outside', 'pull', '--switch', 'files/benchmark')
                self.assertEqual(self.device.calls, [])


if __name__ == '__main__':
    unittest.main()
