import importlib.util
import sys
import tempfile
import types
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from stop_wait_sweep.replay import SherpaReplay
from stop_wait_sweep.variant import validate


class ReplayTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.replay = SherpaReplay(Namespace(models_root=str(self.root), corpus=str(self.root)))

    def model(self, *names, weights_named=False):
        (self.root / 'm').mkdir()
        for name in names:
            (self.root / 'm' / name).write_bytes(b'x encoder.weights x' if weights_named else b'x')
        (self.root / 'silero_vad.onnx').write_bytes(b'x')

    def test_a_complete_model_folder_is_not_missing_anything(self):
        self.model('encoder.int8.onnx', 'decoder.onnx', 'joiner.onnx', 'tokens.txt')
        self.assertEqual([], self.replay.missing(validate({'model': 'm'})))

    def test_each_missing_file_is_named_and_the_vocabulary_only_for_the_dictionary(self):
        self.model('encoder.int8.onnx', 'decoder.onnx', 'tokens.txt')
        dictionary = validate({'model': 'm', 'decoding': {'method': 'modified_beam_search'},
                               'hotwords': {'file': 'd.txt'}})
        self.assertEqual(['m/joiner.onnx', 'm/bpe.vocab', 'd.txt'], self.replay.missing(dictionary))

    def test_external_weights_the_encoder_names_are_required(self):
        self.model('encoder.onnx', 'decoder.onnx', 'joiner.onnx', 'tokens.txt', weights_named=True)
        self.assertEqual(['m/encoder.weights'], self.replay.missing(validate({'model': 'm'})))

    def test_the_release_app_holds_what_its_manifest_and_asset_lock_pin(self):
        held = self.replay.release_holds()
        self.assertIn('d5be30ebe93c940eddfeb5c6ce2bf67cdbe5d80b2c5a0256a1bbd6c1f6d27da6', held)
        self.assertIn('2144d185b85e7c75077a19afbd8b77f0cb8daf814844c79f213e68e8fbf5a725', held)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'numpy not installed')
    def test_cuts_give_each_chunk_the_time_it_closed_and_the_speech_ends(self):
        import numpy

        class Segment:
            start, samples = 0, [0] * 16000

        class Detector:
            def __init__(self, config, buffer_size_in_seconds):
                self.fed, self.found = 0, []

            def accept_waveform(self, piece):
                before, self.fed = self.fed, self.fed + len(piece)
                if before < 32000 <= self.fed:
                    self.found.append(Segment())

            def is_speech_detected(self):
                return True

            def empty(self):
                return not self.found

            @property
            def front(self):
                return self.found[0]

            def pop(self):
                self.found.pop(0)

        stub = types.ModuleType('sherpa_onnx')
        stub.VoiceActivityDetector = Detector
        stub.VadModelConfig = lambda: types.SimpleNamespace(silero_vad=types.SimpleNamespace())
        with mock.patch.dict(sys.modules, {'sherpa_onnx': stub}):
            sys.modules.pop('stop_wait_sweep.pipeline', None)
            audio = numpy.zeros(48000, dtype=numpy.float32)
            chunks, speech_ends, length = self.replay.cuts(
                validate({'cutting': {'min_chunk_s': 1.0, 'pad_s': 0.5}}), audio, 16000)
        self.assertEqual([(2.0, 0.0, 1.5), (None, 1.5, 3.0)], [chunk[:3] for chunk in chunks])
        self.assertEqual(([1.0], 3.0), (speech_ends, length))
