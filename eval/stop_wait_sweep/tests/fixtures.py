import json
import random
from pathlib import Path

from stop_wait_sweep.stop_wait import Chunk, Cuts
from stop_wait_sweep.sweep import git

GOLDEN = Path(__file__).resolve().parents[3] / 'app/src/test/golden/manifest/candidate_a.json'
DICTIONARY = ['Saxby']
TAKES = {
    'one.wav': ('en', [['we did not meet Saxby', 4.0], ['the train leaves at nine', 5.0], ['see you there', 3.0]]),
    'two.wav': ('de', [['wir gehen heute nicht', 6.0], ['der Zug kommt bald', 18.0]]),
}
CLIPS = {'en-1': ('en', [['open the door', 3.0]]), 'de-1': ('de', [['mach das Fenster zu', 2.0]])}
PAUSE = 1.0
MODEL_FILES = ('encoder.onnx', 'decoder.onnx', 'joiner.onnx', 'tokens.txt', 'bpe.vocab')
RATES = {'parakeet-v3-fp32': 0.2, 'parakeet-v3-matmul8': 0.1, 'var-A-enc8': 0.08, 'old-dict-fp32': 0.2}
HELD = ('sha-encoder-parakeet-v3-fp32', 'sha-decoder', 'sha-vocab', 'sha-vad')


def reference(phrases):
    return ' '.join(text for text, _ in phrases)


def artifacts(model, dictionary='sha-dictionary', encoder='encoder.onnx'):
    found = {f'{model}/{encoder}': 'sha-encoder-' + model, model + '/decoder.onnx': 'sha-decoder',
             'silero_vad.onnx': 'sha-vad'}
    if dictionary:
        found[model + '/bpe.vocab'] = 'sha-vocab'
        found['issue11-dictionary.txt'] = dictionary
    return found


def phone_take(number, chunks, fixed, rate, overhead, late, events):
    base = number * 10**12
    at, finish, decoded, busy = 0.0, 0.0, [], False
    for index, audio in enumerate(chunks):
        last = index == len(chunks) - 1
        at += audio
        closed = at if last else at + 0.4
        events.append({'phase': 'chunkReady', 'ns': base + round((closed + (0.01 if last else 0)) * 1e9)})
        spent = fixed + rate * audio
        busy = busy or (last and finish > closed)
        finish = max(finish, closed) + spent
        decoded.append({'audioSeconds': audio, 'decodeMs': spent * 1000})
    return {'chunks': decoded, 'audioSeconds': at, 'residualSamples': round(chunks[-1] * 16000),
            'stopState': {'active': busy, 'queued': 0}, 'stopToFinalMs': (finish - at + overhead + late) * 1000,
            'session': {'eventsNs': {'firstAudio': base, 'stopRequested': base + round(at * 1e9),
                                     'takeEnded': base + round((at + 100) * 1e9)}}}


class Fake:
    def __init__(self, absent=(), jitter=False, held=HELD, per_chunk=0.0, fail_after=None, dictionary='sha-dictionary',
                 encoder='encoder.onnx', version='fake 1', noisy_feeds=(), slow_loads=(), mistakes=None, rates=None,
                 first_use=1.0, broken=()):
        self.first_use, self.broken = first_use, set(broken)
        self.noisy_feeds, self.slow_loads = set(noisy_feeds), set(slow_loads)
        self.mistakes, self.rates = mistakes or {}, dict(RATES, **(rates or {}))
        self.absent, self.jitter, self.held = set(absent), jitter, set(held)
        self.per_chunk, self.fail_after = per_chunk, fail_after
        self.dictionary, self.encoder, self.runtime = dictionary, encoder, version
        self.random = random.Random()
        self.decoded, self.loaded = [], 0

    def read(self, path):
        return json.loads(path.read_text())

    def missing(self, variant):
        names = [variant['model'] + '/' + name for name in MODEL_FILES
                 if name != 'bpe.vocab' or variant['hotwords']['file']]
        return [name for name in names if name in self.absent]

    def artifacts(self, variant):
        if variant['model'] in self.broken:
            raise FileNotFoundError(variant['model'])
        return artifacts(variant['model'], variant['hotwords']['file'] and self.dictionary, self.encoder)

    def version(self):
        return self.runtime

    def release_holds(self):
        return self.held

    def cuts(self, variant, audio, feed):
        pad = variant['cutting']['pad_s']
        chunks, speech_ends, held, start, at = [], [], [], 0.0, 0.0
        for text, seconds in audio:
            end = at + seconds
            speech_ends.append(end)
            held.append(text)
            at = end + PAUSE
            if end + pad - start >= variant['cutting']['min_chunk_s']:
                chunks.append(Chunk(end + variant['cutting']['min_silence_s'], start, end + pad, True, held))
                start, held = end + pad, []
        if at > start:
            chunks.append(Chunk(None, start, at, bool(held), held))
        if feed in self.noisy_feeds:
            chunks = [chunk._replace(audio=[*chunk.audio, '~']) for chunk in chunks]
        return Cuts(chunks, speech_ends, at)

    def key(self, audio):
        return json.dumps(audio).encode()

    def decoder(self, variant):
        model, beam = variant['model'], variant['decoding']['method'] == 'modified_beam_search'
        rate = self.rates[model] * (1 + variant['decoding']['max_active_paths'] / 16 * beam) * 4 / variant['threads']
        self.loaded += 1
        load, seen = self.loaded, []

        def decode(audio):
            if len(self.decoded) == self.fail_after:
                raise KeyboardInterrupt
            self.decoded.append((variant['name'], audio))
            words = [part for part in audio if part != '~']
            text = ' '.join(words)
            if '~' in audio:
                text = text.replace('nine', 'five')
            if model == 'parakeet-v3-matmul8':
                text = text.replace('did not', 'did')
            for right, wrong in self.mistakes.get(model, []):
                text = text.replace(right, wrong)
            if not variant['hotwords']['file']:
                text = text.replace('Saxby', 'Sax bee')
            seconds = sum(len(part.split()) for part in words) * rate + self.per_chunk
            if load in self.slow_loads:
                seconds *= 2
            if audio not in seen:
                seen.append(audio)
                seconds *= self.first_use
            return text, seconds * (self.random.uniform(0.5, 1.5) if self.jitter else 1)

        return decode

    def join(self, variant, texts):
        return ' '.join(text for text in texts if text)


