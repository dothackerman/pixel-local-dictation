import functools
import os
from pathlib import Path
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OLD, NEW = 'throwaway-old-71', 'throwaway-new-83'
QUICK_JVM = '-XX:TieredStopAtLevel=1 -XX:+UseSerialGC -Duser.language=en'


UNREADABLE = ('back\\slash-71', ' leading-space', 'umlaut-ä-71', 'tab\tinside-71')


def environment(**more):
    return {**os.environ, 'JAVA_TOOL_OPTIONS': f'{os.environ.get("JAVA_TOOL_OPTIONS", "")} {QUICK_JVM}', **more}


def java(password, *command):
    return subprocess.run([str(part) for part in command], env=environment(PASSWORD=password),
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)


FAILING_REPLACE = '''
import os, runpy, sys
script, failing = sys.argv[1], [int(number) for number in sys.argv[2].split(',')]
replace, calls = os.replace, []


def faulty(source, target):
    calls.append(target)
    if len(calls) in failing:
        raise OSError(f'injected at replace {len(calls)}')
    return replace(source, target)


os.replace = faulty
sys.argv = [script]
runpy.run_path(script, run_name='__main__')
'''


@functools.cache
def throwaway_keystore():
    with tempfile.TemporaryDirectory() as directory:
        keystore = Path(directory) / 'release.jks'
        made = java(OLD, 'keytool', '-genkeypair', '-storetype', 'PKCS12', '-keystore', keystore, '-alias',
                    'dictation', '-keyalg', 'RSA', '-keysize', '2048', '-dname', 'CN=throwaway',
                    '-storepass:env', 'PASSWORD')
        assert made.returncode == 0, made.stdout + made.stderr
        return keystore.read_bytes()


class Signing:
    def __init__(self, base):
        self.home, self.repo = base / 'home', base / 'repo'
        self.keystore = self.home / '.keys/pixel-dictation/release.jks'
        self.values = self.repo / 'local.properties'
        self.keystore.parent.mkdir(parents=True)
        shutil.copytree(ROOT / 'tools/signing', self.repo / 'tools/signing')
        self.environment = environment(HOME=str(self.home))
        self.keystore.write_bytes(throwaway_keystore())
        self.values.write_text(self.lines(OLD))
        self.values.chmod(0o600)

    def lines(self, password):
        return (f'sdk.dir=/sdk\ndictation.keystore={self.keystore}\ndictation.keyAlias=dictation\n'
                f'dictation.keystorePassword={password}\n')

    def opens(self, password, keystore=None):
        return java(password, 'keytool', '-list', '-keystore', keystore or self.keystore,
                         '-storepass:env', 'PASSWORD').returncode == 0

    def signs(self, password, keystore=None):
        jar = self.home / 'probe.jar'
        with zipfile.ZipFile(jar, 'w') as archive:
            archive.writestr('probe.txt', 'probe')
        return java(password, 'jarsigner', '-keystore', keystore or self.keystore,
                         '-storepass:env', 'PASSWORD', '-keypass:env', 'PASSWORD', jar, 'dictation').returncode == 0

    def watched(self, fail_on='', first=''):
        shim = self.home / 'bin/keytool'
        shim.parent.mkdir(exist_ok=True)
        shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.home}/argv.log"\n'
                        f'[ "$1" = "{fail_on}" ] && exit 1\n{first}\nexec "{shutil.which("keytool")}" "$@"\n')
        shim.chmod(0o755)
        return {**self.environment, 'PATH': f'{shim.parent}{os.pathsep}{os.environ["PATH"]}'}

    def state_of_keys(self):
        return {str(p.relative_to(self.home)): p.read_bytes() if p.is_file() else None
                for p in self.keystore.parent.rglob('*')}

    def state(self):
        return self.state_of_keys(), self.values.read_bytes(), list(self.repo.glob('local.properties.*'))

    @property
    def command(self):
        return str(self.repo / 'tools/signing/rotate_signing_password.py')

    def backups(self):
        return [path for path in self.keystore.parent.iterdir() if path != self.keystore]

    def on_terminal(self, *answers, environment=None):
        pid, terminal = pty.fork()
        if not pid:
            os.execve(sys.executable, [sys.executable, self.command], environment or self.environment)
        shown, waiting = b'', list(zip((b'Old password: ', b'New password: ', b'Repeat new password: '), answers))
        while select.select([terminal], [], [], 60)[0]:
            try:
                chunk = os.read(terminal, 4096)
            except OSError:
                break
            if not chunk:
                break
            shown += chunk
            if waiting and shown.endswith(waiting[0][0]):
                os.write(terminal, waiting.pop(0)[1])
        os.close(terminal)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), shown

    def rotate(self, *answers, environment=None, failing_replaces=(), stdout=subprocess.PIPE):
        command = [sys.executable, self.command]
        if failing_replaces:
            command = [sys.executable, '-c', FAILING_REPLACE, self.command, ','.join(map(str, failing_replaces))]
        return subprocess.run(command, input=''.join(answer + '\n' for answer in answers), stdout=stdout,
                              stderr=subprocess.PIPE, text=True, env=environment or self.environment, timeout=120)


class SigningTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.signing = Signing(Path(directory.name))


def fingerprint(signing, password):
    listed = java(password, 'keytool', '-list', '-v', '-keystore', signing.keystore, '-alias', 'dictation',
                  '-storepass:env', 'PASSWORD')
    return re.search(r'SHA256: ([0-9A-F:]{95})', listed.stdout).group(1)


class RotateTests(SigningTests):
    def test_on_a_terminal_it_rotates_to_the_new_password_only_and_never_shows_or_passes_a_password(self):
        before = fingerprint(self.signing, OLD)
        status, shown = self.signing.on_terminal(*(f'{answer}\n'.encode() for answer in (OLD, NEW, NEW)),
                                                 environment=self.signing.watched())
        self.assertEqual(status, 0, shown)
        arguments = (self.signing.home / 'argv.log').read_text()
        self.assertIn('-importkeystore', arguments)
        for password in (OLD, NEW):
            self.assertNotIn(password.encode(), shown)
            self.assertNotIn(password, arguments)
        self.assertEqual(fingerprint(self.signing, NEW), before)
        self.assertIn(f'certificate fingerprint unchanged: SHA-256 {before}'.encode(), shown)
        backups = self.signing.backups()
        self.assertEqual(len(backups), 1, backups)
        self.assertIn(str(backups[0]).encode(), shown)
        self.assertTrue(self.signing.signs(OLD, backups[0]))
        self.assertTrue(self.signing.opens(NEW))
        self.assertTrue(self.signing.signs(NEW))
        self.assertFalse(self.signing.opens(OLD))
        self.assertFalse(self.signing.signs(OLD))
        self.assertEqual(self.signing.values.read_text(), self.signing.lines(NEW))

    def assert_refused(self, reason, *answers, **options):
        before = self.signing.state()
        result = self.signing.rotate(*answers, **options)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(reason, result.stderr)
        self.assertIn('nothing changed', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(self.signing.state(), before)
        return result.stderr

    def test_a_keystore_it_cannot_read_changes_nothing_and_passes_on_why(self):
        for reason, password, alias in (('password was incorrect', 'not-the-password', 'dictation'),
                                        ('<absent> does not exist', OLD, 'absent')):
            with self.subTest(reason):
                self.signing.values.write_text(self.signing.lines(OLD).replace('Alias=dictation', f'Alias={alias}'))
                stderr = self.assert_refused(reason, password, NEW, NEW)
                for secret in (password, NEW):
                    self.assertNotIn(secret, stderr)

    def test_ctrl_c_or_ctrl_d_at_a_prompt_changes_nothing(self):
        for key in (b'\x03', b'\x04'):
            for typed in ([], [f'{OLD}\n'.encode()]):
                with self.subTest(key=key, prompt=len(typed)):
                    before = self.signing.state()
                    status, shown = self.signing.on_terminal(*typed, key)
                    self.assertEqual(status, 1, shown)
                    self.assertIn(b'nothing changed', shown)
                    self.assertNotIn(b'Traceback', shown)
                    self.assertEqual(self.signing.state(), before)

    def test_two_new_passwords_that_differ_change_nothing(self):
        self.assert_refused('differ', OLD, NEW, NEW + 'x')

    def test_a_failure_while_writing_or_checking_the_new_keystore_changes_nothing(self):
        for step in ('-importkeystore', '-certreq'):
            with self.subTest(step):
                self.assert_refused('keytool failed', OLD, NEW, NEW, environment=self.signing.watched(fail_on=step))

    def test_a_new_keystore_with_another_certificate_changes_nothing(self):
        another = (f'if [ "$1" = -importkeystore ]; then\n'
                   f'  while [ "$1" != -destkeystore ]; do shift; done\n'
                   f'  exec "{shutil.which("keytool")}" -genkeypair -storetype PKCS12 -keystore "$2" -alias dictation'
                   f' -keyalg RSA -keysize 2048 -dname CN=another -storepass:env NEW_PASSWORD\nfi')
        self.assert_refused('fingerprint changed', OLD, NEW, NEW, environment=self.signing.watched(first=another))

    def test_a_failure_to_write_the_signing_values_changes_nothing(self):
        self.signing.repo.chmod(0o500)
        self.addCleanup(self.signing.repo.chmod, 0o700)
        self.assert_refused('local.properties', OLD, NEW, NEW)

    def test_a_failure_to_swap_in_the_new_keystore_changes_nothing(self):
        self.assert_refused('injected at replace 1', OLD, NEW, NEW, failing_replaces=[1])

    def test_a_failure_to_swap_in_the_new_signing_values_changes_nothing(self):
        self.assert_refused('injected at replace 2', OLD, NEW, NEW, failing_replaces=[2])

    def test_when_the_old_keystore_cannot_be_put_back_it_says_what_changed(self):
        result = self.signing.rotate(OLD, NEW, NEW, failing_replaces=[2, 3])
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertNotIn('nothing changed', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertTrue(self.signing.opens(NEW))
        self.assertEqual(self.signing.values.read_text(), self.signing.lines(OLD))
        backup, = self.signing.backups()
        self.assertTrue(self.signing.opens(OLD, backup))
        self.assertIn(str(backup), result.stderr)

    def test_a_failing_report_after_the_swap_says_what_changed(self):
        with open('/dev/full', 'w') as full:
            result = self.signing.rotate(OLD, NEW, NEW, stdout=full)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertNotIn('nothing changed', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertNotIn('Exception ignored', result.stderr)
        self.assertEqual(self.signing.values.read_text(), self.signing.lines(NEW))
        backup, = self.signing.backups()
        self.assertIn(str(backup), result.stderr)

    def test_it_reads_the_values_as_the_build_does_and_keeps_their_form_mode_600_and_worktree_link(self):
        main = self.signing.home / 'main.properties'
        self.signing.values.rename(main)
        self.signing.values.symlink_to(main)
        keystore = os.path.relpath(self.signing.keystore, self.signing.repo / 'app')
        form = (f'sdk.dir=/sdk\n# dictation.keystorePassword=commented\n  dictation.keystore = {keystore}\n'
                'dictation.keyAlias: dictation\ndictation.keystorePassword{}\n')
        old = OLD
        for separator, written, new in ((' = ', ' = ', NEW), ('  ', '  =', '=starts-with-equals-97')):
            with self.subTest(separator):
                main.write_text(form.format(separator + old))
                result = self.signing.rotate(old, new, new)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(main.read_text(), form.format(written + new))
                self.assertEqual(main.stat().st_mode & 0o777, 0o600)
                self.assertTrue(self.signing.values.is_symlink())
                old = new
                for backup in self.signing.backups():
                    backup.unlink()

    def test_a_new_password_that_cannot_work_changes_nothing(self):
        for reason, password in (('at least 6', 'five5'), ('same as the old', OLD),
                                 *(('printable ASCII', password) for password in UNREADABLE)):
            with self.subTest(password):
                self.assert_refused(reason, OLD, password, password)

    def test_without_signing_values_it_names_the_command_that_writes_them(self):
        self.signing.values.unlink()
        result = self.signing.rotate(OLD, NEW, NEW)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('tools/signing/set-signing-password.sh', result.stderr)


class SetPasswordTests(SigningTests):
    def set_password(self, password):
        return subprocess.run(['bash', str(self.signing.repo / 'tools/signing/set-signing-password.sh')],
                              input=f'{password}\n{password}\n', capture_output=True, text=True,
                              env=self.signing.environment, timeout=60)

    def test_it_keeps_a_trailing_space(self):
        result = self.set_password(NEW + ' ')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.signing.values.read_text(), self.signing.lines(NEW + ' '))

    def test_what_the_build_would_misread_changes_nothing(self):
        for password in UNREADABLE:
            with self.subTest(password):
                result = self.set_password(password)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn('printable ASCII', result.stderr)
                self.assertNotIn(password, result.stdout + result.stderr)
                self.assertEqual(self.signing.values.read_text(), self.signing.lines(OLD))

    def test_it_writes_the_signing_values_of_its_checkout_with_mode_600(self):
        self.signing.values.write_text('sdk.dir=/sdk\ndictation.keystorePassword=stale\n')
        self.signing.values.chmod(0o644)
        result = self.set_password(NEW)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.signing.values.read_text(), self.signing.lines(NEW))
        self.assertEqual(self.signing.values.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(NEW, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
