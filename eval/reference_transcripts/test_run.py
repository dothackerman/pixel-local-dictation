import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

from owner_corpus import store
from owner_corpus.test_store import Workspace, recorded_writes, wav_bytes
from reference_transcripts import run, voters
from reference_transcripts.segment import Segment, Word


class ReplayModel:
    name = 'replayed-model'

    def __init__(self, *segments):
        self.segments = list(segments)
        self.calls = []

    def transcribe(self, audio, language):
        self.calls.append((audio, language))
        words = self.segments.pop(0)
        if isinstance(words, Exception):
            raise words
        return [Word(*word) for word in words]


HALVES = [Segment(0, 4000), Segment(4000, 8000)]


class DetectingModel(ReplayModel):
    detects_language = True

    def __init__(self, detected, *segments):
        super().__init__(*segments)
        self.detected = detected
        self.detections = []

    def detect_language(self, audio):
        self.detections.append(audio)
        if isinstance(self.detected, Exception):
            raise self.detected
        return self.detected


def unused_segmenter(pcm):
    raise AssertionError('segmented again')


def captured(main, *arguments, **options):
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        status = main(*arguments, **options)
    return status, output.getvalue() + errors.getvalue()


class CorpusWorkspace(Workspace):
    def assert_writes_stay_in_the_corpus(self, action):
        before = sorted(path for path in self.root.rglob('*') if not path.is_relative_to(self.folder))
        with recorded_writes() as writes:
            action()
        self.assertTrue(writes)
        inside = self.folder.resolve()
        self.assertEqual([w for w in writes if not Path(os.fsdecode(w)).resolve().is_relative_to(inside)], [])
        self.assertEqual(sorted(path for path in self.root.rglob('*') if not path.is_relative_to(self.folder)), before)

    def add_takes(self, *names, record={'language': 'en'}, audio=None):
        for name in names:
            self.take(name, audio=audio, **({} if record is None else {'takeRecord': record}))
        self.corpus.add_batch(self.batch)