class Fixture:
    def __init__(self, root, languages=('de', 'en')):
        self.root = root
        self.corpus = root / 'corpus'
        self.guard = root / 'guard'
        self.out = self.corpus / 'sweep'
        self.manifest = root / 'candidate_a.json'
        self.engine = None
        git(root, 'init', '--quiet').check_returncode()
        (root / '.gitignore').write_text('corpus/\n')
        (self.corpus / 'files/benchmark').mkdir(parents=True)
        (self.corpus / 'lab').mkdir()
        (self.corpus / 'references').mkdir()
        (self.corpus / 'scripts').mkdir()
        takes, references = {}, {}
        for name, (language, phrases) in TAKES.items():
            if language not in languages:
                continue
            script = language + '-' + name[:-4]
            takes[name] = script
            references[script] = [language, reference(phrases)]
            (self.corpus / 'files/benchmark' / name).write_text(json.dumps(phrases))
        (self.corpus / 'takes.json').write_text(json.dumps(takes))
        (self.corpus / 'references/baseline-v1.json').write_text(
            json.dumps({'schema_version': 1, 'references': references}))
        (self.corpus / 'lab/issue11-dictionary.txt').write_text('\n'.join(DICTIONARY))
        rows = ['id\tlang\tseconds\treference']
        for key, (language, phrases) in CLIPS.items():
            if language not in languages:
                continue
            (self.guard / language).mkdir(parents=True, exist_ok=True)
            (self.guard / language / (key + '.wav')).write_text(json.dumps(phrases))
            rows.append(f'{key}\t{language}\t{phrases[0][1]}\t{reference(phrases)}')
        (self.guard / 'refs.tsv').write_text('\n'.join(rows) + '\n')
        pinned = {name if name in ('silero_vad.onnx', 'issue11-dictionary.txt') else 'models/' + name: digest
                  for name, digest in artifacts('parakeet-v3-fp32').items()}
        golden = json.loads(GOLDEN.read_text())
        self.manifest.write_text(json.dumps({'variant': golden['variant'], 'artifacts': pinned}))
        self.phone(rates={'parakeet-v3-fp32': 0.5})

    def phone(self, rates, overhead=0.1, rows='takes', verified=None, name=None, fixed=0.0, takes=((10.0,),) * 10,
              measured_late=(), **changes):
        lab = self.corpus / 'lab/phone-results'
        lab.mkdir(parents=True, exist_ok=True)
        for model, rate in rates.items():
            variant = {'name': 'measured', 'model': model,
                       'decoding': {'method': 'modified_beam_search', 'max_active_paths': 8},
                       'hotwords': {'file': 'issue11-dictionary.txt', 'score': 1.5},
                       'post': {'skip_silent_chunks': True}}
            variant.update(changes)
            recorded, events = [], []
            for number, chunks in enumerate(takes):
                recorded.append(phone_take(number, chunks, fixed, rate, overhead,
                                           dict(enumerate(measured_late)).get(number, 0.0), events))
            files = {path.replace(model, 'model'): digest for path, digest in artifacts(model).items()}
            files.update(verified or {})
            report = {'variant': variant, 'runId': name or 'run-' + model, rows: recorded,
                      'timeline': {'events': events},
                      'verifiedArtifacts': dict(files, **{'variant.json': 'sha-variant'})}
            (lab / ((name or model) + '.json')).write_text(json.dumps(
                {'outcome': 'complete', 'provenance': {'mode': 'paced-only'}, 'report': report}))

    def arguments(self, *more):
        defaults = ['--corpus', str(self.corpus), '--guard', str(self.guard), '--out', str(self.out),
                    '--models', 'parakeet-v3-fp32', '--min-chunk', '20', '--beams', '8', '--threads', '4',
                    '--median-target', '3', '--p95-target', '7', '--max-take-seconds', '40', '--max-word-rise', '2']
        return defaults + list(more)

    def main(self, module, argv, **fake):
        self.engine = Fake(**fake)
        return module.main(argv, backend=lambda options: self.engine, manifest=self.manifest, repository=self.root)

    def run(self, module, *arguments, timed=False, **fake):
        if timed and self.main(module, self.arguments(*arguments, '--time'), **fake):
            raise AssertionError('the timing pass failed')
        code = self.main(module, self.arguments(*arguments), **fake)
        if code:
            raise AssertionError(f'exit {code}')
        return json.loads((self.out / 'results.json').read_text())
