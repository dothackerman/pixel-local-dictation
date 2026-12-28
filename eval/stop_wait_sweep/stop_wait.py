import math
import statistics
from collections import namedtuple

Chunk = namedtuple('Chunk', 'closed start end speech audio')
Cuts = namedtuple('Cuts', 'chunks speech_ends length')
WaitModel = namedtuple('WaitModel', 'decode overhead skip_silent')
Take = namedtuple('Take', 'cuts measured_s')


class DecodeTime(namedtuple('DecodeTime', 'fixed rate')):
    def of(self, audio):
        return max(0.0, self.fixed + self.rate * audio)

    def scaled(self, ratio):
        return DecodeTime(self.fixed * ratio, self.rate * ratio)


def fit(pairs):
    seconds, audio = zip(*pairs)
    if len(set(audio)) < 2:
        return DecodeTime(0.0, sum(seconds) / sum(audio))
    mean_seconds, mean_audio = statistics.fmean(seconds), statistics.fmean(audio)
    rate = (sum((a - mean_audio) * (s - mean_seconds) for s, a in pairs)
            / sum((a - mean_audio) ** 2 for a in audio))
    return DecodeTime(mean_seconds - rate * mean_audio, rate)


def inside_stops(cuts, pad, longest):
    stops = (end + pad for end in cuts.speech_ends)
    return sorted({stop for stop in stops if stop < cuts.length and stop <= longest})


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
                finish = max(finish, chunk.closed) + model.decode.of(chunk.end - chunk.start)
    if stop < cuts.length or rest is None:
        rest = any(decoded_to < end <= stop for end in cuts.speech_ends)
    if stop > decoded_to and (rest or not model.skip_silent):
        finish = max(finish, stop) + model.decode.of(stop - decoded_to)
    return model.overhead + max(0.0, finish - stop)


def summary(waits, stops):
    ordered = sorted(waits)
    return {'stops': stops, 'median_s': statistics.median(ordered) if ordered else None,
            'p95_s': ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None}


def estimate(takes, pad, longest, model):
    result = {}
    for name, stops in (('whole', lambda cuts: whole_stops(cuts, longest)),
                        ('inside', lambda cuts: inside_stops(cuts, pad, longest))):
        found = [(cuts, stop) for cuts in takes for stop in stops(cuts)]
        waits = [wait(cuts, stop, model) for cuts, stop in found] if model else []
        result[name] = summary(waits, len(found))
    return result


def differences(values):
    return {'count': len(values), 'median_s': statistics.median(values) if values else None,
            'smallest_s': min(values, default=None), 'largest_s': max(values, default=None)}


def back_test(takes, model, longest):
    found = [(take.cuts.length, wait(take.cuts, take.cuts.length, model) - take.measured_s) for take in takes]
    return {'all': differences([difference for _, difference in found]),
            'within_limit': differences([difference for length, difference in found if length <= longest])}
