import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from datetime import datetime
from pathlib import Path
from unittest import mock

from owner_corpus import store

WRITES = []
WRITING = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
CHANGES = ('os.mkdir', 'os.rename', 'os.remove', 'os.rmdir', 'os.symlink', 'os.link', 'os.truncate', 'os.chmod')
recording = False


def audit(event, args):
    if not recording:
        return
    if event == 'open' and not isinstance(args[0], int) and args[2] & WRITING:
        WRITES.append(args[0])
    elif event in CHANGES:
        WRITES.extend(a for a in args[:2 if event in ('os.rename', 'os.symlink', 'os.link') else 1]
                      if isinstance(a, (str, bytes, os.PathLike)))


sys.addaudithook(audit)


@contextlib.contextmanager
def recorded_writes():
    global recording
    WRITES.clear()
    recording = True
    try:
        yield WRITES
    finally:
        recording = False


def wav_bytes(seconds=0.5):
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b'\x01\x00' * int(16000 * seconds))
    return out.getvalue()


class Workspace(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.batch = self.root / 'batch'
        self.batch.mkdir()
        self.folder = self.root / 'corpus'
        self.corpus = store.OwnerCorpus(self.folder)

    def take(self, name, text='made up words', audio=None, batch=None, **extra):
        batch = batch or self.batch
        batch.mkdir(exist_ok=True)
        (batch / (name + '.wav')).write_bytes(wav_bytes() if audio is None else audio)
        (batch / (name + '.json')).write_text(json.dumps({'text': text, **extra}))


class BatchTests(Workspace):
    def test_hand_copied_takes_are_indexed_with_the_shared_data_model(self):
        self.take('one', 'first made up take', audioSeconds=0.5, outcome='COMMITTED')
        self.take('two', None)
        summary = self.corpus.add_batch(self.batch)
        self.assertEqual((summary.takes_added, summary.takes_present), (2, 0))
        one, two = store.OwnerCorpus(self.folder).takes()
        self.assertEqual((one.id, one.app_transcript), ('one', 'first made up take'))
        self.assertEqual(one.audio.read_bytes(), wav_bytes())
        self.assertEqual(one.state, store.TakeState(model_outputs={}, reference_transcript=None))
        self.assertIsNone(one.take_record)
        self.assertEqual((two.id, two.app_transcript), ('two', None))

    def assert_refused(self, fragment):
        with self.assertRaisesRegex(store.CorpusError, fragment):
            self.corpus.add_batch(self.batch)
        self.assertEqual(self.corpus.takes(), [])
        self.assertFalse((self.folder / 'owner').exists())

    def test_a_truncated_recording_refuses_the_whole_batch(self):
        self.take('good')
        self.take('short', audio=wav_bytes()[:-100])
        self.assert_refused('short.wav')

    def test_anything_in_the_batch_that_would_not_be_stored_refuses_it(self):
        cases = {
            'lone.wav': wav_bytes(),
            'lone.json': b'{"text": "x"}',
            'notes.txt': b'x',
        }
        for name, content in cases.items():
            with self.subTest(name):
                self.take('good')
                (self.batch / name).write_bytes(content)
                self.assert_refused(name)
                (self.batch / name).unlink()
        (self.batch / 'nested').mkdir()
        self.assert_refused('nested')

    def test_a_hidden_name_never_becomes_a_take(self):
        self.take('..')
        self.assert_refused('hidden')

    def test_a_link_in_the_batch_refuses_it(self):
        self.take('good')
        (self.root / 'elsewhere.wav').write_bytes(wav_bytes())
        (self.batch / 'good.wav').unlink()
        (self.batch / 'good.wav').symlink_to(self.root / 'elsewhere.wav')
        self.assert_refused('good.wav')

    def test_an_app_file_without_a_usable_transcript_refuses_the_batch(self):
        for label, content in {'broken': b'{"text": ', 'list': b'[]', 'no text': b'{}',
                               'number': b'{"text": 3}', 'encoding': b'\xff'}.items():
            with self.subTest(label):
                self.take('one')
                (self.batch / 'one.json').write_bytes(content)
                self.assert_refused('one.json')

    def test_a_take_record_that_is_not_an_object_refuses_the_batch(self):
        for label, record in {'text': 'de', 'list': [{'language': 'de'}], 'number': 3, 'null': None}.items():
            with self.subTest(label):
                self.take('one', takeRecord=record)
                self.assert_refused('one.json')

    def test_a_recording_that_disagrees_with_its_stated_length_refuses_the_batch(self):
        self.take('one', audioSeconds=4.0)
        self.assert_refused('one.wav')

    def test_a_recording_that_is_not_app_audio_refuses_the_batch(self):
        self.take('one', audio=b'not audio')
        self.assert_refused('one.wav')

    def test_an_empty_or_missing_batch_is_refused(self):
        self.assert_refused('no takes')
        self.batch = self.root / 'absent'
        self.assert_refused('not a folder')

    def test_adding_the_same_batch_again_keeps_later_results(self):
        self.take('one')
        self.corpus.add_batch(self.batch)
        state = self.folder / 'owner/takes/one/take.json'
        state.write_text(json.dumps({'take_record': None, 'model_outputs': {'fake-model': {'raw': 'x'}},
                                     'reference_transcript': 'x'}))
        summary = self.corpus.add_batch(self.batch)
        self.assertEqual((summary.takes_added, summary.takes_present), (0, 1))
        [take] = self.corpus.takes()
        self.assertEqual((take.state.model_outputs, take.state.reference_transcript), ({'fake-model': {'raw': 'x'}}, 'x'))

    def test_a_stored_take_state_without_a_field_loads_with_its_default(self):
        self.take('one')
        self.corpus.add_batch(self.batch)
        (self.folder / 'owner/takes/one/take.json').write_text('{"reference_transcript": "x"}')
        [take] = self.corpus.takes()
        self.assertEqual(take.state, store.TakeState(reference_transcript='x'))

    def test_a_different_take_under_a_known_name_is_refused_and_changes_nothing(self):
        self.take('one', 'first')
        self.corpus.add_batch(self.batch)
        self.take('one', 'other')
        self.take('two')
        with self.assertRaisesRegex(store.CorpusError, 'one.*differs'):
            self.corpus.add_batch(self.batch)
        self.assertEqual([(t.id, t.app_transcript) for t in self.corpus.takes()], [('one', 'first')])

    def test_a_damaged_stored_copy_is_not_reported_as_verified(self):
        self.take('one')
        self.corpus.add_batch(self.batch)
        (self.folder / 'owner/takes/one/audio.wav').write_bytes(b'damaged')
        with self.assertRaisesRegex(store.CorpusError, 'one.*damaged'):
            self.corpus.add_batch(self.batch)

    def test_each_added_folder_is_a_batch_of_the_takes_it_brought(self):
        self.take('two')
        self.take('one')
        self.corpus.add_batch(self.batch)
        later = self.root / 'later'
        self.take('one', batch=later)
        self.take('three', batch=later)
        self.corpus.add_batch(later)
        self.corpus.add_batch(later)
        first, second = store.OwnerCorpus(self.folder).batches()
        self.assertEqual((first.name, first.take_ids), ('batch', ('one', 'two')))
        self.assertEqual((second.name, second.take_ids), ('later', ('three',)))
        self.assertLessEqual(datetime.fromisoformat(first.added), datetime.fromisoformat(second.added))

    def test_takes_indexed_before_batches_were_recorded_form_one_unnamed_batch(self):
        self.take('one')
        self.corpus.add_batch(self.batch)
        index = self.folder / 'owner/index.json'
        stored = json.loads(index.read_text())
        del stored['batches']
        index.write_text(json.dumps(stored))
        [batch] = self.corpus.batches()
        self.assertEqual((batch.name, batch.added, batch.take_ids), (None, None, ('one',)))

    def test_take_records_are_indexed_beside_the_takes(self):
        self.take('one')
        (self.batch / 'month.jsonl').write_text('{"n": 1}\n{"n": 2}\n')
        summary = self.corpus.add_batch(self.batch)
        self.assertEqual(summary.record_lines_added, 2)
        self.assertEqual(self.corpus.take_records(), [{'n': 1}, {'n': 2}])

    def test_a_batch_may_hold_take_records_only(self):
        (self.batch / 'month.jsonl').write_text('{"n": 1}\n')
        self.assertEqual(self.corpus.add_batch(self.batch).record_lines_added, 1)

    def add_records(self, *lines):
        (self.batch / 'month.jsonl').write_text(''.join('{"n": %d}\n' % n for n in lines))
        summary = self.corpus.add_batch(self.batch)
        return summary.record_lines_added, summary.record_files_skipped

    def stored_records(self):
        return [record['n'] for record in self.corpus.take_records()]

    def test_a_record_file_added_before_is_skipped_and_a_grown_one_adds_only_its_rest(self):
        skipped = ('month.jsonl',)
        self.assertEqual(self.add_records(1, 2), (2, ()))
        self.assertEqual(self.add_records(1, 2), (0, skipped))
        self.assertEqual(self.add_records(1, 2, 3), (1, ()))
        self.assertEqual(self.add_records(4), (1, ()))
        self.assertEqual(self.add_records(1, 2), (0, skipped))
        self.assertEqual(self.add_records(1, 2, 3, 5), (1, ()))
        self.assertEqual(self.stored_records(), [1, 2, 3, 4, 5])

    def test_no_take_record_line_is_dropped_for_equalling_another(self):
        self.assertEqual(self.add_records(1), (1, ()))
        self.assertEqual(self.add_records(2, 1), (2, ()))
        self.assertEqual(self.add_records(1, 1), (1, ()))
        self.assertEqual(self.stored_records(), [1, 2, 1, 1])

    def test_an_identical_record_file_from_a_later_batch_is_named_as_skipped(self):
        line = '{"hour":1,"outcome":"cancel"}\n'
        for folder in ('first', 'second'):
            self.batch = self.root / folder
            self.batch.mkdir()
            (self.batch / 'month.jsonl').write_text(line)
            summary = self.corpus.add_batch(self.batch)
        self.assertEqual((summary.record_lines_added, summary.record_files_skipped), (0, ('month.jsonl',)))
        self.assertEqual(len(self.corpus.take_records()), 1)

    def test_a_cut_off_or_unreadable_take_record_file_refuses_the_batch(self):
        for label, content in {'cut': b'{"n": 1}\n{"n": 2}', 'broken': b'{"n": \n',
                               'list': b'[1]\n', 'empty': b'', 'encoding': b'\xff\n'}.items():
            with self.subTest(label):
                (self.batch / 'month.jsonl').write_bytes(content)
                self.assert_refused('month.jsonl')

    def test_a_damaged_stored_take_record_file_is_not_reported_as_verified(self):
        (self.batch / 'month.jsonl').write_text('{"n": 1}\n')
        self.corpus.add_batch(self.batch)
        (self.folder / 'owner/records/month.jsonl').write_text('')
        with self.assertRaisesRegex(store.CorpusError, 'month.jsonl.*damaged'):
            self.corpus.add_batch(self.batch)


class ContainmentTests(Workspace):
    def snapshot(self):
        return {str(path.relative_to(self.root)): path.read_bytes() if path.is_file() else None
                for path in self.root.rglob('*') if not path.is_relative_to(self.folder)}

    def test_adding_batches_writes_nothing_outside_the_corpus_folder(self):
        self.take('one')
        (self.batch / 'month.jsonl').write_text('{"n": 1}\n')
        before = self.snapshot()
        with recorded_writes() as writes:
            self.corpus.add_batch(self.batch)
            self.corpus.add_batch(self.batch)
            self.corpus.takes()
            self.corpus.take_records()
        self.assertTrue(writes)
        inside = self.folder.resolve()
        self.assertEqual([w for w in writes if not Path(os.fsdecode(w)).resolve().is_relative_to(inside)], [])
        self.assertEqual(self.snapshot(), before)

    def test_a_link_leading_out_of_the_corpus_folder_is_never_written_through(self):
        self.take('one')
        (self.batch / 'month.jsonl').write_text('{"n": 1}\n')
        for index, link in enumerate(('owner', 'owner/takes', 'owner/takes/one', 'owner/takes/one/audio.wav',
                                      'owner/records', 'owner/records/month.jsonl', 'owner/index.json')):
            with self.subTest(link):
                folder, outside = self.root / f'corpus{index}', self.root / f'outside{index}'
                outside.mkdir()
                path = folder / link
                path.parent.mkdir(parents=True)
                path.symlink_to(outside / 'file' if path.suffix else outside)
                with self.assertRaises(store.CorpusError):
                    store.OwnerCorpus(folder).add_batch(self.batch)
                self.assertEqual(list(outside.iterdir()), [])


class ResultTests(Workspace):
    def setUp(self):
        super().setUp()
        self.take('one')
        self.corpus.add_batch(self.batch)

    def test_model_outputs_and_segments_are_kept_beside_each_other(self):
        self.corpus.save_segments('one', [{'start': 0.0, 'end': 0.5}])
        self.corpus.save_model_output('one', 'first', {'raw': 'x'})
        self.corpus.save_model_output('one', 'second', {'raw': 'y'})
        [take] = store.OwnerCorpus(self.folder).takes()
        self.assertEqual(take.state, store.TakeState(model_outputs={'first': {'raw': 'x'}, 'second': {'raw': 'y'}},
                                                     segments=[{'start': 0.0, 'end': 0.5}]))

    def test_segments_are_stored_only_once(self):
        self.corpus.save_segments('one', [])
        with self.assertRaisesRegex(store.CorpusError, 'one.*already'):
            self.corpus.save_segments('one', [{'start': 0.0, 'end': 0.5}])
        self.assertEqual(self.corpus.takes()[0].state.segments, [])

    def test_a_result_for_an_unknown_take_is_refused(self):
        for name in ('two', '../one'):
            with self.subTest(name), self.assertRaisesRegex(store.CorpusError, 'not a take'):
                self.corpus.save_model_output(name, 'first', {})

    def test_a_result_is_never_written_through_a_link_out_of_the_corpus_folder(self):
        folder, outside = self.folder / 'owner/takes/one', self.root / 'outside'
        os.rename(folder, outside)
        folder.symlink_to(outside)
        before = (outside / 'take.json').read_bytes()
        with self.assertRaisesRegex(store.CorpusError, 'link'):
            self.corpus.save_model_output('one', 'first', {})
        self.assertEqual((outside / 'take.json').read_bytes(), before)

    def test_a_result_that_does_not_read_back_is_not_reported_as_stored(self):
        replace = os.replace

        def lossy(source, target):
            Path(source).write_bytes(b'short')
            replace(source, target)

        with mock.patch('os.replace', lossy), self.assertRaisesRegex(store.CorpusError, 'take.json'):
            self.corpus.save_model_output('one', 'first', {})


class CopyTests(Workspace):
    def test_a_copy_that_does_not_read_back_is_not_indexed(self):
        self.take('one')
        replace = os.replace

        def lossy(source, target):
            if Path(target).name == 'audio.wav':
                Path(source).write_bytes(b'short')
            replace(source, target)

        with mock.patch('os.replace', lossy), self.assertRaisesRegex(store.CorpusError, 'audio.wav'):
            self.corpus.add_batch(self.batch)
        self.assertEqual(self.corpus.takes(), [])


class InterruptionTests(Workspace):
    def test_a_batch_interrupted_before_indexing_can_be_added_again(self):
        record = self.batch / 'month.jsonl'
        record.write_text('{"n": 1}\n')
        self.corpus.add_batch(self.batch)
        record.write_text('{"n": 1}\n{"n": 2}\n')
        self.take('one')
        replace = os.replace

        def interrupted(source, target):
            if Path(target).name == 'index.json':
                raise OSError('made up')
            replace(source, target)

        with mock.patch('os.replace', interrupted), self.assertRaises(OSError):
            self.corpus.add_batch(self.batch)
        self.assertEqual(self.corpus.takes(), [])
        self.assertEqual(self.corpus.take_records(), [{'n': 1}])
        self.assertEqual(self.corpus.add_batch(self.batch).takes_added, 1)
        self.assertEqual(self.corpus.take_records(), [{'n': 1}, {'n': 2}])


class DurabilityTests(Workspace):
    def add_and_list_synced(self):
        synced = []
        fsync = os.fsync

        def recording_fsync(descriptor):
            synced.append(os.fstat(descriptor).st_ino)
            fsync(descriptor)

        with mock.patch('os.fsync', recording_fsync):
            self.corpus.add_batch(self.batch)
        return synced

    def test_every_copy_its_folders_and_then_the_index_reach_the_disk(self):
        self.take('one')
        (self.batch / 'month.jsonl').write_text('{"n": 1}\n')
        for attempt in ('new', 'already there'):
            with self.subTest(attempt):
                synced = self.add_and_list_synced()
                owner = self.folder / 'owner'
                data = [owner / 'takes/one/audio.wav', owner / 'takes/one/app.json', owner / 'records/month.jsonl']
                folders = [owner / 'takes/one', owner / 'takes', owner / 'records', owner, self.folder, self.root]
                index = (owner / 'index.json').stat().st_ino
                self.assertLessEqual({path.stat().st_ino for path in data + folders}, set(synced))
                self.assertIn(index, synced)
                self.assertLessEqual({path.stat().st_ino for path in data}, set(synced[:synced.index(index)]))
                self.assertIn(owner.stat().st_ino, synced[synced.index(index):])

    def test_a_batch_that_cannot_reach_the_disk_is_not_reported_as_verified(self):
        self.take('one')
        with mock.patch('os.fsync', side_effect=OSError('made up')), self.assertRaises(OSError):
            self.corpus.add_batch(self.batch)
        self.assertEqual(self.corpus.takes(), [])


class CommandTests(Workspace):
    def run_command(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = store.main(list(arguments), corpus=self.folder)
        return status, output.getvalue(), errors.getvalue()

    def test_add_reports_counts_and_prints_no_transcript(self):
        self.take('one', 'private words')
        status, output, errors = self.run_command('add', str(self.batch))
        self.assertEqual((status, errors), (0, ''))
        self.assertIn('1 new Collected takes, 0 already there, 0 new Take record lines', output)
        self.assertNotIn('private words', output)
        self.assertEqual(len(self.corpus.takes()), 1)

    def test_a_refused_batch_exits_one_and_says_why(self):
        self.take('one', audio=b'x')
        status, output, errors = self.run_command('add', str(self.batch))
        self.assertEqual((status, output), (1, ''))
        self.assertIn('one.wav', errors)

    def test_add_names_the_record_files_it_skipped(self):
        (self.batch / 'month.jsonl').write_text('{"n": 1}\n')
        self.run_command('add', str(self.batch))
        status, output, errors = self.run_command('add', str(self.batch))
        self.assertEqual((status, errors), (0, ''))
        self.assertIn('Skipped 1 record file already added: month.jsonl', output)

    def test_a_file_error_prints_no_path(self):
        self.take('one')
        self.folder.write_text('in the way')
        status, output, errors = self.run_command('add', str(self.batch))
        self.assertEqual((status, output), (1, ''))
        self.assertNotIn(str(self.root), errors)

    def test_the_command_stores_into_the_repository_corpus_folder(self):
        repository = Path(__file__).resolve().parents[2]
        self.assertEqual(store.CORPUS, repository / 'corpus')

    def test_add_help_says_where_a_batch_folder_belongs(self):
        result = subprocess.run([sys.executable, store.__file__, 'add', '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn('inside corpus/', ' '.join(result.stdout.split()))

    def test_help_says_what_it_does_and_how_it_exits(self):
        result = subprocess.run([sys.executable, store.__file__, '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn('Exit status', result.stdout)


class LockingTests(Workspace):
    def setUp(self):
        super().setUp()
        self.take('one')
        self.corpus.add_batch(self.batch)

    def state(self):
        return store.OwnerCorpus(self.folder).take('one').state

    def test_a_write_never_undoes_what_another_instance_stored_in_between(self):
        skip = store.OwnerDecision(store.DecisionKind.SKIP, 1, '2026-12-23T08:00:00+01:00')
        writers = {
            'segments': (lambda corpus: corpus.save_segments('one', []), 'segments', []),
            'model_outputs': (lambda corpus: corpus.save_model_output('one', 'm', {}), 'model_outputs', {'m': {}}),
            'hosted_costs': (lambda corpus: corpus.add_hosted_take_cost('one', {}), 'hosted_costs', [{}]),
            'review': (lambda corpus: corpus.queue_for_review('one', {'parts': []}), 'review', {'parts': []}),
            'transcript': (lambda corpus: corpus.accept_reference_transcript('one', 'x'), 'reference_transcript', 'x'),
        }
        for name, (write, stored, value) in writers.items():
            with self.subTest(name):
                self.setUp()
                rival = threading.Thread(target=store.OwnerCorpus(self.folder).save_owner_decision, args=('one', skip))
                real = os.replace

                def replace(source, target):
                    if rival.ident is None:
                        rival.start()
                        rival.join(0.2)
                    real(source, target)

                with mock.patch('os.replace', replace):
                    write(self.corpus)
                    rival.join(10)
                state = self.state()
                self.assertEqual((getattr(state, stored), len(state.owner_reviews)), (value, 1))

    def test_another_process_waits_while_the_corpus_is_locked(self):
        script = ('import sys; from owner_corpus import store; '
                  'store.OwnerCorpus(sys.argv[1]).save_model_output("one", "other", {})')
        with self.corpus.locked():
            other = subprocess.Popen([sys.executable, '-c', script, str(self.folder)],
                                     env={**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1])})
            self.addCleanup(other.kill)
            with self.assertRaises(subprocess.TimeoutExpired):
                other.wait(1)
            self.corpus.save_model_output('one', 'mine', {})
        self.assertEqual(other.wait(10), 0)
        self.assertEqual(self.state().model_outputs, {'mine': {}, 'other': {}})


class TakeRecordTests(Workspace):
    def test_the_sidecar_alone_holds_the_take_record_and_no_store_change_keeps_a_copy(self):
        self.take('one', takeRecord={'language': 'de'})
        self.corpus.add_batch(self.batch)
        stored = self.folder / 'owner/takes/one/take.json'
        decision = store.OwnerDecision(store.DecisionKind.SKIP, 1, '2026-12-23T08:00:00+01:00')
        changes = {
            'segments': lambda: self.corpus.save_segments('one', []),
            'model output': lambda: self.corpus.save_model_output('one', 'm', {}),
            'hosted cost': lambda: self.corpus.add_hosted_take_cost('one', {}),
            'review': lambda: self.corpus.queue_for_review('one', {'parts': []}),
            'transcript': lambda: self.corpus.accept_reference_transcript('one', 'x'),
            'decision': lambda: self.corpus.save_owner_decision('one', decision),
        }
        for name, change in changes.items():
            with self.subTest(name):
                stored.write_text(json.dumps({'take_record': {'language': 'en'}}))
                self.assertEqual(self.corpus.take('one').take_record, {'language': 'de'})
                change()
                self.assertNotIn('take_record', json.loads(stored.read_text()))


class SettlingTests(Workspace):
    def setUp(self):
        super().setUp()
        self.take('one')
        self.corpus.add_batch(self.batch)

    def test_an_accepted_take_leaves_the_review_queue(self):
        self.corpus.queue_for_review('one', {'parts': [{'text': 'made up'}]})
        self.assertEqual([take.id for take in self.corpus.review_queue()], ['one'])
        self.corpus.accept_reference_transcript('one', 'made up words')
        self.assertEqual(self.corpus.review_queue(), [])

    def test_a_take_says_whether_it_is_in_the_review_queue(self):
        self.assertFalse(self.corpus.take('one').in_review_queue)
        self.corpus.queue_for_review('one', {'parts': []})
        self.assertTrue(self.corpus.take('one').in_review_queue)
        self.corpus.accept_reference_transcript('one', 'made up words')
        self.assertFalse(self.corpus.take('one').in_review_queue)

    def test_a_model_output_keeps_the_language_the_model_reported(self):
        self.corpus.save_model_output('one', 'plain', {'language': 'en'})
        self.corpus.save_model_output('one', 'detecting', {'language': 'en'}, reported_language='de')
        self.assertEqual(self.corpus.take('one').state.model_outputs,
                         {'plain': {'language': 'en'}, 'detecting': {'language': 'en', 'reported_language': 'de'}})

    def test_an_owner_decision_reads_back_as_the_one_that_was_saved(self):
        skip = store.OwnerDecision(store.DecisionKind.SKIP, 2, '2026-12-23T08:00:00+01:00')
        check = store.OwnerDecision(store.DecisionKind.SPOT_CHECK, 3, '2026-12-23T08:01:00+01:00', words_changed=False)
        self.corpus.save_owner_decision('one', skip)
        self.corpus.save_owner_decision('one', check)
        self.assertEqual(self.corpus.take('one').state.owner_reviews, [skip, check])
        with self.assertRaises(ValueError):
            store.OwnerDecision('glanced', 1, '2026-12-23T08:00:00+01:00')

    def test_accepting_over_a_reference_transcript_is_refused(self):
        self.corpus.accept_reference_transcript('one', 'the first words')
        with self.assertRaisesRegex(store.CorpusError, 'one: already has a Reference transcript'):
            self.corpus.accept_reference_transcript('one', 'other words')
        self.assertEqual(self.corpus.take('one').state.reference_transcript, 'the first words')

    def test_an_owner_decision_changes_a_reference_transcript_only_by_naming_the_one_it_replaces(self):
        self.corpus.accept_reference_transcript('one', 'the first words')
        decision = store.OwnerDecision(store.DecisionKind.SPOT_CHECK, 1, '2026-12-23T08:00:00+01:00')
        for replaces in (None, 'words it never had'):
            with self.subTest(replaces), self.assertRaisesRegex(store.CorpusError, 'one: already has'):
                self.corpus.save_owner_decision('one', decision, 'other words', replaces=replaces)
        state = self.corpus.take('one').state
        self.assertEqual((state.reference_transcript, state.owner_reviews), ('the first words', []))
        self.corpus.save_owner_decision('one', decision, 'other words', replaces='the first words')
        self.assertEqual(self.corpus.take('one').state.reference_transcript, 'other words')

    def test_neither_queueing_nor_accepting_nothing_clears_a_reference_transcript(self):
        self.corpus.accept_reference_transcript('one', 'made up words')
        with self.assertRaisesRegex(store.CorpusError, 'one: already has a Reference transcript'):
            self.corpus.queue_for_review('one', {'parts': [{'text': 'other words'}]})
        with self.assertRaisesRegex(store.CorpusError, 'one: no Reference transcript to accept'):
            self.corpus.accept_reference_transcript('one', None)
        self.assertEqual(self.corpus.take('one').state.reference_transcript, 'made up words')
