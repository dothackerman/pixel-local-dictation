import argparse
import re
import sys
import wave
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import normalization, score
from owner_corpus import store
from reference_transcripts import batch, review, triggers, voters
from reference_transcripts.review import AgreedText, Alternative, DisputedSlot, Reason

EDGE_PUNCTUATION = '.,;:!?…"\'“”„‘’‚«»‹›()[]{}-–—'
DASHES = ('-', '–', '—')
NUMBER_PART = re.compile(r'\d+|[^\W\d_]+(-[^\W\d_]+)*')
DESCRIPTION = ('The vote aligns the stored Reference model outputs of every Collected take of corpus/owner/. A take '
               'on which three models agree everywhere gets its Reference transcript, unless it holds a number, date, '
               'unit, name or Listed term, or a model reports another language than its Take record, or its language '
               'was found by the reference run because its Take record names none. Every other '
               'transcribed take goes to the Review queue with its reasons. Settled takes are left alone. Counts only '
               'the Reference models it knows by name; other stored outputs are kept, ignored and named. Calls no '
               'model. Takes --dictionary FILE or --no-dictionary. '
               f'The three Voter slots are {voters.described()}. A Voter slot votes with its fallback on a take its '
               f'first model has no output for, and on every take if corpus/{voters.CONFIG} says so, for example '
               '{"mistral": "voxtral-mini"}. Two models of one lineage never vote together: such a config is refused, '
               'and a take that could only be voted that way is queued as missing output. A take without Cohere or '
               'Qwen output goes to the Review queue.')
EXIT_STATUS = ('Exit status: 0 no take failed; 1 a take failed, or the voters config is refused, or the Owner corpus '
               'or the Dictionary could not be read; 2 wrong usage.')


@dataclass(frozen=True)
class Summary:
    accepted: int
    queued: int
    settled: int
    unheard: int
    failed: tuple[tuple[str, str], ...]
    ignored: tuple[str, ...]


@dataclass(frozen=True)
class Token:
    key: str
    raw: range


@dataclass(frozen=True)
class Unit:
    base: range
    own: range
    equal: bool


@dataclass(frozen=True)
class Heard:
    raw: list
    tokens: list

    def position(self, token):
        return self.tokens[token].raw.start if token < len(self.tokens) else len(self.raw)

    def words(self, tokens):
        if not tokens:
            return range(self.position(tokens.start), self.position(tokens.start))
        return range(self.tokens[tokens.start].raw.start, self.tokens[tokens.stop - 1].raw.stop)

    def keys(self, tokens):
        return tuple(token.key for token in self.tokens[tokens.start:tokens.stop])

    def text(self, tokens):
        words = self.words(tokens)
        return _join(self.raw[words.start:words.stop])

    def span(self, tokens):
        words = self.words(tokens)
        if not words:
            return None
        start, end = self.raw[words.start]['start'], self.raw[words.stop - 1]['end']
        return None if start is None or end is None else (start, end)


def vote_corpus(corpus, dictionary=()):
    chosen = voters.configured(corpus.root.parent)
    ignored = set()

    def vote_slots(take):
        outputs = take.state.model_outputs
        ignored.update(outputs.keys() - voters.known())
        voted = voters.of_take(chosen, outputs)
        voting = {name: outputs[name] for name in voted if name}
        clocks = [name for slot, name in zip(voters.VOTER_SLOTS, voted) if slot.clock and name]
        return _vote_take(corpus, replace(take, state=replace(take.state, model_outputs=voting)), clocks, dictionary)

    _, counts, failed = batch.each_take(corpus, vote_slots)
    return Summary(counts['accepted'], counts['queued'], counts['settled'], counts['unheard'], failed,
                   tuple(sorted(ignored)))


def _vote_take(corpus, take, clocks, dictionary):
    if take.state.reference_transcript is not None:
        return 'settled'
    if not take.state.model_outputs:
        return 'unheard'
    parts = _vote(take, clocks)
    if reasons := _reasons(take, parts, dictionary):
        corpus.queue_for_review(take.id, review.stored(parts, reasons), list(take.state.model_outputs))
        return 'queued'
    corpus.accept_reference_transcript(take.id, ' '.join(part.text for part in parts), list(take.state.model_outputs))
    return 'accepted'


