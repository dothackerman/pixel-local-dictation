import contextlib
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
import wave
from argparse import Namespace
from pathlib import Path
from unittest import mock

from stop_wait_sweep import sweep
from stop_wait_sweep.replay import SherpaReplay
from stop_wait_sweep.variant import validate


class ReplayTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.replay = SherpaReplay(Namespace(models_root=str(self.root), corpus=str(self.root),
                                             out=str(self.root / 'out')))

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

    def test_the_artifacts_of_candidate_a_are_named_as_its_manifest_names_them(self):
        pinned = json.loads(sweep.MANIFEST.read_text())
        folder = self.root / 'parakeet-v3-fp32'
        folder.mkdir()
        (self.root / 'lab').mkdir()
        names = [name.removeprefix('models/') for name in pinned['artifacts']]
        contents = {name: name.encode() for name in names}
        contents['parakeet-v3-fp32/encoder.onnx'] += b' encoder.weights'
        for name, content in contents.items():
            path = self.root / 'lab' / name if name.endswith('.txt') and '/' not in name else self.root / name
            path.write_bytes(content)
        with self.stubbed():
            found = self.replay.artifacts(validate(pinned['variant']))
        self.assertEqual({name: hashlib.sha256(content).hexdigest() for name, content in contents.items()}, found)

    def test_the_runtime_version_is_the_one_of_the_library(self):
        with self.stubbed():
            self.assertEqual('sherpa-onnx stub', self.replay.version())

    def test_the_release_app_holds_what_its_manifest_and_asset_lock_pin(self):
        held = self.replay.release_holds()
        self.assertIn('d5be30ebe93c940eddfeb5c6ce2bf67cdbe5d80b2c5a0256a1bbd6c1f6d27da6', held)
        self.assertIn('2144d185b85e7c75077a19afbd8b77f0cb8daf814844c79f213e68e8fbf5a725', held)

    @contextlib.contextmanager
    def stubbed(self, speech_after_the_first_chunk=True, prints=None):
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
                return speech_after_the_first_chunk

            def empty(self):
                return not self.found

            @property
            def front(self):
                return self.found[0]

            def pop(self):
                self.found.pop(0)

        class Stream:
            def accept_waveform(self, rate, samples):
                self.result = types.SimpleNamespace(text=f'heard {len(samples) / rate:g} s')

        class Recognizer:
            @staticmethod
            def from_transducer(**settings):
                if prints:
                    os.write(2, prints.encode())
                return Recognizer()

            def create_stream(self):
                return Stream()

            def decode_stream(self, stream):
                pass

        stub = types.ModuleType('sherpa_onnx')
        stub.__version__ = 'stub'
        stub.VoiceActivityDetector = Detector
        stub.VadModelConfig = lambda: types.SimpleNamespace(silero_vad=types.SimpleNamespace())
        stub.OfflineRecognizer = Recognizer
        with mock.patch.dict(sys.modules, {'sherpa_onnx': stub}):
            sys.modules.pop('stop_wait_sweep.pipeline', None)
            yield importlib.import_module('stop_wait_sweep.pipeline')
        sys.modules.pop('stop_wait_sweep.pipeline', None)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'numpy not installed')
    def test_the_pipeline_replay_skips_silent_chunks_and_joins_the_others(self):
        import numpy
        self.model('encoder.onnx', 'decoder.onnx', 'joiner.onnx', 'tokens.txt')
        take = self.root / 'take.wav'
        with wave.open(str(take), 'wb') as written:
            written.setnchannels(1)
            written.setsampwidth(2)
            written.setframerate(16000)
            written.writeframes(numpy.zeros(48000, dtype=numpy.int16).tobytes())
        with self.stubbed(speech_after_the_first_chunk=False) as pipeline:
            variant = validate({'model': 'm', 'cutting': {'min_chunk_s': 1.0, 'pad_s': 0.5},
                                'post': {'skip_silent_chunks': True}})
            report = pipeline.run(variant, str(self.root), [str(take)], None, 'vad')
        chunks = report['takes'][0]['chunks']
        self.assertEqual([None, True], [chunk.get('skipped') for chunk in chunks])
        self.assertEqual('heard 1.5 s', report['takes'][0]['text'])

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'numpy not installed')
    def test_what_the_recognizer_prints_goes_to_a_log_in_the_results_folder(self):
        import numpy
        self.model('encoder.onnx', 'decoder.onnx', 'joiner.onnx', 'tokens.txt')
        with self.stubbed(prints=str(self.root / 'lab/private.txt')), tempfile.TemporaryFile() as captured:
            saved = os.dup(2)
            os.dup2(captured.fileno(), 2)
            try:
                decode = self.replay.decoder(validate({'model': 'm'}))
                decode(numpy.zeros(16000, dtype=numpy.float32))
            finally:
                os.dup2(saved, 2)
                os.close(saved)
            captured.seek(0)
            self.assertEqual(b'', captured.read())
        self.assertIn('lab/private.txt', (self.root / 'out/native.log').read_text())

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'numpy not installed')
    def test_cuts_give_each_chunk_the_time_it_closed_and_the_speech_ends(self):
        import numpy
        with self.stubbed():
            audio = numpy.zeros(48000, dtype=numpy.float32)
            cuts = self.replay.cuts(validate({'cutting': {'min_chunk_s': 1.0, 'pad_s': 0.5}}), audio, 16000)
        self.assertEqual([(2.0, 0.0, 1.5), (None, 1.5, 3.0)],
                         [(chunk.closed, chunk.start, chunk.end) for chunk in cuts.chunks])
        self.assertEqual(([1.0], 3.0), (cuts.speech_ends, cuts.length))
