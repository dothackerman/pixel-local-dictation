import json
import math
import statistics
from pathlib import Path


def stops(cuts, pad, longest):
    _, speech_ends, length = cuts
    return sorted({stop for stop in [min(end + pad, length) for end in speech_ends] + [length] if stop <= longest})


def wait(cuts, stop, cost, overhead, gate):
    chunks, speech_ends, length = cuts
    finish, decoded_to, rest = 0.0, 0.0, None
    for closed, start, end, speech, _ in chunks:
        if closed is None:
            rest = speech
        elif closed <= stop:
            decoded_to = end
            if speech or not gate:
                finish = max(finish, closed) + cost * (end - start)
    if stop < length or rest is None:
        rest = any(decoded_to < end <= stop for end in speech_ends)
    if stop > decoded_to and (rest or not gate):
        finish = max(finish, stop) + cost * (stop - decoded_to)
    return overhead + max(0.0, finish - stop)


def percentile(values, share):
    ordered = sorted(values)
    return ordered[math.ceil(share * len(ordered)) - 1]


def estimate(takes, pad, longest, cost, overhead, gate):
    waits = [wait(cuts, stop, cost, overhead, gate) for cuts in takes for stop in stops(cuts, pad, longest)]
    whole = [wait(cuts, cuts[2], cost, overhead, gate) for cuts in takes if cuts[2] <= longest]
    return {'median_s': statistics.median(waits), 'p95_s': percentile(waits, 0.95), 'stops': len(waits),
            'whole_takes': len(whole),
            'whole_takes_median_s': statistics.median(whole) if whole else None,
            'whole_takes_p95_s': percentile(whole, 0.95) if whole else None}


def measurements(folder, validate):
    seen = set()
    for path in sorted(Path(folder).rglob('*.json')):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            report = data['report']
            variant = validate(report['variant'])
            shas = frozenset(report['verifiedArtifacts'].values())
            takes = [*report.get('takes', []), *report.get('endpoints', [])]
            if data['outcome'] != 'complete' or variant['runtime'] != validate({})['runtime']:
                continue
            if report.get('execution', {}).get('encoder', 'onnx-cpu') != 'onnx-cpu':
                continue
            identity = report.get('runId') or json.dumps(takes, sort_keys=True)
            chunks = [(c['decodeMs'] / 1000, c['audioSeconds']) for take in takes for c in take['chunks']]
            overheads = []
            if data['provenance']['mode'] == 'paced-only':
                overheads = [overhead for overhead in map(overhead_of, takes) if overhead is not None]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if identity not in seen and chunks:
            seen.add(identity)
            yield variant, shas, chunks, overheads


def overhead_of(take):
    idle = not take.get('stopState', {}).get('active') and not take.get('stopState', {}).get('queued')
    if not idle or not take.get('residualSamples') or not take['chunks']:
        return None
    last = take['chunks'][-1]
    if abs(last['audioSeconds'] * 16000 - take['residualSamples']) > 1:
        return None
    seconds = (take['stopToFinalMs'] - last['decodeMs']) / 1000
    return seconds if seconds >= 0 else None
