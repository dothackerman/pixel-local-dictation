import array
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

from reference_transcripts import cohere
from reference_transcripts.segment import Word

GERMAN_SAMPLE_TEXT = 'Alles hat ein Ende, nur die Wurst hat zwei.'
GERMAN_SAMPLE_TIMES = [('Alles', (0.05, 0.4)), ('hat', (0.4, 0.55)), ('ein', (0.6, 0.76)), ('Ende,', (0.81, 1.2)),
                       ('nur', (1.3, 1.52)), ('die', (1.52, 1.7)), ('Wurst', (1.7, 2.02)), ('hat', (2.02, 2.18)),
                       ('zwei.', (2.18, 2.67))]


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
        replay = ReplayCohere(GERMAN_SAMPLE_TEXT, GERMAN_SAMPLE_TIMES)
        words = adapter(replay).transcribe(array.array('h', [16384, -32768]).tobytes(), 'de')
        self.assertEqual(words, [Word(text, *span) for text, span in GERMAN_SAMPLE_TIMES])
        self.assertEqual(replay.requests, [([0.5, -1.0], 'de', 'verbatim')])
        self.assertEqual(replay.inputs.moved, ('some-device', 'some-dtype'))
        self.assertEqual(replay.generated, {**replay.inputs, 'return_alignment_logits': True})
        self.assertEqual(replay.decoded, ('sequences', True, [(0, None)]))
        self.assertEqual(replay.aligned, ([GERMAN_SAMPLE_TEXT], 'logits', 'mask', 'de', [(0, None)]))

    def test_a_word_the_alignment_leaves_out_stays_in_the_transcript_without_times(self):
        times = [('a', (0.0, 0.1)), ('50', (0.3, 0.4)), ('...', (0.6, 0.7)), ('b', (0.8, 0.9))]
        words = adapter(ReplayCohere('a – 50 % … b', times)).transcribe(b'', 'de')
        self.assertEqual(words, [Word('a', 0.0, 0.1), Word('–', None, None), Word('50', 0.3, 0.4), Word('%', None, None),
                                 Word('…', 0.6, 0.7), Word('b', 0.8, 0.9)])

    def test_silence_is_no_words(self):
        self.assertEqual(adapter(ReplayCohere('', [])).transcribe(b'', 'en'), [])

    def test_missing_model_files_are_named_before_the_model_libraries_are_needed(self):
        with tempfile.TemporaryDirectory() as models:
            folder = Path(models) / 'cohere-transcribe-2.0'
            folder.mkdir()
            (folder / 'config.json').write_text('{}')
            with self.assertRaises(FileNotFoundError) as refused:
                cohere.load(Path(models))
        self.assertIn(str(folder / 'model.safetensors'), str(refused.exception))
        self.assertIn(str(folder / 'alignment_tokenizer' / 'tokenizer.json'), str(refused.exception))
        self.assertNotIn(str(folder / 'config.json'), str(refused.exception))

    def test_the_adapter_needs_no_model_library_and_nothing_from_the_batch_command(self):
        script = ('import sys; from reference_transcripts import cohere; '
                  'print([name for name in ("torch", "transformers", "sherpa_onnx", "numpy", '
                  '"reference_transcripts.run") if name in sys.modules])')
        result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
        self.assertEqual(result.stdout, '[]\n', result.stderr)
