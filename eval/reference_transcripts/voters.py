import itertools
import json
from dataclasses import dataclass

from reference_transcripts import cohere, openrouter, qwen, voxtral_mini, whisper

CONFIG = 'voters.json'


class Refused(ValueError):
    pass


@dataclass(frozen=True)
class VoterSlot:
    key: str
    primary: str
    fallbacks: tuple[str, ...]
    clock: bool


VOTER_SLOTS = (VoterSlot('cohere', cohere.MODEL, (), clock=True),
               VoterSlot('qwen', qwen.MODEL, (), clock=True),
               VoterSlot('mistral', openrouter.MODEL, (voxtral_mini.MODEL, whisper.MODEL), clock=False))
HOSTED = next(slot for slot in VOTER_SLOTS if slot.primary == openrouter.MODEL)
LOCAL_MODELS = {'cohere': cohere.LOCAL, 'qwen': qwen.LOCAL, 'whisper': whisper.LOCAL,
                'voxtral-mini': voxtral_mini.LOCAL}
LINEAGES = {openrouter.MODEL: openrouter.LINEAGE, **{local.name: local.lineage for local in LOCAL_MODELS.values()}}
NO_FALLBACK = ('Whisper large-v3 and Voxtral Mini are Whisper-lineage like the hosted voter '
               f'{openrouter.MODEL}, and two of one lineage never vote together')


def described():
    return ', '.join(f'{slot.key} ({slot.primary}, '
                     f'{"falling back to " + " or ".join(_options(slot)) if slot.fallbacks else "no fallback"})'
                     for slot in VOTER_SLOTS)


def configured(corpus):
    chosen = _read(corpus / CONFIG)
    _refuse_shared_lineage([chosen.get(slot.key, slot.primary) for slot in VOTER_SLOTS])
    return chosen


def of_take(chosen, outputs):
    voters = [name if (name := chosen.get(slot.key, slot.primary)) in outputs else None for slot in VOTER_SLOTS]
    for number, slot in enumerate(VOTER_SLOTS):
        if voters[number] is None and slot.key not in chosen:
            taken = {LINEAGES[name] for name in voters if name}
            voters[number] = next(
                (name for name in slot.fallbacks if name in outputs and LINEAGES[name] not in taken), None)
    return voters


def is_fallback(name):
    return any(name in slot.fallbacks for slot in VOTER_SLOTS)


def would_vote_with(chosen, name, outputs):
    return name in of_take(chosen, {*outputs, name})


def known():
    return {name for slot in VOTER_SLOTS for name in (slot.primary, *slot.fallbacks)}


def _read(path):
    if not path.exists():
        return {}
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(config, dict):
            raise ValueError
    except (OSError, ValueError):
        raise Refused(f'no readable JSON object in {path}') from None
    slots = {slot.key: slot for slot in VOTER_SLOTS}
    chosen = {}
    for key, value in config.items():
        if key not in slots:
            raise Refused(f'{CONFIG} names no Voter slot "{key}", the Voter slots are {", ".join(slots)}')
        allowed = _options(slots[key])
        if not allowed:
            raise Refused(f'{CONFIG} cannot set "{key}": the {key} Voter slot has no fallback. {NO_FALLBACK}')
        if value not in list(allowed):
            raise Refused(f'{CONFIG} can only set "{key}" to {" or ".join(allowed)}, its fallbacks')
        chosen[key] = allowed[value]
    return chosen


def _options(slot):
    return {option: local.name for name in slot.fallbacks for option, local in LOCAL_MODELS.items()
            if local.name == name}


def _refuse_shared_lineage(names):
    for first, second in itertools.combinations(names, 2):
        if LINEAGES[first] == LINEAGES[second]:
            raise Refused(f'{CONFIG} makes {first} and {second} vote together, and both are {LINEAGES[first]}-lineage')
