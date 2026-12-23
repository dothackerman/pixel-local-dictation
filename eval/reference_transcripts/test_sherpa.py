import array
import subprocess
import sys
import types
import unittest

from reference_transcripts import sherpa
from reference_transcripts.segment import Segment

MODEL_PACKAGE_DE_WAV_TEXT = 'Alles hat ein Ende, nur die Wurst hat zwei.'
MODEL_PACKAGE_DE_WAV_SPEECH = (2144, 41376)


class ReplayRecognizer:
    def __init__(self, *texts):
        self.texts = list(texts)
        self.streams = []

    def create_stream(self):
        stream = types.SimpleNamespace(options={}, samples=None, result=None)
        stream.set_option = stream.options.__setitem__
        stream.accept_waveform = lambda rate, samples: setattr(stream, 'samples', (rate, list(samples)))
        self.streams.append(stream)
        return stream

    def decode_stream(self, stream):
        stream.result = types.SimpleNamespace(text=self.texts.pop(0), timestamps=[])


class ReplayDetector:
    def __init__(self, *spans):
        self.spans = spans
        self.fed = 0
        self.found = []

    def __call__(self, config, buffer_size_in_seconds):
        return self

    def accept_waveform(self, samples):
        self.fed += len(samples)

    def flush(self):
        self.found = [types.SimpleNamespace(start=start, samples=[0.0] * size) for start, size in self.spans]

    def empty(self):
        return not self.found

    @property
    def front(self):
        return self.found[0]

    def pop(self):
        del self.found[0]


def library(detector):
    def config():
        return types.SimpleNamespace(silero_vad=types.SimpleNamespace(window_size=512))

    return types.SimpleNamespace(VadModelConfig=config, VoiceActivityDetector=detector)


class CohereTests(unittest.TestCase):
    def test_a_segment_is_decoded_in_the_forced_language_into_words_without_times(self):
        recognizer = ReplayRecognizer(MODEL_PACKAGE_DE_WAV_TEXT)
        audio = array.array('h', [16384, -32768]).tobytes()
        words = sherpa.Cohere(recognizer).transcribe(audio, 'de')
        self.assertEqual([word.text for word in words],
                         ['Alles', 'hat', 'ein', 'Ende,', 'nur', 'die', 'Wurst', 'hat', 'zwei.'])
        self.assertEqual({(word.start, word.end) for word in words}, {(None, None)})
        self.assertEqual([stream.options for stream in recognizer.streams], [{'language': 'de'}])
        self.assertEqual(recognizer.streams[0].samples, (16000, [0.5, -1.0]))

    def test_the_model_needs_nothing_from_the_batch_command(self):
        script = 'import sys; from reference_transcripts import sherpa; print("reference_transcripts.run" in sys.modules)'
        result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
        self.assertEqual(result.stdout, 'False\n', result.stderr)


class SegmenterTests(unittest.TestCase):
    def cut(self, samples, *spans):
        detector = ReplayDetector(*spans)
        result = sherpa.segmenter(library(detector), 'vad.onnx')(bytes(samples * 2))
        self.assertEqual(detector.fed, samples)
        return result

    def test_the_speech_spans_of_the_detector_are_the_segments(self):
        self.assertEqual(self.cut(44025, MODEL_PACKAGE_DE_WAV_SPEECH), [Segment(2144, 43520)])

    def test_a_span_never_ends_past_the_recording(self):
        self.assertEqual(self.cut(1000, (600, 512)), [Segment(600, 1000)])

    def test_a_span_longer_than_the_model_takes_whole_is_split(self):
        self.assertEqual(self.cut(1_000_000, (100, 970_000)), [Segment(100, 480_100), Segment(480_100, 960_100), Segment(960_100, 970_100)])