def _reasons(take, parts, dictionary):
    outputs = take.state.model_outputs.values()
    found = set()
    if len(outputs) < len(voters.VOTER_SLOTS):
        found.add(Reason.MISSING_OUTPUT)
    if not any(output['normalised'] for output in outputs):
        found.add(Reason.NO_SPEECH)
    elif slots := [part for part in parts if isinstance(part, DisputedSlot)]:
        found.add(Reason.DISPUTED)
        if any(slot.delete_preselected for slot in slots):
            found.add(Reason.TEXT_OVER_SILENCE)
    stated = take.required_language()
    if any(output.get('reported_language', stated).lower() != stated for output in outputs):
        found.add(Reason.LANGUAGE_MISMATCH)
    if take.language_found:
        found.add(Reason.LANGUAGE_FOUND)
    for output in outputs:
        text = ' '.join(word['text'] for word in output['raw'])
        found |= triggers.content_reasons(text, output['language'], dictionary)
    return [reason for reason in Reason if reason in found]


def _vote(take, clocks):
    outputs, segments = take.state.model_outputs, take.state.segments
    models = list(outputs)
    by_segment = [{model: _heard(outputs[model], number, segment) for model in models}
                  for number, segment in enumerate(segments)]
    if not any(heard.tokens for segment in by_segment for heard in segment.values()):
        return [_silence(take, models)]
    parts, agreed = [], []
    for segment, heard in zip(segments, by_segment):
        base, cursor = heard[models[0]], 0
        units = {model: _units(base, heard[model]) for model in models}
        for disputed in _merged([unit.base for model in models for unit in units[model] if not unit.equal]):
            alternatives = {model: _alternative(units[model], disputed) for model in models}
            words = base.words(disputed)
            agreed += base.raw[cursor:words.start]
            cursor = words.stop
            if agreed:
                parts.append(AgreedText(_join(agreed)))
                agreed = []
            parts.append(_slot(heard, alternatives, clocks, segment))
        agreed += base.raw[cursor:]
    if agreed:
        parts.append(AgreedText(_join(agreed)))
    return parts


def _silence(take, models):
    segments = take.state.segments
    if not segments:
        with wave.open(str(take.audio)) as audio:
            segments = [{'start': 0.0, 'end': audio.getnframes() / store.RATE}]
    return DisputedSlot(segments[0]['start'], segments[-1]['end'], [Alternative('', models)])


def _heard(output, number, segment):
    raw = [word for word in output['raw'] if word['segment'] == number]
    return Heard(_between_neighbours(raw, segment), _tokens([word['text'] for word in raw], output['language']))


def _between_neighbours(raw, segment):
    if all(word['start'] is None for word in raw):
        return raw
    following = [segment['end']]
    for word in reversed(raw[1:]):
        following.append(following[-1] if word['start'] is None else word['start'])
    previous, placed = segment['start'], []
    for word, until in zip(raw, reversed(following)):
        if word['start'] is None:
            word = {**word, 'start': previous, 'end': until}
        else:
            previous = word['end']
        placed.append(word)
    return placed


def _folded(text):
    return text.lower().replace('ß', 'ss')


def _core(text):
    core = _folded(text).rstrip(EDGE_PUNCTUATION)
    while core and core[0] in EDGE_PUNCTUATION:
        sign_or_separator = core[0] in '-–—.,' and core[1:] and not core[1].isalpha() \
            and core[1] not in EDGE_PUNCTUATION
        if sign_or_separator:
            break
        core = core[1:]
    return core


