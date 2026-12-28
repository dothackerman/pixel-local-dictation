import json
import math
import statistics
from collections import namedtuple
from pathlib import Path

Chunk = namedtuple('Chunk', 'closed start end speech audio')
Cuts = namedtuple('Cuts', 'chunks speech_ends length')
WaitModel = namedtuple('WaitModel', 'cost overhead skip_silent')
MODEL_SUFFIXES = ('.onnx', '.weights', 'tokens.txt')


def phrase_stops(cuts, pad, longest):
    return sorted({stop for stop in (min(end + pad, cuts.length) for end in cuts.speech_ends) if stop <= longest})


def whole_stops(cuts, longest):
    return [cuts.length] if cuts.length <= longest else []


def wait(cuts, stop, model):
    finish, decoded_to, rest = 0.0, 0.0, None
    for chunk in cuts.chunks:
        if chunk.closed is None:
            rest = chunk.speech
        elif chunk.closed <= stop:
            decoded_to = chunk.end
            if chunk.speech or not model.skip_silent:
                finish = max(finish, chunk.closed) + model.cost * (chunk.end - chunk.start)
    if stop < cuts.length or rest is None:
        rest = any(decoded_to < end <= stop for end in cuts.speech_ends)
    if stop > decoded_to and (rest or not model.skip_silent):
        finish = max(finish, stop) + model.cost * (stop - decoded_to)
    return model.overhead + max(0.0, finish - stop)


def summary(waits):
    ordered = sorted(waits)
    return {'stops': len(ordered), 'median_s': statistics.median(ordered) if ordered else None,
            'p95_s': ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None}


def estimate(takes, pad, longest, model):
    return {'phrase': summary(wait(cuts, stop, model) for cuts in takes for stop in phrase_stops(cuts, pad, longest)),
            'whole': summary(wait(cuts, stop, model) for cuts in takes for stop in whole_stops(cuts, longest))}


def identity(variant, artifacts):
    settings = {key: value for key, value in variant.items() if key not in ('name', 'description', 'model')}
    hotwords = variant['hotwords']
    settings['hotwords'] = hotwords['score'] if hotwords['file'] else None
    if variant['decoding']['method'] == 'greedy_search':
        settings['decoding'] = dict(variant['decoding'], max_active_paths=0)
    used = MODEL_SUFFIXES + (('.vocab',) if hotwords['file'] else ())
    files = frozenset(digest for name, digest in artifacts.items() if name.endswith(used))
    return json.dumps(settings, sort_keys=True), files, artifacts.get(hotwords['file'])


def measurements(folder, validate):
    seen = set()
    for path in sorted(Path(folder).rglob('*.json')):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            report = data['report']
            found = identity(validate(report['variant']), report['verifiedArtifacts'])
            takes = [*report.get('takes', []), *report.get('endpoints', [])]
            if data['outcome'] != 'complete' or report.get('execution', {}).get('encoder', 'onnx-cpu') != 'onnx-cpu':
                continue
            run = report.get('runId') or json.dumps(takes, sort_keys=True)
            chunks = [(c['decodeMs'] / 1000, c['audioSeconds']) for take in takes for c in take['chunks']]
            overheads = []
            if data['provenance']['mode'] == 'paced-only':
                overheads = [overhead for overhead in map(overhead_of, takes) if overhead is not None]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if run not in seen and chunks:
            seen.add(run)
            yield found, chunks, overheads


def overhead_of(take):
    idle = not take.get('stopState', {}).get('active') and not take.get('stopState', {}).get('queued')
    if not idle or not take.get('residualSamples') or not take['chunks']:
        return None
    last = take['chunks'][-1]
    if abs(last['audioSeconds'] * 16000 - take['residualSamples']) > 1:
        return None
    seconds = (take['stopToFinalMs'] - last['decodeMs']) / 1000
    return seconds if seconds >= 0 else None