class RunTests(CorpusWorkspace):
    def test_raw_and_normalised_output_are_stored_side_by_side_with_word_times(self):
        self.add_takes('one')
        model = ReplayModel([('Um,', 0.0, 0.0625), ('Twenty', 0.0625, 0.125), ('five.', 0.125, 0.1875)],
                            [('Done!', 0.0625, 0.125)])
        run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        [take] = self.corpus.takes()
        output = take.state.model_outputs['replayed-model']
        self.assertEqual(output['raw'], [
            {'text': 'Um,', 'start': 0.0, 'end': 0.0625, 'segment': 0},
            {'text': 'Twenty', 'start': 0.0625, 'end': 0.125, 'segment': 0},
            {'text': 'five.', 'start': 0.125, 'end': 0.1875, 'segment': 0},
            {'text': 'Done!', 'start': 0.3125, 'end': 0.375, 'segment': 1}])
        self.assertEqual(output['normalised'], [
            {'text': '25', 'start': 0.0625, 'end': 0.1875, 'segment': 0},
            {'text': 'done', 'start': 0.3125, 'end': 0.375, 'segment': 1}])

    def test_a_local_output_records_how_long_the_model_took_for_how_much_audio(self):
        self.add_takes('one')
        ticks = iter([10.0, 10.5, 20.0, 20.25])
        run.run_corpus(self.corpus, lambda pcm: HALVES, ReplayModel([], []), clock=lambda: next(ticks))
        [take] = self.corpus.takes()
        output = take.state.model_outputs['replayed-model']
        self.assertEqual((output['run_seconds'], output['audio_seconds']), (0.75, 0.5))

    def test_a_model_that_can_detect_hears_the_longest_segment_once_and_reports_that_language(self):
        samples = b'\x01\x00' * 2000 + b'\x02\x00' * 6000
        self.add_takes('one', audio=wav_bytes()[:-len(samples)] + samples)
        model = DetectingModel('de', [], [])
        run.run_corpus(self.corpus, lambda pcm: [Segment(0, 2000), Segment(2000, 8000)], model)
        [take] = self.corpus.takes()
        self.assertEqual(model.detections, [samples[4000:]])
        output = take.state.model_outputs['replayed-model']
        self.assertEqual((output['language'], output['reported_language']), ('en', 'de'))

    def test_a_detection_that_could_not_say_is_stored_as_such(self):
        self.add_takes('one')
        run.run_corpus(self.corpus, lambda pcm: HALVES, DetectingModel(None, [], []))
        [take] = self.corpus.takes()
        self.assertEqual(take.state.model_outputs['replayed-model']['reported_language'], 'undetected')

    def test_a_failed_detection_does_not_cost_the_transcription(self):
        self.add_takes('one')
        ticks = iter([10.0, 10.5, 20.0, 20.25, 30.0, 31.0])
        model = DetectingModel(RuntimeError('made up'), [('kept', 0.0, 0.0625)], [])
        summary = run.run_corpus(self.corpus, lambda pcm: HALVES, model, clock=lambda: next(ticks))
        [take] = self.corpus.takes()
        output = take.state.model_outputs['replayed-model']
        self.assertEqual((summary.transcribed, summary.failed), (1, ()))
        self.assertEqual([word['text'] for word in output['raw']], ['kept'])
        self.assertEqual((output['reported_language'], output['run_seconds']), ('undetected', 1.75))

    def test_a_model_that_cannot_detect_reports_no_language(self):
        self.add_takes('one')
        run.run_corpus(self.corpus, lambda pcm: HALVES, ReplayModel([], []))
        [take] = self.corpus.takes()
        self.assertNotIn('reported_language', take.state.model_outputs['replayed-model'])

    def test_a_take_without_segments_is_not_detected_and_reports_no_language(self):
        self.add_takes('one')
        model = DetectingModel('de')
        run.run_corpus(self.corpus, lambda pcm: [], model)
        [take] = self.corpus.takes()
        self.assertEqual(model.detections, [])
        self.assertNotIn('reported_language', take.state.model_outputs['replayed-model'])

    def test_detection_counts_as_time_the_model_took_but_not_as_more_audio(self):
        self.add_takes('one')
        ticks = iter([10.0, 10.5, 20.0, 20.25, 30.0, 31.0])
        run.run_corpus(self.corpus, lambda pcm: HALVES, DetectingModel('en', [], []), clock=lambda: next(ticks))
        [take] = self.corpus.takes()
        output = take.state.model_outputs['replayed-model']
        self.assertEqual((output['run_seconds'], output['audio_seconds']), (1.75, 0.5))

    def test_the_kind_of_model_decides_its_meter(self):
        hosted = ReplayModel()
        hosted.usage = None
        self.assertIs(run.meter_of(ReplayModel()), run.LocalMeter)
        self.assertIs(run.meter_of(hosted), run.HostedMeter)

    def test_a_model_hears_one_segment_at_a_time_without_its_place_in_the_take(self):
        samples = b'\x01\x00' * 4000 + b'\x02\x00' * 4000
        self.add_takes('one', audio=wav_bytes()[:-len(samples)] + samples)
        model = ReplayModel([], [])
        run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        self.assertEqual(model.calls, [(samples[:8000], 'en'), (samples[8000:], 'en')])

    def test_fillers_are_dropped_before_numbers_are_read(self):
        self.add_takes('one')
        model = ReplayModel([('Twenty', 0.0, 0.0625), ('um', 0.0625, 0.125), ('five.', 0.125, 0.1875)], [])
        run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        [take] = self.corpus.takes()
        self.assertEqual(take.state.model_outputs['replayed-model']['normalised'],
                         [{'text': '25', 'start': 0.0, 'end': 0.1875, 'segment': 0}])

    def test_stretched_and_humming_fillers_are_dropped_in_each_language(self):
        spoken = {'de': 'Ähhh, ähmm öhhh mhm hmmm um acht', 'en': 'Ummm, uhhh uhmm ermm mhm mmhmm hmmm eight'}
        for language, words in spoken.items():
            self.add_takes(language, record={'language': language})
        model = ReplayModel(*[segment for words in spoken.values()
                              for segment in ([(word, None, None) for word in words.split()], [])])
        run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        self.assertEqual([[word['text'] for word in take.state.model_outputs['replayed-model']['normalised']]
                          for take in self.corpus.takes()], [['um', '8'], ['8']])

    def test_a_rerun_skips_takes_already_done(self):
        self.add_takes('one')
        run.run_corpus(self.corpus, lambda pcm: HALVES, ReplayModel([('first', 0.0, 0.0625)], []))
        model = ReplayModel()
        summary = run.run_corpus(self.corpus, unused_segmenter, model)
        self.assertEqual((summary.transcribed, summary.done, model.calls), (0, 1, []))

    def test_the_language_comes_from_the_take_record(self):
        self.add_takes('one', record={'language': 'de'})
        model = ReplayModel([('Fünf', None, None)], [])
        run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        [take] = self.corpus.takes()
        output = take.state.model_outputs['replayed-model']
        self.assertEqual((model.calls[0][1], output['language']), ('de', 'de'))
        self.assertEqual(output['normalised'], [{'text': '5', 'start': None, 'end': None, 'segment': 0}])

    def test_a_take_without_a_usable_language_is_left_out_and_named_not_guessed(self):
        records = {'none': None, 'silent': {}, 'other': {'language': 'fr'}, 'odd': {'language': ['de']}}
        for name, record in records.items():
            self.add_takes(name, record=record)
        model = ReplayModel()
        summary = run.run_corpus(self.corpus, unused_segmenter, model)
        self.assertEqual((summary.skipped, summary.waiting), (('odd', 'other'), ('none', 'silent')))
        self.assertEqual((summary.transcribed, model.calls), (0, []))
        self.assertEqual([take.state.model_outputs for take in self.corpus.takes()], [{}] * 4)

    def test_a_failed_take_is_named_and_does_not_stop_the_run(self):
        self.add_takes('a', 'b', 'c')
        (self.folder / 'owner/takes/a/audio.wav').write_bytes(b'damaged')
        model = ReplayModel(RuntimeError('made up words the model heard'), [], [])
        summary = run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        self.assertEqual(summary.failed, (('a', 'EOFError'), ('b', 'RuntimeError')))
        self.assertEqual(summary.transcribed, 1)
        self.assertEqual([list(take.state.model_outputs) for take in self.corpus.takes()], [[], [], ['replayed-model']])
        retry = run.run_corpus(self.corpus, unused_segmenter, ReplayModel([], []))
        self.assertEqual((retry.transcribed, retry.done, [name for name, _ in retry.failed]), (1, 1, ['a']))

    def test_a_take_whose_stored_files_are_corrupt_is_named_and_the_rest_run(self):
        self.add_takes('a', 'b', 'c', 'd', 'e')
        takes = self.folder / 'owner/takes'
        (takes / 'a/take.json').write_text('{"take_record": ')
        (takes / 'b/app.json').write_bytes(b'\xff')
        (takes / 'c/take.json').unlink()
        (takes / 'd/app.json').write_text('{"text": "x", "takeRecord": "en"}')
        summary = run.run_corpus(self.corpus, lambda pcm: HALVES, ReplayModel([], []))
        self.assertEqual(summary.failed, (('a', 'JSONDecodeError'), ('b', 'UnicodeDecodeError'),
                                          ('c', 'FileNotFoundError'), ('d', 'AttributeError')))
        self.assertEqual(summary.transcribed, 1)

    def test_a_run_writes_nothing_outside_the_corpus_folder(self):
        self.add_takes('one')
        self.assert_writes_stay_in_the_corpus(
            lambda: run.run_corpus(self.corpus, lambda pcm: HALVES, ReplayModel([], [])))

    def test_segments_are_cut_once_and_reused_by_a_later_model(self):
        self.add_takes('one')
        first, second = ReplayModel([], []), ReplayModel([], [])
        second.name = 'later-model'
        run.run_corpus(self.corpus, lambda pcm: HALVES, first)
        run.run_corpus(self.corpus, unused_segmenter, second)
        [take] = self.corpus.takes()
        self.assertEqual(take.state.segments, [{'start': 0.0, 'end': 0.25}, {'start': 0.25, 'end': 0.5}])
        self.assertEqual(second.calls, first.calls)
        self.assertEqual([len(audio) for audio, _ in first.calls], [8000, 8000])
        self.assertEqual(list(take.state.model_outputs), ['replayed-model', 'later-model'])


