import argparse
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from owner_corpus import store
from reference_transcripts import run, sherpa
from reference_transcripts.segment import Word

CLOCKS = (sherpa.Cohere.name,)
VOTERS = 3
DESCRIPTION = ('The vote aligns the stored Reference model outputs of every Collected take of corpus/owner/. A take '
               'on which three models agree everywhere gets its Reference transcript; every other transcribed take '
               'goes to the Review queue. Settled takes are left alone. Calls no model.')
EXIT_STATUS = ('Exit status: 0 no take failed; 1 a take failed or the Owner corpus could not be read; '
               '2 wrong usage.')


@dataclass(frozen=True)
class Summary:
    accepted: int
    queued: int
    settled: int
    unheard: int
    failed: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Unit:
    start: int
    end: int
    first: int
    last: int
    equal: bool


@dataclass(frozen=True)
class Heard:
    raw: list
    words: list

    def raw_range(self, first, last):
        if first == last:
            start = int(self.words[first].start) if first < len(self.words) else len(self.raw)
            return start, start
        return int(self.words[first].start), int(self.words[last - 1].end)

    def inside_raw_word(self, position):
        return 0 < position < len(self.words) and self.words[position - 1].start == self.words[position].start

    def text(self, first, last):
        return _join(self.raw[slice(*self.raw_range(first, last))])

    def span(self, first, last):
        before, after = self.raw_range(first, last)
        if before == after:
            return None
        start, end = self.raw[before]['start'], self.raw[after - 1]['end']
        return None if start is None or end is None else (start, end)


def vote_corpus(corpus):
    counts, failed = dict.fromkeys(('accepted', 'queued', 'settled', 'unheard'), 0), []
    for take_id in corpus.take_ids():
        try:
            counts[_vote_take(corpus, corpus.take(take_id))] += 1
        except Exception as error:
            failed.append((take_id, type(error).__name__))
    return Summary(**counts, failed=tuple(failed))


def _vote_take(corpus, take):
    if take.state.reference_transcript is not None:
        return 'settled'
    if not take.state.model_outputs:
        return 'unheard'
    parts = _vote(take)
    if len(take.state.model_outputs) < VOTERS or any('alternatives' in part for part in parts):
        corpus.save_vote(take.id, review=parts)
        return 'queued'
    corpus.save_vote(take.id, reference_transcript=' '.join(part['text'] for part in parts))
    return 'accepted'


def _vote(take):
    outputs, segments = take.state.model_outputs, take.state.segments
    models = sorted(outputs, key=lambda name: CLOCKS.index(name) if name in CLOCKS else len(CLOCKS))
    by_segment = [{model: _heard(outputs[model], number) for model in models} for number in range(len(segments))]
    if not any(heard.words for segment in by_segment for heard in segment.values()):
        return [_silence(take, models)]
    parts, agreed = [], []
    for segment, heard in zip(segments, by_segment):
        base, cursor = heard[models[0]], 0
        units = {model: _units(base, heard[model]) for model in models}
        for start, end in _disputes([unit for model in models for unit in units[model]]):
            alternatives = {model: _alternative(units[model], start, end) for model in models}
            before, after = base.raw_range(start, end)
            agreed += base.raw[cursor:before]
            cursor = after
            if agreed:
                parts.append({'text': _join(agreed)})
                agreed = []
            parts.append(_slot(heard, alternatives, segment))
        agreed += base.raw[cursor:]
    if agreed:
        parts.append({'text': _join(agreed)})
    return parts


def _silence(take, models):
    segments = take.state.segments
    if not segments:
        with wave.open(str(take.audio)) as audio:
            segments = [{'start': 0.0, 'end': audio.getnframes() / store.RATE}]
    return {'start': segments[0]['start'], 'end': segments[-1]['end'],
            'alternatives': [{'text': '', 'models': models}]}


def _heard(output, number):
    raw = [word for word in output['raw'] if word['segment'] == number]
    words = run._normalised([Word(word['text'], index, index + 1) for index, word in enumerate(raw)],
                            output['language'])
    return Heard(raw, words)


def _join(raw):
    return ' '.join(word['text'] for word in raw)


def _texts(words):
    return [word.text for word in words]


def _units(base, other):
    units, start, first = [], 0, 0
    for row in score.align(_texts(base.words), _texts(other.words)):
        end, last = start + len(row['reference']), first + len(row['hypothesis'])
        equal = row['operation'] == 'equal'
        if units and (base.inside_raw_word(start) or other.inside_raw_word(first)):
            before = units.pop()
            units.append(Unit(before.start, end, before.first, last, before.equal and equal))
        else:
            units.append(Unit(start, end, first, last, equal))
        start, first = end, last
    return units


def _alternative(units, start, end):
    inside = [unit for unit in units if start <= unit.start and unit.end <= end]
    return (min(unit.first for unit in inside), max(unit.last for unit in inside)) if inside else (0, 0)


def _disputes(units):
    spans = _merged([(unit.start, unit.end) for unit in units if not unit.equal])
    while True:
        wider = _merged(spans + [(unit.start, unit.end) for unit in units
                                 if any(unit.start < end and start < unit.end for start, end in spans)])
        if wider == spans:
            return spans
        spans = wider


def _merged(spans):
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(end, merged[-1][1])
        else:
            merged.append((start, end))
    return merged


def _same(words, others):
    return all(row['operation'] == 'equal' for row in score.align(words, others))


def _slot(heard, alternatives, segment):
    groups = []
    for model, (first, last) in alternatives.items():
        words = _texts(heard[model].words[first:last])
        for spoken, models in groups:
            if _same(spoken, words):
                models.append(model)
                break
        else:
            groups.append((words, [model]))
    ordered = sorted((models for _, models in groups), key=len, reverse=True)
    start, end = next((span for model, (first, last) in alternatives.items()
                       if (span := heard[model].span(first, last))), (segment['start'], segment['end']))
    return {'start': start, 'end': end,
            'alternatives': [{'text': heard[models[0]].text(*alternatives[models[0]]), 'models': models}
                             for models in ordered]}


def main(argv=None, corpus=store.CORPUS):
    argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS).parse_args(argv)
    try:
        summary = vote_corpus(store.OwnerCorpus(corpus))
    except (OSError, ValueError, KeyError, TypeError):
        print('The vote failed: unreadable Owner corpus.', file=sys.stderr)
        return 1
    print(f'The vote: {summary.accepted} accepted, {summary.queued} queued for review, {summary.settled} already '
          f'settled, {summary.unheard} not transcribed, {len(summary.failed)} failed.')
    if summary.failed:
        print('Failed, rerun to retry: ' + ', '.join(f'{name} ({kind})' for name, kind in summary.failed))
    return 1 if summary.failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
