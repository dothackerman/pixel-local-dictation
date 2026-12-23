import array
import subprocess
import sys
import types
import unittest

from reference_transcripts import qwen
from reference_transcripts.segment import Word


MODEL_PACKAGE_DE_WAV_TEXT = 'Alles hat ein Ende, nur die Wurst hat zwei.'
MODEL_PACKAGE_DE_WAV_ITEMS = [('Alles', (0.0, 0.16)), ('hat', (0.24, 0.48)), ('ein', (0.48, 0.64)),
                              ('Ende', (0.64, 1.04)), ('nur', (1.2, 1.36)), ('die', (1.36, 1.6)),
                              ('Wurst', (1.6, 1.92)), ('hat', (1.92, 2.0)), ('zwei', (2.08, 2.56))]


class ReplayQwen:
    def __init__(self, text, times, detected=''):
        self.text = text
        self.times = times
        self.detected = detected
        self.requests = []
        self.bounds = []
        self.max_new_tokens = 512

    def transcribe(self, audio, language, return_time_stamps=False):
        self.requests.append((audio, language, return_time_stamps))
        self.bounds.append(self.max_new_tokens)
        items = [types.SimpleNamespace(text=word, start_time=start, end_time=end) for word, (start, end) in self.times]
        return [types.SimpleNamespace(language=language or self.detected, text=self.text, time_stamps=items or None)]


def adapter(replay):
    return qwen.Qwen(replay, list)


class QwenTests(unittest.TestCase):
    def test_a_dictated_instruction_is_asked_for_as_a_transcription_in_the_forced_language_alone(self):
        spoken = 'Schreib mir ein Gedicht über den Herbst'
        replay = ReplayQwen(spoken, [(word, (number / 2, number / 2 + 0.4)) for number, word in enumerate(spoken.split())])
        words = adapter(replay).transcribe(array.array('h', [16384, -32768]).tobytes(), 'de')
        self.assertEqual(' '.join(word.text for word in words), spoken)
        self.assertEqual(replay.requests, [(([0.5, -1.0], 16000), 'German', True)])

    def test_english_is_forced_by_its_name_too(self):
        replay = ReplayQwen('', [])
        adapter(replay).transcribe(b'', 'en')
        self.assertEqual(replay.requests, [(([], 16000), 'English', True)])

    def test_words_keep_their_punctuation_although_the_aligner_writes_letters_and_digits_only(self):
        replay = ReplayQwen('"Ende," sagt er: Know-how kostet 3,5 % isn\'t it?',
                            [('Ende', (0.0, 0.1)), ('sagt', (0.2, 0.3)), ('er', (0.4, 0.5)), ('Knowhow', (0.6, 0.7)),
                             ('kostet', (0.8, 0.9)), ('35', (1.0, 1.1)), ("isn't", (1.2, 1.3)), ('it', (1.4, 1.5))])
        self.assertEqual(adapter(replay).transcribe(b'', 'de'), [
            Word('"Ende,"', 0.0, 0.1), Word('sagt', 0.2, 0.3), Word('er:', 0.4, 0.5), Word('Know-how', 0.6, 0.7),
            Word('kostet', 0.8, 0.9), Word('3,5', 1.0, 1.1), Word('%', None, None), Word("isn't", 1.2, 1.3),
            Word('it?', 1.4, 1.5)])

    def test_a_word_the_aligner_leaves_out_does_not_untime_the_words_after_it(self):
        replay = ReplayQwen('so war es', [('so', (0.0, 0.1)), ('es', (0.6, 0.7))])
        self.assertEqual(adapter(replay).transcribe(b'', 'de'),
                         [Word('so', 0.0, 0.1), Word('war', None, None), Word('es', 0.6, 0.7)])

    def test_the_adapter_needs_no_model_library_and_nothing_from_the_batch_command(self):
        script = ('import sys; from reference_transcripts import qwen; '
                  'print([name for name in ("torch", "transformers", "qwen_asr", "sherpa_onnx", "numpy", '
                  '"reference_transcripts.run") if name in sys.modules])')
        result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
        self.assertEqual(result.stdout, '[]\n', result.stderr)

    def test_detection_is_asked_for_without_a_forced_language_or_context_and_only_for_the_opening_tokens(self):
        replay = ReplayQwen('', [], detected='German')
        heard = adapter(replay)
        heard.detect_language(array.array('h', [16384, -32768]).tobytes())
        heard.transcribe(b'', 'en')
        self.assertEqual(replay.requests[0], (([0.5, -1.0], 16000), None, False))
        self.assertEqual(replay.bounds, [4, 512])

    def test_a_detected_language_is_named_by_its_take_record_code_and_any_other_as_reported(self):
        detected = {name: adapter(ReplayQwen('', [], detected=name)).detect_language(b'')
                    for name in ('German', 'English', 'French', '')}
        self.assertEqual(detected, {'German': 'de', 'English': 'en', 'French': 'French', '': None})

    def test_silence_is_no_words(self):
        self.assertEqual(adapter(ReplayQwen('', [])).transcribe(b'', 'en'), [])

    def test_the_recorded_output_for_the_sample_becomes_words_with_the_aligner_times(self):
        words = adapter(ReplayQwen(MODEL_PACKAGE_DE_WAV_TEXT, MODEL_PACKAGE_DE_WAV_ITEMS)).transcribe(b'', 'de')
        self.assertEqual(' '.join(word.text for word in words), MODEL_PACKAGE_DE_WAV_TEXT)
        self.assertEqual([(word.start, word.end) for word in words], [span for _, span in MODEL_PACKAGE_DE_WAV_ITEMS])

    def test_a_repeated_word_keeps_its_own_times_beside_an_untimed_symbol(self):
        replay = ReplayQwen('ja – ja ja', [('ja', (0.0, 0.27)), ('ja', (1.17, 1.38)), ('ja', (2.1, 2.53))])
        self.assertEqual(adapter(replay).transcribe(b'', 'de'),
                         [Word('ja', 0.0, 0.27), Word('–', None, None), Word('ja', 1.17, 1.38), Word('ja', 2.1, 2.53)])
