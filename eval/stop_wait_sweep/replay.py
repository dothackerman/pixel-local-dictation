import contextlib
import hashlib
import json
import os
import re
import time
from pathlib import Path

from stop_wait_sweep.stop_wait import Chunk, Cuts

RATE = 16000
REPOSITORY = Path(__file__).resolve().parents[2]
ADOPTED = REPOSITORY / 'app/src/main/res/raw/adopted_configuration.json'
ASSET_LOCK = REPOSITORY / 'app/assets.lock'
VOICE_ACTIVITY_MODEL = 'silero_vad.onnx'


class SherpaReplay:
    def __init__(self, options):
        self.models, self.corpus = Path(options.models_root), Path(options.corpus)
        self.log = Path(options.out or self.corpus / 'sweep') / 'native.log'
        self.hashes, self.cut, self.named = {}, {}, {}

    @contextlib.contextmanager
    def native(self):
        self.log.parent.mkdir(parents=True, exist_ok=True)
        saved = os.dup(2)
        try:
            with self.log.open('ab') as log:
                os.dup2(log.fileno(), 2)
                yield
        finally:
            os.dup2(saved, 2)
            os.close(saved)

    def read(self, path):
        from stop_wait_sweep import pipeline
        return pipeline.read_wav(str(path))

    def missing(self, variant):
        folder = self.models / variant['model']
        stems = ['encoder', 'decoder', 'joiner']
        absent = [f"{variant['model']}/{stem}.onnx" for stem in stems
                  if not any(stem in path.name for path in folder.glob('*.onnx'))]
        for path in folder.glob('*encoder*.onnx'):
            weights = self.weights(path)
            if weights and not weights.is_file():
                absent.append(f"{variant['model']}/{weights.name}")
        if not list(folder.glob('*tokens.txt')):
            absent.append(f"{variant['model']}/tokens.txt")
        hotwords = variant['hotwords']['file']
        if hotwords and not list(folder.glob('*.vocab')):
            absent.append(f"{variant['model']}/bpe.vocab")
        if hotwords and not (self.corpus / 'lab' / hotwords).is_file():
            absent.append(hotwords)
        if not (self.models / VOICE_ACTIVITY_MODEL).is_file():
            absent.append(VOICE_ACTIVITY_MODEL)
        return absent

    def weights(self, encoder):
        if encoder not in self.named:
            beside = encoder.with_name(encoder.name.split('.')[0] + '.weights')
            self.named[encoder] = beside if beside.name.encode() in encoder.read_bytes() else None
        return self.named[encoder]

    def artifacts(self, variant):
        from stop_wait_sweep import pipeline
        folder = self.models / variant['model']
        encoder, decoder, joiner = (Path(pipeline.one(str(folder), stem)) for stem in ('encoder', 'decoder', 'joiner'))
        used = [encoder, decoder, joiner, Path(pipeline.tokens(str(folder)))]
        used += [weights for weights in [self.weights(encoder)] if weights]
        hotwords = variant['hotwords']['file']
        if hotwords:
            used += folder.glob('*.vocab')
        found = {f"{variant['model']}/{path.name}": self.digest(path) for path in used}
        found[VOICE_ACTIVITY_MODEL] = self.digest(self.models / VOICE_ACTIVITY_MODEL)
        if hotwords:
            found[hotwords] = self.digest(self.corpus / 'lab' / hotwords)
        return found

    def version(self):
        import sherpa_onnx
        return 'sherpa-onnx ' + sherpa_onnx.__version__

    def digest(self, path):
        if path not in self.hashes:
            with path.open('rb') as stream:
                self.hashes[path] = hashlib.file_digest(stream, 'sha256').hexdigest()
        return self.hashes[path]

    def release_holds(self):
        pinned = set(json.loads(ADOPTED.read_text(encoding='utf-8'))['artifacts'].values())
        return pinned | set(re.findall(r'\b[0-9a-f]{64}\b', ASSET_LOCK.read_text(encoding='utf-8')))

    def key(self, audio):
        return hashlib.sha256(audio.tobytes()).digest()

    def cuts(self, variant, audio, feed):
        from stop_wait_sweep import pipeline
        key = json.dumps(variant['cutting'], sort_keys=True), self.key(audio), feed
        if key not in self.cut:
            with self.native():
                chunks, speech_ends = pipeline.cut(variant, str(self.models / VOICE_ACTIVITY_MODEL), audio, feed)
            found = [Chunk(None if closed is None else closed / RATE, start / RATE, (start + len(chunk)) / RATE,
                           speech, chunk) for closed, start, chunk, speech in chunks]
            self.cut[key] = Cuts(found, [end / RATE for end in speech_ends], len(audio) / RATE)
        return self.cut[key]

    def decoder(self, variant):
        import numpy
        from stop_wait_sweep import pipeline
        hotwords = variant['hotwords']['file']
        with self.native():
            recognizer = pipeline.recognizer(variant, str(self.models),
                                             str(self.corpus / 'lab' / hotwords) if hotwords else '')
            recognizer.transcribe(numpy.zeros(RATE, dtype=numpy.float32))

        def decode(audio):
            with self.native():
                started = time.perf_counter()
                text = recognizer.transcribe(audio)
                spent = time.perf_counter() - started
            return text, spent

        return decode

    def join(self, variant, texts):
        from stop_wait_sweep import pipeline
        return pipeline.post_join(variant, texts)
