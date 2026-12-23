import types
import unittest

from reference_transcripts import sherpa
from reference_transcripts.segment import Segment

MODEL_PACKAGE_DE_WAV_SPEECH = (2144, 41376)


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
