import hashlib
import io
import math
import wave
from dataclasses import dataclass, replace

from accuracy_score import score
from owner_corpus import store
from reference_transcripts import review
from reference_transcripts.review import AgreedText, DisputedSlot

SPOT_CHECK_EVERY = 10
MOST_SECONDS_PER_PAGE = 300
AROUND_A_SPAN = 0.2
STORED = 'stored'
STALE = 'stale'
GONE = 'gone'


@dataclass(frozen=True)
class Item:
    take_id: str
    kind: str


@dataclass(frozen=True)
class View:
    kind: str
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
        items += [Item(take.id, 'review') for take in members if queued_for_review(take)]
        items += [Item(take_id, 'spot-check') for take_id in _spot_checks(members)]
    return items


def queued_for_review(take):
    return take.state.review is not None and take.state.reference_transcript is None


def auto_accepted(take):
    return take.state.reference_transcript is not None and not decisions(take, 'review')


def decisions(take, kind):
    return [decision for decision in take.state.owner_reviews if decision['kind'] == kind]


def spot_check_size(accepted):
    return math.ceil(accepted / SPOT_CHECK_EVERY)


def _spot_checks(takes):
    accepted = [take for take in takes if auto_accepted(take)]
    unchecked = [take.id for take in accepted if not decisions(take, 'spot-check')]
    wanted = spot_check_size(len(accepted)) - (len(accepted) - len(unchecked))
    by_chance = sorted(unchecked, key=lambda take_id: hashlib.sha256(take_id.encode()).digest())
    return sorted(by_chance[:max(wanted, 0)])


def view(corpus, take_id):
    state = corpus.take(take_id).state
    if state.reference_transcript is not None:
        return View('spot-check', [AgreedText(state.reference_transcript)], [])
    queued = review.restore(state.review)
    parts = [_preselected_first(part) if isinstance(part, DisputedSlot) else part for part in queued.parts]
    return View('review', parts, queued.reasons)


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
    item = next((item for item in pending(corpus) if item.take_id == take_id), None)
    if item is None:
        return GONE
    shown = view(corpus, take_id)
    if form.get('version') != shown.version:
        return STALE
    decision = {'kind': item.kind, 'seconds': min(max(seconds, 0), MOST_SECONDS_PER_PAGE), 'at': at}
    action, text = form.get('action'), None
    if action == 'next':
        decision['kind'] = 'skip'
    elif action == 'accept':
        text = compose(shown.parts, form, form.get('text', ''))
        if item.kind == 'spot-check':
            take = corpus.take(take_id)
            language = take.state.take_record['language']
            decision['changed'] = _words(text, language) != _words(take.state.reference_transcript, language)
            if not decision['changed']:
                text = None
    else:
        raise ValueError('unknown action')
    corpus.save_owner_decision(take_id, decision, text)
    return STORED


def _words(text, language):
    return score.normalise(text, language, drop_fillers=True)