class FoundLanguageTests(CorpusWorkspace):
    def test_a_take_whose_take_record_names_no_language_runs_in_the_one_a_detecting_model_hears(self):
        self.add_takes('one', record={'outcome': 'stop'})
        sidecar = self.folder / 'owner/takes/one/app.json'
        pulled = sidecar.read_bytes()
        model = DetectingModel('de', [('Fünf', None, None)], [])
        summary = run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        [take] = self.corpus.takes()
        output = take.state.model_outputs['replayed-model']
        self.assertEqual(summary.transcribed, 1)
        self.assertEqual([language for _, language in model.calls], ['de', 'de'])
        self.assertEqual((output['language'], output['normalised'][0]['text']), ('de', '5'))
        self.assertEqual((take.language, take.language_state), ('de', store.LanguageState.FOUND))
        self.assertEqual(sidecar.read_bytes(), pulled)

    def test_a_take_no_language_can_be_found_for_is_left_out_under_its_own_reason_and_not_asked_about_again(self):
        self.add_takes('french', 'unsure', record=None)
        model = DetectingModel('French')
        model.detected = ['French', None]
        model.detect_language = lambda audio: model.detected.pop(0)
        summary = run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        self.assertEqual(summary.not_found, (('french', 'French'), ('unsure', 'undetected')))
        self.assertEqual((summary.transcribed, summary.skipped, summary.failed, model.calls), (0, (), (), []))
        rerun = run.run_corpus(self.corpus, unused_segmenter, DetectingModel(AssertionError('asked again')))
        self.assertEqual((rerun.not_found, rerun.failed), (summary.not_found, ()))
        self.assertEqual([(take.language, take.state.model_outputs) for take in self.corpus.takes()], [(None, {})] * 2)

    def test_only_the_models_declared_to_tell_the_language_are_asked_and_named_to_the_owner(self):
        self.assertEqual([option for option, local in voters.LOCAL_MODELS.items() if local.detects_language], ['qwen'])
        self.add_takes('one', record=None)
        model = ReplayModel()
        model.detect_language = lambda audio: self.fail('asked')
        summary = run.run_corpus(self.corpus, unused_segmenter, model)
        self.assertEqual((summary.waiting, summary.failed), (('one',), ()))

    def test_the_run_says_how_many_takes_it_left_out_and_why(self):
        self.add_takes('french', record=None)
        self.add_takes('named', record={'language': 'fr'})
        model = DetectingModel('French')
        status, output, _ = run_main(self.folder, model)
        self.assertEqual(status, 0)
        self.assertIn('0 transcribed, 0 already done, 2 skipped, 0 failed.', output)
        self.assertIn('Skipped, heard no de or en: 1 (french: French)', output)
        self.assertIn('Skipped, its Take record names another language than de or en: 1 (named)', output)

    def left_out(self, *names):
        for name in names:
            self.add_takes(name, record=None)
        run.run_corpus(self.corpus, lambda pcm: HALVES, DetectingModel('French'))

    def heard(self):
        return {take.id: (take.state.heard_language, take.language) for take in self.corpus.takes()}

    def test_asking_again_about_a_named_take_forgets_what_was_heard_and_the_same_run_asks(self):
        self.left_out('a', 'b')
        status, output, _ = run_main(self.folder, DetectingModel('de', [], []), '--ask-again', 'b')
        self.assertEqual(status, 0, output)
        self.assertIn('Forgot what was heard in 1 (b).', output)
        self.assertEqual(self.heard(), {'a': ('French', None), 'b': ('de', 'de')})

    def test_asking_again_without_a_name_takes_every_take_left_out_for_its_language(self):
        self.left_out('a', 'b')
        self.add_takes('fr', record={'language': 'fr'})
        status, output, _ = run_main(self.folder, ReplayModel(), '--ask-again')
        self.assertEqual(status, 0, output)
        self.assertIn('Forgot what was heard in 2 (a, b).', output)
        self.assertIn('waiting for a model that can tell the language: 2 (a, b)', output)
        self.assertEqual(self.corpus.take('fr').take_record, {'language': 'fr'})
        _, output, _ = run_main(self.folder, ReplayModel(), '--ask-again')
        self.assertIn('No take has anything heard to forget.', output)

    def test_asking_again_never_touches_a_named_language_or_a_take_already_transcribed(self):
        self.add_takes('named')
        self.add_takes('done', record=None)
        run.run_corpus(self.corpus, lambda pcm: HALVES, DetectingModel('de', [], [], [], []))
        before = self.heard()
        status, output, _ = run_main(self.folder, DetectingModel(AssertionError('asked')), '--ask-again', 'done',
                                     'named')
        self.assertEqual(status, 0, output)
        self.assertIn('Left as they are, nothing heard to forget or already transcribed: 2 (done, named).', output)
        self.assertEqual(self.heard(), before)

    def test_asking_again_about_an_unknown_take_is_refused_and_forgets_nothing(self):
        self.left_out('a')
        status, output, _ = run_main(self.folder, DetectingModel('de'), '--ask-again', 'a', 'nope')
        self.assertEqual(status, 1)
        self.assertIn('nope: not a take of the Owner corpus', output)
        self.assertEqual(self.heard(), {'a': ('French', None)})

    def test_a_take_waits_for_a_detecting_model_and_every_model_then_runs_it_in_the_found_language(self):
        self.add_takes('one', record=None)
        waited = run.run_corpus(self.corpus, unused_segmenter, ReplayModel())
        self.assertEqual((waited.waiting, waited.failed), (('one',), ()))
        finder = DetectingModel('de', [], [])
        finder.name = 'detecting-model'
        run.run_corpus(self.corpus, lambda pcm: HALVES, finder)
        first, second = ReplayModel([], []), DetectingModel(AssertionError('asked again'), [], [])
        second.name = 'other-detecting-model'
        run.run_corpus(self.corpus, unused_segmenter, first)
        run.run_corpus(self.corpus, unused_segmenter, second)
        self.assertEqual([language for _, language in first.calls + second.calls], ['de'] * 4)
        self.assertEqual((len(finder.detections), second.detections), (1, []))

    def test_a_take_that_failed_after_its_language_was_found_is_not_asked_about_again(self):
        self.add_takes('one', record=None)
        broken = DetectingModel('de', RuntimeError('made up'))
        failed = run.run_corpus(self.corpus, lambda pcm: HALVES, broken)
        self.assertEqual(failed.failed, (('one', 'RuntimeError'),))
        rerun = DetectingModel(AssertionError('asked again'), [], [])
        run.run_corpus(self.corpus, unused_segmenter, rerun)
        self.assertEqual((rerun.detections, [language for _, language in rerun.calls]), ([], ['de', 'de']))

    def test_a_detection_that_fails_is_a_failed_take_and_is_asked_again_on_the_next_run(self):
        self.add_takes('one', record=None)
        summary = run.run_corpus(self.corpus, lambda pcm: HALVES, DetectingModel(MemoryError()))
        self.assertEqual((summary.failed, summary.not_found), ((('one', 'MemoryError'),), ()))
        rerun = run.run_corpus(self.corpus, unused_segmenter, DetectingModel('en', [], []))
        self.assertEqual((rerun.transcribed, self.corpus.takes()[0].language), (1, 'en'))

    def test_no_language_can_be_found_in_a_take_without_speech(self):
        self.add_takes('one', record=None)
        model = DetectingModel('de')
        summary = run.run_corpus(self.corpus, lambda pcm: [], model)
        self.assertEqual((summary.not_found, model.detections), ((('one', 'undetected'),), []))

    def test_a_language_the_take_record_names_is_never_overruled(self):
        self.add_takes('one')
        run.run_corpus(self.corpus, lambda pcm: HALVES, DetectingModel('de', [], []))
        [take] = self.corpus.takes()
        self.assertEqual((take.language, take.language_state), ('en', store.LanguageState.NAMED))
        with self.assertRaises(store.CorpusError):
            self.corpus.save_heard_language('one', 'de')
        state = self.folder / 'owner/takes/one/take.json'
        state.write_text(json.dumps({**json.loads(state.read_text()), 'heard_language': 'de'}))
        [both] = self.corpus.takes()
        self.assertEqual((both.state.heard_language, both.language, both.language_state),
                         ('de', 'en', store.LanguageState.NAMED))


