import array
import subprocess
import sys
import unittest

from reference_transcripts import whisper
from reference_transcripts.segment import Word


MODEL_PACKAGE_DE_WAV_TEXT = ' Alles hat ein Ende, nur die Wurst hat zwei.'
MODEL_PACKAGE_DE_WAV_CHUNKS = [(' Alles', (0.0, 0.16)), (' hat', (0.16, 0.4)), (' ein', (0.4, 0.64)),
                               (' Ende,', (0.64, 1.14)), (' nur', (1.14, 1.38)), (' die', (1.38, 1.56)),
                               (' Wurst', (1.56, 1.92)), (' hat', (1.92, 2.08)), (' zwei.', (2.08, 2.44))]


class ReplayPipeline:
    def __init__(self, text, chunks):
        self.text = text
        self.chunks = chunks
        self.requests = []

    def __call__(self, audio, return_timestamps, generate_kwargs):
        self.requests.append((audio, return_timestamps, generate_kwargs))
        chunks = [{'text': text, 'timestamp': span} for text, span in self.chunks]
        return {'text': self.text, 'chunks': chunks}


def adapter(replay):
    return whisper.Whisper(replay, list)


class WhisperTests(unittest.TestCase):
    def test_a_segment_is_transcribed_in_the_forced_language_without_a_prompt_into_timed_words(self):
        replay = ReplayPipeline(MODEL_PACKAGE_DE_WAV_TEXT, MODEL_PACKAGE_DE_WAV_CHUNKS)
        words = adapter(replay).transcribe(array.array('h', [16384, -32768]).tobytes(), 'de')
        self.assertEqual(words, [Word(text.strip(), *span) for text, span in MODEL_PACKAGE_DE_WAV_CHUNKS])
        self.assertEqual(replay.requests, [({'raw': [0.5, -1.0], 'sampling_rate': 16000}, 'word',
                                            {'language': 'de', 'task': 'transcribe', 'num_beams': 1})])

    def test_a_word_the_library_splits_at_its_punctuation_is_one_word_over_both_times(self):
        replay = ReplayPipeline(' Know-how zählt.', [(' Know', (0.1, 0.3)), ('-how', (0.3, 0.6)),
                                                    (' zählt.', (0.7, 1.0))])
        self.assertEqual(adapter(replay).transcribe(b'', 'de'),
                         [Word('Know-how', 0.1, 0.6), Word('zählt.', 0.7, 1.0)])

    def test_no_text_is_no_words(self):
        self.assertEqual(adapter(ReplayPipeline('', [])).transcribe(b'', 'en'), [])

    def test_the_adapter_needs_no_model_library_and_nothing_from_the_batch_command(self):
        script = ('import sys; from reference_transcripts import whisper; '
                  'print([name for name in ("torch", "transformers", "sherpa_onnx", "numpy", '
                  '"reference_transcripts.run") if name in sys.modules])')
        result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
        self.assertEqual(result.stdout, '[]\n', result.stderr)


if __name__ == '__main__':
    unittest.main()
