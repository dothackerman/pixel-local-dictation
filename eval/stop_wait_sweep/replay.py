import hashlib
import json
import re
import time
from pathlib import Path

RATE = 16000
REPOSITORY = Path(__file__).resolve().parents[2]
ADOPTED = REPOSITORY / 'app/src/main/res/raw/adopted_configuration.json'
ASSET_LOCK = REPOSITORY / 'app/assets.lock'
VOICE_ACTIVITY_MODEL = 'silero_vad.onnx'


class SherpaReplay:
    def __init__(self, options):
        self.models, self.corpus = Path(options.models_root), Path(options.corpus)
        self.hashes, self.cut = {}, {}

    def read(self, path):
        from stop_wait_sweep import pipeline
        return pipeline.read_wav(str(path))

    def missing(self, variant):
        folder = self.models / variant['model']
        stems = ['encoder', 'decoder', 'joiner']
        absent = [f"{variant['model']}/{stem}.onnx" for stem in stems
                  if not any(stem in path.name for path in folder.glob('*.onnx'))]
        for path in folder.glob('*encoder*.onnx'):
            weights = path.name.split('.')[0] + '.weights'
            if weights.encode() in path.read_bytes() and not (folder / weights).is_file():
                absent.append(f"{variant['model']}/{weights}")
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

    def files(self, variant):
        from stop_wait_sweep import pipeline
        folder = self.models / variant['model']
        used = [Path(pipeline.one(str(folder), stem)) for stem in ('encoder', 'decoder', 'joiner')]
        used += [path for path in folder.glob(used[0].name.split('.')[0] + '.weights')]
        used.append(Path(pipeline.tokens(str(folder))))
        if variant['hotwords']['file']:
            used += folder.glob('*.vocab')
        return {f"{variant['model']}/{path.name}": self.digest(path) for path in used}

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
            chunks, speech_ends = pipeline.cut(variant, str(self.models / VOICE_ACTIVITY_MODEL), audio, feed)
            self.cut[key] = ([(None if closed is None else closed / RATE, start / RATE,
                               (start + len(chunk)) / RATE, speech, chunk)
                              for closed, start, chunk, speech in chunks],
                             [end / RATE for end in speech_ends], len(audio) / RATE)
        return self.cut[key]

    def decoder(self, variant):
        import numpy
        from stop_wait_sweep import pipeline
        hotwords = variant['hotwords']['file']
        recognizer = pipeline.recognizer(variant, str(self.models),
                                         str(self.corpus / 'lab' / hotwords) if hotwords else '')
        recognizer.transcribe(numpy.zeros(RATE, dtype=numpy.float32))

        def decode(audio):
            started = time.perf_counter()
            text = recognizer.transcribe(audio)
            return text, time.perf_counter() - started

        return decode

    def join(self, variant, texts):
        from stop_wait_sweep import pipeline
        return pipeline.post_join(variant, texts)
