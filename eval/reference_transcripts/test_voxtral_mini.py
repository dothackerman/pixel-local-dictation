import array
import subprocess
import sys
import types
import unittest

from reference_transcripts import voxtral_mini
from reference_transcripts.segment import Word


MODEL_PACKAGE_DE_WAV_TEXT = 'Alles hat ein Ende, nur die Wurst hat zwei.'
PROMPT_TOKENS = 3


class Inputs(dict):
    def to(self, device, dtype):
        self.moved = device, dtype
        return self


class Generated:
    def __getitem__(self, selection):
        self.selection = selection
        return 'new tokens'


class ReplayVoxtral:
    device, dtype = 'some-device', 'some-dtype'

    def __init__(self, text):
        self.text = text
        self.requests = []

    def apply_transcription_request(self, audio, model_id, language, sampling_rate, format):
        self.requests.append((audio, model_id, language, sampling_rate, format))
        self.inputs = Inputs(input_ids=types.SimpleNamespace(shape=(1, PROMPT_TOKENS)), input_features='features')
        return self.inputs

    def generate(self, **inputs):
        self.generated, self.outputs = inputs, Generated()
        return self.outputs

    def batch_decode(self, tokens, skip_special_tokens):
        self.decoded = tokens, skip_special_tokens
        return [self.text]


def adapter(replay):
    return voxtral_mini.VoxtralMini(replay, replay, list)


class VoxtralMiniTests(unittest.TestCase):
    def test_a_segment_is_asked_for_as_a_transcription_in_the_forced_language_into_untimed_words(self):
        replay = ReplayVoxtral(MODEL_PACKAGE_DE_WAV_TEXT)
        words = adapter(replay).transcribe(array.array('h', [16384, -32768]).tobytes(), 'de')
        self.assertEqual(words, [Word(word, None, None) for word in MODEL_PACKAGE_DE_WAV_TEXT.split()])
        self.assertEqual(replay.requests, [([[0.5, -1.0]], 'Voxtral-Mini-3B-2507', 'de', 16000, ['wav'])])
        self.assertEqual(replay.inputs.moved, ('some-device', 'some-dtype'))
        self.assertEqual(replay.generated, {**replay.inputs, 'max_new_tokens': 500, 'do_sample': False})
        self.assertEqual(replay.outputs.selection, (slice(None), slice(PROMPT_TOKENS, None)))
        self.assertEqual(replay.decoded, ('new tokens', True))

    def test_the_adapter_needs_no_model_library_and_nothing_from_the_batch_command(self):
        script = ('import sys; from reference_transcripts import voxtral_mini; '
                  'print([name for name in ("torch", "transformers", "mistral_common", "soundfile", "sherpa_onnx", '
                  '"numpy", "reference_transcripts.run") if name in sys.modules])')
        result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
        self.assertEqual(result.stdout, '[]\n', result.stderr)


if __name__ == '__main__':
    unittest.main()
