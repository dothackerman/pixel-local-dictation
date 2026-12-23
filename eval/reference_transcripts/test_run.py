import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

from owner_corpus.test_store import Workspace, recorded_writes
from reference_transcripts import run


class ReplayModel:
    name = 'replayed-model'

    def __init__(self, *takes):
        self.takes = list(takes)
        self.calls = []

    def transcribe(self, segments, language):
        self.calls.append((segments, language))
        take = self.takes.pop(0)
        if isinstance(take, Exception):
            raise take
        return [[run.Word(*word) for word in segment] for segment in take]


HALVES = [(0, 4000), (4000, 8000)]


def unused_segmenter(pcm):
    raise AssertionError('segmented again')


class BatchRunTests(Workspace):
    def add_takes(self, *names, record={'language': 'en'}):
        for name in names:
            self.take(name)
        self.corpus.add_batch(self.batch)
        for name in names:
            (self.folder / 'owner/takes' / name / 'take.json').write_text(json.dumps({'take_record': record}))

    def test_raw_and_normalised_output_are_stored_side_by_side_with_word_times(self):
        self.add_takes('one')
        model = ReplayModel([[('Um,', 0.0, 0.1), ('Twenty', 0.1, 0.2), ('five.', 0.2, 0.25)],
                             [('Done!', 0.3, 0.4)]])
        run.run_batch(self.corpus, lambda pcm: HALVES, model)
        [take] = self.corpus.takes()
        output = take.state.model_outputs['replayed-model']
        self.assertEqual(output['raw'], [
            {'text': 'Um,', 'start': 0.0, 'end': 0.1, 'segment': 0},
            {'text': 'Twenty', 'start': 0.1, 'end': 0.2, 'segment': 0},
            {'text': 'five.', 'start': 0.2, 'end': 0.25, 'segment': 0},
            {'text': 'Done!', 'start': 0.3, 'end': 0.4, 'segment': 1}])
        self.assertEqual(output['normalised'], [
            {'text': '25', 'start': 0.1, 'end': 0.25, 'segment': 0},
            {'text': 'done', 'start': 0.3, 'end': 0.4, 'segment': 1}])

    def test_a_rerun_skips_takes_already_done(self):
        self.add_takes('one')
        run.run_batch(self.corpus, lambda pcm: HALVES, ReplayModel([[('first', 0.0, 0.1)], []]))
        model = ReplayModel()
        summary = run.run_batch(self.corpus, unused_segmenter, model)
        self.assertEqual((summary.transcribed, summary.done, model.calls), (0, 1, []))

    def test_the_language_comes_from_the_take_record(self):
        self.add_takes('one', record={'language': 'de'})
        model = ReplayModel([[('Fünf', None, None)], []])
        run.run_batch(self.corpus, lambda pcm: HALVES, model)
        [take] = self.corpus.takes()
        output = take.state.model_outputs['replayed-model']
        self.assertEqual((model.calls[0][1], output['language']), ('de', 'de'))
        self.assertEqual(output['normalised'], [{'text': '5', 'start': None, 'end': None, 'segment': 0}])

    def test_a_take_without_a_usable_language_is_skipped_and_named_not_guessed(self):
        records = {'none': None, 'silent': {}, 'other': {'language': 'fr'}, 'odd': {'language': ['de']}}
        for name, record in records.items():
            self.add_takes(name, record=record)
        model = ReplayModel()
        summary = run.run_batch(self.corpus, unused_segmenter, model)
        self.assertEqual(summary.skipped, ('none', 'odd', 'other', 'silent'))
        self.assertEqual((summary.transcribed, model.calls), (0, []))
        self.assertEqual([take.state.model_outputs for take in self.corpus.takes()], [{}] * 4)

    def test_a_failed_take_is_named_and_does_not_stop_the_batch(self):
        self.add_takes('a', 'b', 'c')
        (self.folder / 'owner/takes/a/audio.wav').write_bytes(b'damaged')
        model = ReplayModel(RuntimeError('made up words the model heard'), [[], []])
        summary = run.run_batch(self.corpus, lambda pcm: HALVES, model)
        self.assertEqual(summary.failed, (('a', 'EOFError'), ('b', 'RuntimeError')))
        self.assertEqual(summary.transcribed, 1)
        self.assertEqual([list(take.state.model_outputs) for take in self.corpus.takes()], [[], [], ['replayed-model']])
        retry = run.run_batch(self.corpus, unused_segmenter, ReplayModel([[], []]))
        self.assertEqual((retry.transcribed, retry.done, [name for name, _ in retry.failed]), (1, 1, ['a']))

    def test_a_run_writes_nothing_outside_the_corpus_folder(self):
        self.add_takes('one')
        before = sorted(path for path in self.root.rglob('*') if not path.is_relative_to(self.folder))
        with recorded_writes() as writes:
            run.run_batch(self.corpus, lambda pcm: HALVES, ReplayModel([[], []]))
        self.assertTrue(writes)
        inside = self.folder.resolve()
        self.assertEqual([w for w in writes if not Path(os.fsdecode(w)).resolve().is_relative_to(inside)], [])
        self.assertEqual(sorted(path for path in self.root.rglob('*') if not path.is_relative_to(self.folder)), before)

    def test_segments_are_cut_once_and_reused_by_a_later_model(self):
        self.add_takes('one')
        first, second = ReplayModel([[], []]), ReplayModel([[], []])
        second.name = 'later-model'
        run.run_batch(self.corpus, lambda pcm: HALVES, first)
        run.run_batch(self.corpus, unused_segmenter, second)
        [take] = self.corpus.takes()
        self.assertEqual(take.state.segments, [{'start': 0.0, 'end': 0.25}, {'start': 0.25, 'end': 0.5}])
        self.assertEqual(second.calls, first.calls)
        self.assertEqual([(segment.start, segment.end, len(segment.pcm)) for segment in first.calls[0][0]],
                         [(0.0, 0.25, 8000), (0.25, 0.5, 8000)])
        self.assertEqual(list(take.state.model_outputs), ['replayed-model', 'later-model'])


