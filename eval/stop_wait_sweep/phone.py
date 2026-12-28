import json
import statistics
from collections import namedtuple
from pathlib import Path

from stop_wait_sweep.stop_wait import Chunk, Cuts, Take

RATE = 16000
MODEL_SUFFIXES = ('.onnx', '.weights', 'tokens.txt')
FEWEST_CHUNKS = 10
Run = namedtuple('Run', 'key variant chunks overheads takes unreplayable')


def beam_paths(decoding):
    return decoding['max_active_paths'] if decoding['method'] == 'modified_beam_search' else 0


def key(variant, artifacts):
    decoding, hotwords = variant['decoding'], variant['hotwords']
    used = MODEL_SUFFIXES + (('.vocab',) if hotwords['file'] else ())
    files = frozenset(digest for name, digest in artifacts.items() if name.endswith(used))
    dictionary = (artifacts.get(hotwords['file']), hotwords['score']) if hotwords['file'] else None
    return files, decoding['method'], beam_paths(decoding), dictionary, variant['threads']


def median_overhead(runs):
    overheads = [overhead for run in runs for overhead in run.overheads]
    return statistics.median(overheads) if overheads else None


def pooled(runs):
    return [chunk for run in runs for chunk in run.chunks]


class PhoneResults:
    def __init__(self, folder, validate):
        self.configurations = {}
        found = list(runs(folder, validate))
        for run in found:
            self.configurations.setdefault(run.key, []).append(run)
        self.overhead = median_overhead(found)

    def chunks(self, wanted):
        found = pooled(self.configurations.get(wanted, []))
        return found if len(found) >= FEWEST_CHUNKS else []


def runs(folder, validate):
    seen = set()
    for path in sorted(Path(folder).rglob('*.json')):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            report = data['report']
            variant = validate(report['variant'])
            on_cpu = report.get('execution', {}).get('encoder', 'onnx-cpu') == 'onnx-cpu'
            if data['outcome'] != 'complete' or not on_cpu or (variant.get('runtime') or {}).get('profile'):
                continue
            takes = [*report.get('takes', []), *report.get('endpoints', [])]
            run = report.get('runId') or json.dumps(takes, sort_keys=True)
            chunks = [(c['decodeMs'] / 1000, c['audioSeconds']) for take in takes for c in take['chunks']]
            overheads, replayed = [], []
            if data['provenance']['mode'] == 'paced-only':
                overheads = [overhead for overhead in map(overhead_of, takes) if overhead is not None]
                events = report.get('timeline', {}).get('events', [])
                closed = sorted(event['ns'] for event in events if event['phase'] == 'chunkReady')
                replayed = [replayable(take, closed) for take in takes]
            found = Run(key(variant, report['verifiedArtifacts']), variant, chunks, overheads,
                        [take for take in replayed if take], len(takes) - sum(map(bool, replayed)))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if run not in seen and chunks:
            seen.add(run)
            yield found


def ends_with_residual(take):
    residual, chunks = take.get('residualSamples'), take['chunks']
    return bool(residual and chunks) and abs(chunks[-1]['audioSeconds'] * RATE - residual) <= 1


def overhead_of(take):
    idle = not take.get('stopState', {}).get('active') and not take.get('stopState', {}).get('queued')
    if not idle or not ends_with_residual(take):
        return None
    seconds = (take['stopToFinalMs'] - take['chunks'][-1]['decodeMs']) / 1000
    return seconds if seconds >= 0 else None


def replayable(take, ready_ns):
    try:
        session = take['session']['eventsNs']
        first, stop = session['firstAudio'], session['stopRequested']
        length, measured = take['audioSeconds'], take['stopToFinalMs'] / 1000
        closed = [(ns - first) / 1e9 for ns in ready_ns if first <= ns < stop]
        chunks, rest = take['chunks'], ends_with_residual(take)
        if len(closed) != len(chunks) - rest:
            return None
        found, start = [], 0.0
        for index, chunk in enumerate(chunks):
            end = start + chunk['audioSeconds']
            moment = min(closed[index], length) if index < len(closed) else None
            found.append(Chunk(moment, start, length if moment is None else end, True, None))
            start = end
        return Take(Cuts(found, [], length), measured)
    except (KeyError, TypeError):
        return None
