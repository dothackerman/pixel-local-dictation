import hashlib
import json
import sys
import types
from unittest import mock

import numpy

from owner_corpus.test_store import wav_bytes
from reference_transcripts.test_run import CorpusWorkspace, captured


def fake_sherpa():
    class Stream:
        def accept_waveform(self, rate, samples):
            self.samples = samples

    class Recognizer:
        heard = staticmethod(lambda samples: 'all clear')

        @classmethod
        def from_transducer(cls, **options):
            return cls()

        def create_stream(self):
            return Stream()

        def decode_stream(self, stream):
            stream.result = types.SimpleNamespace(text=self.heard(stream.samples))

    class Detector:
        def __init__(self, config, buffer_size_in_seconds):
            pass

        def accept_waveform(self, samples):
            pass

        def is_speech_detected(self):
            return True

        def empty(self):
            return True

    def config():
        return types.SimpleNamespace(silero_vad=types.SimpleNamespace())

    return types.SimpleNamespace(__version__='fake', OfflineRecognizer=Recognizer, VadModelConfig=config,
                                 VoiceActivityDetector=Detector)


with mock.patch.dict(sys.modules, {'sherpa_onnx': fake_sherpa()}):
    from stop_wait_sweep import pipeline


class ReplayWorkspace(CorpusWorkspace):
    def decode(self, out, *arguments):
        model = self.root / 'models' / 'made-up'
        model.mkdir(parents=True, exist_ok=True)
        for name in ('encoder.onnx', 'decoder.onnx', 'joiner.onnx', 'tokens.txt'):
            (model / name).touch()
        variant = self.root / 'variant.json'
        variant.write_text(json.dumps({'schema': 3, 'name': 'made-up', 'model': 'made-up'}), encoding='utf-8')
        return captured(pipeline.main, [str(variant), str(out), '--models', str(model.parent), *arguments],
                        corpus=self.folder)


class OwnerCorpusReplayTests(ReplayWorkspace):
    def test_the_takes_of_the_owner_corpus_are_decoded_under_their_ids_with_their_audio(self):
        self.take('one', audio=wav_bytes(0.5))
        self.take('two', audio=wav_bytes(1.0))
        self.corpus.add_batch(self.batch)
        out = self.folder / 'run.json'
        status, output = self.decode(out, '--owner-corpus')
        self.assertEqual(status, None, output)
        takes = json.loads(out.read_text(encoding='utf-8'))['takes']
        self.assertEqual([(take['file'], take['audioSha256'], take['audioSeconds'], take['text']) for take in takes],
                         [('one', hashlib.sha256(wav_bytes(0.5)).hexdigest(), 0.5, 'all clear'),
                          ('two', hashlib.sha256(wav_bytes(1.0)).hexdigest(), 1.0, 'all clear')])

    def test_the_replay_of_the_owner_corpus_is_written_only_inside_the_corpus_folder(self):
        self.take('one')
        self.corpus.add_batch(self.batch)
        out = self.root / 'run.json'
        with self.assertRaises(SystemExit) as refused:
            self.decode(out, '--owner-corpus')
        self.assertEqual(refused.exception.code, 2)
        self.assertFalse(out.exists())