class CommandTests(Workspace):
    def add_take(self, name, record):
        self.take(name)
        self.corpus.add_batch(self.batch)
        (self.folder / 'owner/takes' / name / 'take.json').write_text(json.dumps({'take_record': record}))

    def run_command(self, model, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        loaded = []

        def load(models):
            loaded.append(models)
            return lambda pcm: HALVES, model

        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = run.main(list(arguments), corpus=self.folder, load=load)
        return status, output.getvalue() + errors.getvalue(), loaded

    def test_the_summary_names_skipped_takes_and_prints_no_transcript(self):
        self.add_take('one', {'language': 'en'})
        self.add_take('two', None)
        status, output, loaded = self.run_command(ReplayModel([[('private', None, None)], []]))
        self.assertEqual(status, 0)
        self.assertIn('1 transcribed, 0 already done, 1 skipped, 0 failed', output)
        self.assertIn('Skipped, no Take record with language de or en: two', output)
        self.assertNotIn('private', output)
        self.assertEqual(loaded, [run.MODELS])

    def test_a_failed_take_exits_one_and_prints_only_the_kind_of_error(self):
        self.add_take('one', {'language': 'en'})
        status, output, loaded = self.run_command(ReplayModel(RuntimeError('private')), '--models', 'elsewhere')
        self.assertEqual(status, 1)
        self.assertIn('Failed, rerun to retry: one (RuntimeError)', output)
        self.assertNotIn('private', output)
        self.assertEqual(loaded, [Path('elsewhere')])

    def test_missing_model_files_are_named_before_any_take_is_touched(self):
        self.add_take('one', {'language': 'en'})
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = run.main(['--models', str(self.root / 'absent')], corpus=self.folder)
        self.assertEqual(status, 1)
        self.assertIn('silero_vad.onnx', errors.getvalue())
        self.assertIsNone(self.corpus.takes()[0].state.segments)

    def test_help_says_what_it_does_and_how_it_exits(self):
        result = subprocess.run([sys.executable, run.__file__, '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Exit status', result.stdout)
