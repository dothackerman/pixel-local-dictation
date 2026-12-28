import json
import random

DICTIONARY = ['Saxby']
TAKES = {
    'one.wav': ('en', [['we did not meet Saxby', 4.0], ['the train leaves at nine', 5.0], ['see you there', 3.0]]),
    'two.wav': ('de', [['wir gehen heute nicht', 6.0], ['der Zug kommt bald', 18.0]]),
}
CLIPS = {'en-1': ('en', [['open the door', 3.0]]), 'de-1': ('de', [['mach das Fenster zu', 2.0]])}
PAUSE = 1.0
MODEL_FILES = ('encoder.onnx', 'decoder.onnx', 'joiner.onnx', 'tokens.txt', 'bpe.vocab')
RATES = {'parakeet-v3-fp32': 0.2, 'parakeet-v3-matmul8': 0.1, 'var-A-enc8': 0.08}


def reference(phrases):
    return ' '.join(text for text, _ in phrases)


class Fake:
    def __init__(self, absent=(), jitter=False, held=('sha-encoder-parakeet-v3-fp32', 'sha-decoder')):
        self.absent, self.jitter, self.held = set(absent), jitter, set(held)
        self.random = random.Random()

    def read(self, path):
        return json.loads(path.read_text())

    def missing(self, variant):
        names = [variant['model'] + '/' + name for name in MODEL_FILES
                 if name != 'bpe.vocab' or variant['hotwords']['file']]
        return [name for name in names if name in self.absent]

    def files(self, variant):
        model = variant['model']
        return {model + '/encoder.onnx': 'sha-encoder-' + model, model + '/decoder.onnx': 'sha-decoder'}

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
                chunks.append((end + variant['cutting']['min_silence_s'], start, end + pad, True, held))
                start, held = end + pad, []
        if at > start:
            chunks.append((None, start, at, bool(held), held))
        return chunks, speech_ends, at

    def key(self, audio):
        return json.dumps(audio).encode()

    def decoder(self, variant):
        model, beam = variant['model'], variant['decoding']['method'] == 'modified_beam_search'
        rate = RATES[model] * (1 + variant['decoding']['max_active_paths'] / 16 * beam) * 4 / variant['threads']

        def decode(audio):
            text = ' '.join(audio)
            if model == 'parakeet-v3-matmul8':
                text = text.replace('did not', 'did')
            if not variant['hotwords']['file']:
                text = text.replace('Saxby', 'Sax bee')
            seconds = sum(len(part.split()) for part in audio) * rate
            return text, seconds * (self.random.uniform(0.5, 1.5) if self.jitter else 1)

        return decode

    def join(self, variant, texts):
        return ' '.join(text for text in texts if text)


class Fixture:
    def __init__(self, root):
        self.root = root
        self.corpus = root / 'corpus'
        self.guard = root / 'guard'
        self.out = self.corpus / 'sweep'
        (self.corpus / 'files/benchmark').mkdir(parents=True)
        (self.corpus / 'lab').mkdir()
        (self.corpus / 'references').mkdir()
        (self.corpus / 'scripts').mkdir()
        takes, references = {}, {}
        for name, (language, phrases) in TAKES.items():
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
            (self.guard / language).mkdir(parents=True, exist_ok=True)
            (self.guard / language / (key + '.wav')).write_text(json.dumps(phrases))
            rows.append(f'{key}\t{language}\t{phrases[0][1]}\t{reference(phrases)}')
        (self.guard / 'refs.tsv').write_text('\n'.join(rows) + '\n')
        self.phone(rates={'parakeet-v3-fp32': 0.5})

    def phone(self, rates, overhead=0.1, rows='takes', **changes):
        lab = self.corpus / 'lab/phone-results'
        lab.mkdir(parents=True, exist_ok=True)
        for model, rate in rates.items():
            variant = {'name': 'measured', 'model': model,
                       'decoding': {'method': 'modified_beam_search', 'max_active_paths': 8},
                       'hotwords': {'file': 'issue11-dictionary.txt', 'score': 1.5}}
            variant.update(changes)
            take = {'chunks': [{'audioSeconds': 10.0, 'decodeMs': rate * 10000}], 'residualSamples': 160000,
                    'stopState': {'active': False, 'queued': 0}, 'stopToFinalMs': (rate * 10 + overhead) * 1000}
            report = {'variant': variant, 'runId': 'run-' + model, rows: [take],
                      'verifiedArtifacts': {'model/encoder.onnx': 'sha-encoder-' + model}}
            (lab / (model + '.json')).write_text(json.dumps(
                {'outcome': 'complete', 'provenance': {'mode': 'paced-only'}, 'report': report}))

    def arguments(self, *more):
        defaults = ['--corpus', str(self.corpus), '--guard', str(self.guard), '--out', str(self.out),
                    '--models', 'parakeet-v3-fp32', '--min-chunk', '20', '--beams', '8', '--threads', '4',
                    '--median-target', '3', '--p95-target', '7', '--max-take-seconds', '40', '--max-word-rise', '2']
        return defaults + list(more)

    def run(self, module, *arguments, **fake):
        code = module.main(self.arguments(*arguments), backend=lambda options: Fake(**fake))
        if code:
            raise AssertionError(f'exit {code}')
        return json.loads((self.out / 'results.json').read_text())