def _tokens(texts, language):
    words = [(index, _folded(text), core) for index, text in enumerate(texts)
             if not normalization.FILLERS[language].fullmatch(core := _core(text))]
    words = [(index, text, text if text in DASHES and following[2][:1].isdigit() else core)
             for (index, text, core), following in zip(words, words[1:] + [(0, '', '')])]
    tokens, first = [], 0
    while first < len(words):
        index, _, core = words[first]
        for stop in range(len(words), first, -1):
            if number := _number(words[first:stop], language):
                tokens.append(Token(number, range(index, words[stop - 1][0] + 1)))
                first = stop
                break
        else:
            if core:
                tokens.append(Token(core, range(index, index + 1)))
            first += 1
    return tokens


def _number(words, language):
    cores = [core for _, _, core in words]
    spelled = all(NUMBER_PART.fullmatch(core) for core in cores) and not all(core.isdigit() for core in cores)
    unbroken = all(text.endswith(core) for _, text, core in words[:-1]) \
        and all(text.startswith(core) for _, text, core in words[1:])
    if not spelled or not unbroken:
        return None
    value = score.transcript_words(' '.join(cores), language)
    return value[0] if len(value) == 1 and value[0].isdigit() else None


def _join(raw):
    return ' '.join(word['text'] for word in raw)


def _units(base, other):
    units, start, first = [], 0, 0
    for row in score.align(_unjoinable(base.tokens), _unjoinable(other.tokens)):
        stop, last = start + len(row['reference']), first + len(row['hypothesis'])
        units.append(Unit(range(start, stop), range(first, last), row['operation'] == 'equal'))
        start, first = stop, last
    return units


def _unjoinable(tokens):
    return [token.key + ' ' for token in tokens]


def _alternative(units, disputed):
    inside = [unit.own for unit in units if disputed.start <= unit.base.start and unit.base.stop <= disputed.stop]
    return range(min(own.start for own in inside), max(own.stop for own in inside)) if inside else range(0)


def _merged(spans):
    merged = []
    for span in sorted(spans, key=lambda span: (span.start, span.stop)):
        if merged and span.start <= merged[-1].stop:
            merged[-1] = range(merged[-1].start, max(span.stop, merged[-1].stop))
        else:
            merged.append(span)
    return merged


def _slot(heard, alternatives, clocks, segment):
    groups = {}
    for model, tokens in alternatives.items():
        groups.setdefault(heard[model].keys(tokens), []).append(model)
    ordered = sorted(groups.values(), key=len, reverse=True)
    start, end = next((span for clock in clocks
                       if clock in heard and (span := heard[clock].span(alternatives[clock]))),
                      (segment['start'], segment['end']))
    lone_text = len(heard) > 1 and sum(map(bool, alternatives.values())) == 1
    return DisputedSlot(start, end, [Alternative(heard[models[0]].text(alternatives[models[0]]), models)
                                     for models in ordered], lone_text)


def main(argv=None, corpus=store.CORPUS):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    told = parser.add_mutually_exclusive_group()
    told.add_argument('--dictionary', type=Path, metavar='FILE',
                      help='the Dictionary, one entry per line; takes with a Listed term go to the Review queue')
    told.add_argument('--no-dictionary', action='store_true', help='there is no Dictionary')
    args = parser.parse_args(argv)
    if not args.dictionary and not args.no_dictionary:
        parser.error('say --dictionary FILE, or --no-dictionary if there is none: without the Dictionary a take that '
                     'matches it would be accepted unseen')
    try:
        dictionary = args.dictionary.read_text(encoding='utf-8').splitlines() if args.dictionary else ()
    except (OSError, ValueError):
        print('The vote failed: unreadable Dictionary file.', file=sys.stderr)
        return 1
    try:
        summary = vote_corpus(store.OwnerCorpus(corpus), dictionary=dictionary)
    except voters.Refused as error:
        print(f'The vote failed: {error}.', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('The vote failed: unreadable Owner corpus.', file=sys.stderr)
        return 1
    print(f'The vote: {summary.accepted} accepted, {summary.queued} queued for review, {summary.settled} already '
          f'settled, {summary.unheard} not transcribed, {len(summary.failed)} failed.')
    if summary.ignored:
        print('Ignored, stored under no known Reference model: ' + ', '.join(summary.ignored))
    return batch.report_failures(summary.failed)


if __name__ == '__main__':
    raise SystemExit(main())