def run_main(corpus, model, *arguments, **options):
    loaded = []

    def load(name, models):
        loaded.append((name, models))
        return lambda pcm: HALVES, model

    return (*captured(run.main, list(arguments), corpus=corpus, load=load, **options), loaded)


class CommandTests(CorpusWorkspace):
    def test_the_summary_names_skipped_takes_and_prints_no_transcript(self):
        self.add_takes('one')
        self.add_takes('two', record=None)
        status, output, loaded = run_main(self.folder, ReplayModel([('private', None, None)], []))
        self.assertEqual(status, 0)
        self.assertIn('The reference run with replayed-model: 1 transcribed, 0 already done, 1 skipped, 0 failed',
                      output)
        self.assertIn('Skipped, waiting for a model that can tell the language: 1 (two). Run with --model qwen first, '
                      'then this command again.', output)
        self.assertNotIn('private', output)
        self.assertEqual(loaded, [('cohere', run.MODELS)])

    def test_a_failed_take_exits_one_and_prints_only_the_kind_of_error(self):
        self.add_takes('one')
        status, output, loaded = run_main(self.folder, ReplayModel(RuntimeError('private')), '--models', 'elsewhere')
        self.assertEqual(status, 1)
        self.assertIn('Failed, rerun to retry: one (RuntimeError)', output)
        self.assertNotIn('private', output)
        self.assertEqual(loaded, [('cohere', Path('elsewhere'))])

    def test_the_local_model_to_run_is_an_argument(self):
        self.add_takes('one')
        status, _, loaded = run_main(self.folder, ReplayModel([], []), '--model', 'cohere')
        self.assertEqual((status, loaded), (0, [('cohere', run.MODELS)]))
        status, _, loaded = run_main(self.folder, ReplayModel(), '--model', 'qwen')
        self.assertEqual((status, loaded), (0, [('qwen', run.MODELS)]))
        with self.assertRaises(SystemExit) as refused, contextlib.redirect_stderr(io.StringIO()):
            run.main(['--model', 'unknown'], corpus=self.folder)
        self.assertEqual(refused.exception.code, 2)

    def test_every_missing_model_file_is_named_at_once_before_any_take_is_touched(self):
        self.add_takes('one')
        models = self.root / 'models'
        folder = models / 'cohere-transcribe-2.0'
        folder.mkdir(parents=True)
        (folder / 'config.json').write_text('{}')
        status, output = captured(run.main, ['--models', str(models)], corpus=self.folder)
        self.assertEqual(status, 1)
        for missing in (models / 'silero_vad.onnx', folder / 'model.safetensors',
                        folder / 'alignment_tokenizer' / 'tokenizer.json'):
            self.assertIn(str(missing), output)
        self.assertNotIn(str(folder / 'config.json'), output)
        self.assertIsNone(self.corpus.takes()[0].state.segments)

    def test_the_second_local_model_needs_its_own_weights_and_those_of_its_aligner(self):
        models = self.root / 'models'
        status, output = captured(run.main, ['--model', 'qwen', '--models', str(models)], corpus=self.folder)
        self.assertEqual(status, 1)
        for missing in ('silero_vad.onnx', 'Qwen3-ASR-1.7B/model-00002-of-00002.safetensors',
                        'Qwen3-ForcedAligner-0.6B/model.safetensors'):
            self.assertIn(str(models / missing), output)

    def test_each_fallback_is_a_local_model_with_its_own_weights(self):
        models = self.root / 'models'
        for name, weights in (('whisper', 'whisper-large-v3/model.safetensors'),
                              ('voxtral-mini', 'Voxtral-Mini-3B-2507/model-00002-of-00002.safetensors')):
            with self.subTest(name):
                status, output = captured(run.main, ['--model', name, '--models', str(models)], corpus=self.folder)
                self.assertEqual(status, 1)
                self.assertIn(str(models / weights), output)

    def transcribed_by(self, name, *arguments):
        model = ReplayModel(*[[] for _ in range(4)])
        model.name = name
        status, output, _ = run_main(self.folder, model, *arguments)
        return status, len(model.calls) // len(HALVES), output

    def test_a_fallback_transcribes_only_the_takes_it_would_vote_on(self):
        self.add_takes('one', 'two')
        self.heard_by_mistral()
        self.add_takes('three')
        self.assertEqual(self.transcribed_by('Voxtral-Mini-3B-2507', '--model', 'voxtral-mini')[:2], (0, 1))
        status, count, output = self.transcribed_by('whisper-large-v3', '--model', 'whisper')
        self.assertEqual((status, count), (0, 0))
        self.assertIn('Not transcribed, whisper-large-v3 would not vote on them: 3.', output)

    def test_a_fallback_the_config_puts_in_the_hosted_voter_slot_transcribes_every_take(self):
        self.add_takes('one', 'two')
        self.heard_by_mistral()
        (self.folder / 'voters.json').write_text('{"mistral": "voxtral-mini"}')
        self.assertEqual(self.transcribed_by('Voxtral-Mini-3B-2507', '--model', 'voxtral-mini')[:2], (0, 2))

    def heard_by_mistral(self):
        model = ReplayModel(*[[] for _ in range(4)])
        model.name = 'mistralai/voxtral-small-transcribe-3-1'
        run.run_corpus(self.corpus, lambda pcm: HALVES, model)

    def test_a_refused_voters_config_stops_the_run_before_any_model_is_loaded(self):
        self.add_takes('one')
        (self.folder / 'voters.json').write_text('{"cohere": "whisper"}')
        status, output, loaded = run_main(self.folder, ReplayModel())
        self.assertEqual((status, loaded), (1, []))
        self.assertIn('The reference run failed: voters.json cannot set "cohere"', output)

    def test_help_says_which_takes_go_to_review_and_what_a_fallback_transcribes(self):
        result = subprocess.run([sys.executable, run.__file__, '--help'], capture_output=True, text=True,
                                env={**os.environ, 'COLUMNS': '1000'})
        text = ' '.join(result.stdout.split())
        self.assertIn('A take without Cohere or Qwen output goes to the Review queue.', text)
        self.assertIn('A fallback model transcribes only the takes it would vote on.', text)

    def test_help_says_what_it_does_and_how_it_exits(self):
        result = subprocess.run([sys.executable, run.__file__, '--help'], capture_output=True, text=True,
                                env={**os.environ, 'COLUMNS': '400'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Exit status', result.stdout)
        self.assertIn('reference run', result.stdout)
        self.assertNotIn('Reference run', result.stdout)
        self.assertIn('cohere: models/reference-venv, qwen: models/qwen-venv, whisper: models/reference-venv, '
                      'voxtral-mini: models/reference-venv', ' '.join(result.stdout.split()))
        self.assertNotIn('models/venv', result.stdout)
