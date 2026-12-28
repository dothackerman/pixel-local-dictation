import json
import os
import statistics

REPEATS = 3
SPREAD_LIMIT = 0.1


def chosen(pool, count):
    ordered = sorted(pool.items(), key=lambda item: (item[1][1], item[0]))
    if count >= len(ordered):
        return ordered
    step = (len(ordered) - 1) / max(1, count - 1)
    return [ordered[round(index * step)] for index in range(count)]


def measure(engine, settings, chunks, report=lambda done: None):
    record = {'chunks': [[key, seconds] for key, (_, seconds) in chunks],
              'settings': {recognizer: {'name': variant['name'], 'seconds': [], 'first_to_second': [], 'load': []}
                           for recognizer, variant in settings.items()}}
    for repeat in range(REPEATS):
        order = list(settings) if repeat % 2 == 0 else list(reversed(settings))
        for number, recognizer in enumerate(order, 1):
            decode = engine.decoder(settings[recognizer])
            found = record['settings'][recognizer]
            before = os.getloadavg()[0]
            twice = [(decode(audio)[1], decode(audio)[1]) for _, (audio, _) in chunks]
            found['seconds'].append([min(pair) for pair in twice])
            found['first_to_second'].append([first / second for first, second in twice if second])
            del decode
            found['load'].append(max(before, os.getloadavg()[0]))
            report(f'timing repeat {repeat + 1}/{REPEATS}, setting {number}/{len(order)}')
    return record


class Timing:
    def __init__(self, record):
        self.chunks = [seconds for _, seconds in record.get('chunks', [])]
        self.settings = record.get('settings', {})

    @classmethod
    def read(cls, path):
        return cls(json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {})

    def __contains__(self, recognizer):
        return recognizer in self.settings

    def pairs(self, recognizer):
        smallest = [min(repeats) for repeats in zip(*self.settings[recognizer]['seconds'])]
        return list(zip(smallest, self.chunks))

    def total(self, recognizer):
        return sum(seconds for seconds, _ in self.pairs(recognizer))

    def unsteady(self, recognizer):
        totals = [sum(repeat) for repeat in self.settings[recognizer]['seconds']]
        return max(totals) > min(totals) * (1 + SPREAD_LIMIT)

    def loads(self):
        return [load for found in self.settings.values() for load in found['load']]

    def first_to_second(self):
        ratios = [ratio for found in self.settings.values() for repeat in found.get('first_to_second', [])
                  for ratio in repeat]
        return statistics.median(ratios) if ratios else None
