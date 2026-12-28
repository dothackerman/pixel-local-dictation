import math
import statistics
from collections import namedtuple

Chunk = namedtuple('Chunk', 'closed start end speech audio')
Cuts = namedtuple('Cuts', 'chunks speech_ends length')
WaitModel = namedtuple('WaitModel', 'decode overhead skip_silent')
Take = namedtuple('Take', 'cuts measured_s')
SPREAD = 1.5


class DecodeTime(namedtuple('DecodeTime', 'fixed rate form chunks shortest longest')):
    def of(self, audio):
        return self.fixed + self.rate * audio

    def scaled(self, ratio):
        return self._replace(fixed=self.fixed * ratio, rate=self.rate * ratio)


def fit(pairs):
    seconds, audio = zip(*pairs)
    fitted = len(audio), min(audio), max(audio)
    pooled = DecodeTime(0.0, sum(seconds) / sum(audio), 'pooled rate', *fitted)
    if max(audio) < SPREAD * min(audio):
        return pooled
    mean_seconds, mean_audio = statistics.fmean(seconds), statistics.fmean(audio)
    rate = (sum((a - mean_audio) * (s - mean_seconds) for s, a in pairs)
            / sum((a - mean_audio) ** 2 for a in audio))
    fixed = mean_seconds - rate * mean_audio
    if rate < 0:
        return pooled
    if fixed < 0:
        through = sum(s * a for s, a in pairs) / sum(a * a for a in audio)
        return DecodeTime(0.0, through, 'through the origin', *fitted)
    return DecodeTime(fixed, rate, 'two parts', *fitted)


def inside_stops(cuts, pad, longest):
    stops = (end + pad for end in cuts.speech_ends)
    return sorted({stop for stop in stops if stop < cuts.length and stop <= longest})


def whole_stops(cuts, longest):
    return [cuts.length] if cuts.length <= longest else []


def decodes(cuts, stop, skip_silent):
    decoded_to, rest = 0.0, None
    for chunk in cuts.chunks:
        if chunk.closed is None:
            rest = chunk.speech
        elif chunk.closed <= stop:
            decoded_to = chunk.end
            if chunk.speech or not skip_silent:
                yield chunk.closed, chunk.end - chunk.start
    if stop < cuts.length or rest is None:
        rest = any(decoded_to < end <= stop for end in cuts.speech_ends)
    if stop > decoded_to and (rest or not skip_silent):
        yield stop, stop - decoded_to


def wait(cuts, stop, model):
    finish = 0.0
    for moment, audio in decodes(cuts, stop, model.skip_silent):
        finish = max(finish, moment) + model.decode.of(audio)
    return model.overhead + max(0.0, finish - stop)


def summary(waits, stops):
    ordered = sorted(waits)
    return {'stops': stops, 'median_s': statistics.median(ordered) if ordered else None,
            'p95_s': ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None}


def estimate(takes, pad, longest, model):
    result, lengths = {}, []
    for name, stops in (('whole', lambda cuts: whole_stops(cuts, longest)),
                        ('inside', lambda cuts: inside_stops(cuts, pad, longest))):
        found = [(cuts, stop) for cuts in takes for stop in stops(cuts)]
        waits = [wait(cuts, stop, model) for cuts, stop in found] if model else []
        result[name] = summary(waits, len(found))
        if model:
            lengths += [audio for cuts, stop in found for _, audio in decodes(cuts, stop, model.skip_silent)]
    return result, (min(lengths), max(lengths)) if lengths else None


def differences(values):
    return {'count': len(values), 'median_s': statistics.median(values) if values else None,
            'smallest_s': min(values, default=None), 'largest_s': max(values, default=None)}


def errors(takes, model):
    return [(take.cuts.length, wait(take.cuts, take.cuts.length, model) - take.measured_s) for take in takes]


def compared(found, longest):
    return {'all': differences([difference for _, difference in found]),
            'within_limit': differences([difference for length, difference in found if length <= longest])}
