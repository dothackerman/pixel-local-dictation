import array
import subprocess
import sys
import types
import unittest

from reference_transcripts import cohere
from reference_transcripts.segment import Word

MODEL_PACKAGE_DE_WAV_TEXT = 'Alles hat ein Ende, nur die Wurst hat zwei.'
MODEL_PACKAGE_DE_WAV_TIMES = [('Alles', (0.05, 0.4)), ('hat', (0.4, 0.55)), ('ein', (0.6, 0.76)),
                              ('Ende,', (0.81, 1.2)), ('nur', (1.3, 1.52)), ('die', (1.52, 1.7)),
                              ('Wurst', (1.7, 2.02)), ('hat', (2.02, 2.18)), ('zwei.', (2.18, 2.67))]


class Inputs(dict):
    def to(self, device, dtype):
        self.moved = device, dtype
        return self


class ReplayCohere:
    device, dtype = 'some-device', 'some-dtype'

    def __init__(self, text, times):
        self.text = text
        self.times = times
        self.requests = []

    def apply_transcription_request(self, audio, language, transcript_mode):
        self.requests.append((audio, language, transcript_mode))
        self.inputs = Inputs(input_features='features', attention_mask='mask', audio_chunk_index=[(0, None)])
        return self.inputs

    def generate(self, **inputs):
        self.generated = inputs
        return types.SimpleNamespace(sequences='sequences', alignment_logits='logits')

    def decode(self, sequences, skip_special_tokens, audio_chunk_index):
        self.decoded = sequences, skip_special_tokens, audio_chunk_index
        return [self.text]

    def align_word_timestamps(self, transcriptions, alignment_logits, attention_mask, language, audio_chunk_index):
        self.aligned = transcriptions, alignment_logits, attention_mask, language, audio_chunk_index
        return [{'text': self.text, 'chunks': [{'text': word, 'timestamp': span} for word, span in self.times],
                 'unaligned_words': [], 'alignment_error': None}]


def adapter(replay):
    return cohere.Cohere(replay, replay, list)


class CohereTests(unittest.TestCase):
    def test_a_segment_is_transcribed_verbatim_in_the_forced_language_into_timed_words(self):
        replay = ReplayCohere(MODEL_PACKAGE_DE_WAV_TEXT, MODEL_PACKAGE_DE_WAV_TIMES)
        words = adapter(replay).transcribe(array.array('h', [16384, -32768]).tobytes(), 'de')
        self.assertEqual(words, [Word(text, *span) for text, span in MODEL_PACKAGE_DE_WAV_TIMES])
        self.assertEqual(replay.requests, [([0.5, -1.0], 'de', 'verbatim')])
        self.assertEqual(replay.inputs.moved, ('some-device', 'some-dtype'))
        self.assertEqual(replay.generated, {**replay.inputs, 'return_alignment_logits': True})
        self.assertEqual(replay.decoded, ('sequences', True, [(0, None)]))
        self.assertEqual(replay.aligned, ([MODEL_PACKAGE_DE_WAV_TEXT], 'logits', 'mask', 'de', [(0, None)]))

    def test_a_word_the_alignment_leaves_out_stays_in_the_transcript_without_times(self):
        times = [('a', (0.0, 0.1)), ('50', (0.3, 0.4)), ('...', (0.6, 0.7)), ('b', (0.8, 0.9))]
        words = adapter(ReplayCohere('a – 50 % … b', times)).transcribe(b'', 'de')
        self.assertEqual(words, [Word('a', 0.0, 0.1), Word('–', None, None), Word('50', 0.3, 0.4), Word('%', None, None),
                                 Word('…', 0.6, 0.7), Word('b', 0.8, 0.9)])

    def assert_times(self, text, *expected):
        times = [(word, span) for word, span in expected if span != (None, None)]
        words = adapter(ReplayCohere(text, times)).transcribe(b'', 'de')
        self.assertEqual(words, [Word(word, *span) for word, span in expected])

    def test_a_repeated_word_keeps_its_own_times_beside_an_untimed_symbol(self):
        self.assert_times('ja – ja ja', ('ja', (0.0, 0.27)), ('–', (None, None)), ('ja', (1.17, 1.38)),
                          ('ja', (2.1, 2.53)))

    def test_a_repeat_at_the_start_keeps_its_own_times(self):
        self.assert_times('ja ja – ja gut', ('ja', (0.0, 0.27)), ('ja', (0.3, 0.5)), ('–', (None, None)),
                          ('ja', (1.17, 1.38)), ('gut', (1.4, 1.6)))

    def test_a_repeat_at_the_end_keeps_its_own_times(self):
        self.assert_times('gut – nein nein', ('gut', (0.0, 0.27)), ('–', (None, None)), ('nein', (1.17, 1.38)),
                          ('nein', (2.1, 2.53)))

    def test_an_untimed_symbol_between_two_words_takes_nothing_from_them(self):
        self.assert_times('eins – zwei', ('eins', (0.0, 0.27)), ('–', (None, None)), ('zwei', (1.17, 1.38)))

    def test_a_word_the_aligner_writes_differently_does_not_untime_the_words_after_it(self):
        words = adapter(ReplayCohere('so naïve war es', [('so', (0.0, 0.1)), ('naive', (0.2, 0.3)), ('war', (0.4, 0.5)),
                                                          ('es', (0.6, 0.7))])).transcribe(b'', 'de')
        self.assertEqual(words, [Word('so', 0.0, 0.1), Word('naïve', None, None), Word('war', 0.4, 0.5),
                                 Word('es', 0.6, 0.7)])

    def test_silence_is_no_words(self):
        self.assertEqual(adapter(ReplayCohere('', [])).transcribe(b'', 'en'), [])

    def test_the_adapter_needs_no_model_library_and_nothing_from_the_batch_command(self):
        script = ('import sys; from reference_transcripts import cohere; '
                  'print([name for name in ("torch", "transformers", "sherpa_onnx", "numpy", '
                  '"reference_transcripts.run") if name in sys.modules])')
        result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
        self.assertEqual(result.stdout, '[]\n', result.stderr)
