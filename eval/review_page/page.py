import hashlib
import io
import math
import wave
from dataclasses import dataclass, replace
from enum import StrEnum

from accuracy_score import score
from owner_corpus import store
from owner_corpus.store import DecisionKind, OwnerDecision
from reference_transcripts import review
from reference_transcripts.review import AgreedText, DisputedSlot

SPOT_CHECK_EVERY = 10
MOST_SECONDS_PER_DECISION = 3600
AROUND_A_SPAN = 0.2
IDLE_AFTER_SECONDS = 60


class Outcome(StrEnum):
    STORED = 'stored'
    STALE = 'stale'
    GONE = 'gone'
    TYPED = 'typed'


class Action(StrEnum):
    ACCEPT = 'accept'
    EMPTY = 'empty'
    NEXT = 'next'


@dataclass(frozen=True)
class PendingTake:
    take_id: str
    kind: DecisionKind


@dataclass(frozen=True)
class ShownTake:
    kind: DecisionKind
    parts: list
    reasons: list

    @property
    def version(self):
        return hashlib.sha256(repr((self.kind, self.parts)).encode()).hexdigest()[:16]


def pending(corpus):
    takes = {take.id: take for take in corpus.takes()}
    items = []
    for batch in corpus.batches():
        members = [takes[take_id] for take_id in batch.take_ids]
        items += [PendingTake(take.id, DecisionKind.REVIEW) for take in members if take.in_review_queue]
        items += [PendingTake(take_id, DecisionKind.SPOT_CHECK) for take_id in _spot_checks(members)]
    return items


def auto_accepted(take):
    return take.state.reference_transcript is not None and not decisions(take, DecisionKind.REVIEW)


def decisions(take, kind):
    return [decision for decision in take.state.owner_reviews if decision.kind == kind]


def spot_check_size(accepted):
    return math.ceil(accepted / SPOT_CHECK_EVERY)


def _spot_checks(takes):
    accepted = [take for take in takes if auto_accepted(take)]
    unchecked = [take.id for take in accepted if not decisions(take, DecisionKind.SPOT_CHECK)]
    wanted = spot_check_size(len(accepted)) - (len(accepted) - len(unchecked))
    by_chance = sorted(unchecked, key=lambda take_id: hashlib.sha256(take_id.encode()).digest())
    return sorted(by_chance[:max(wanted, 0)])


def shown_take(corpus, take_id):
    state = corpus.take(take_id).state
    if state.reference_transcript is not None:
        return ShownTake(DecisionKind.SPOT_CHECK, [AgreedText(state.reference_transcript)], [])
    queued = review.restore(state.review)
    parts = [_preselected_first(part) if isinstance(part, DisputedSlot) else part for part in queued.parts]
    return ShownTake(DecisionKind.REVIEW, parts, queued.reasons)


def _preselected_first(slot):
    if not slot.delete_preselected:
        return slot
    return replace(slot, alternatives=sorted(slot.alternatives, key=lambda choice: bool(choice.text)))


def clip(audio, start, end):
    with wave.open(str(audio)) as source:
        first = min(max(round((start - AROUND_A_SPAN) * store.RATE), 0), source.getnframes())
        last = min(round((end + AROUND_A_SPAN) * store.RATE), source.getnframes())
        source.setpos(first)
        frames = source.readframes(max(last - first, 0))
        out = io.BytesIO()
        with wave.open(out, 'wb') as target:
            target.setparams(source.getparams())
            target.writeframes(frames)
    return out.getvalue()


def compose(parts, choices, edited=''):
    if edited.split():
        return ' '.join(edited.split())
    texts, slot = [], 0
    for part in parts:
        if isinstance(part, AgreedText):
            texts.append(part.text)
            continue
        choice = choices.get(f'slot{slot}', '0')
        if choice not in map(str, range(len(part.alternatives))):
            raise ValueError('that alternative was not offered')
        texts.append(part.alternatives[int(choice)].text)
        slot += 1
    return ' '.join(filter(None, texts))


def decide(corpus, take_id, form, seconds, at):
    with corpus.locked():
        return _decide(corpus, take_id, form, seconds, at)


def _decide(corpus, take_id, form, seconds, at):
    waiting = next((take for take in pending(corpus) if take.take_id == take_id), None)
    if waiting is None:
        return Outcome.GONE
    shown = shown_take(corpus, take_id)
    if form.get('version') != shown.version:
        return Outcome.STALE
    action, typed = Action(form.get('action')), form.get('text', '')
    if action != Action.ACCEPT and typed.split():
        return Outcome.TYPED
    kind, text, replaces, words_changed = waiting.kind, None, None, None
    if action == Action.NEXT:
        kind = DecisionKind.SKIP
    else:
        text = '' if action == Action.EMPTY else compose(shown.parts, form, typed)
        if kind == DecisionKind.SPOT_CHECK:
            take = corpus.take(take_id)
            language = take.state.take_record['language']
            replaces = take.state.reference_transcript
            words_changed = _words(text, language) != _words(replaces, language)
            if text == replaces:
                text = None
    seconds = min(max(seconds, 0), MOST_SECONDS_PER_DECISION)
    corpus.save_owner_decision(take_id, OwnerDecision(kind, seconds, at, words_changed), text, replaces=replaces)
    return Outcome.STORED


def _words(text, language):
    return score.normalise(text, language, drop_fillers=True)
