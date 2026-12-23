import itertools
import json
from dataclasses import dataclass

from reference_transcripts import cohere, mistral, qwen, run, voxtral_mini, whisper

CONFIG = 'voters.json'


class Refused(ValueError):
    pass


@dataclass(frozen=True)
class Slot:
    key: str
    primary: str
    fallbacks: tuple[str, ...]


SLOTS = (Slot('cohere', cohere.MODEL, (whisper.MODEL,)),
         Slot('qwen', qwen.MODEL, (whisper.MODEL,)),
         Slot('mistral', mistral.MODEL, (voxtral_mini.MODEL, whisper.MODEL)))
LINEAGES = {mistral.MODEL: mistral.LINEAGE, **{local.name: local.lineage for local in run.LOCAL_MODELS.values()}}


def described():
    return ', '.join(f'{slot.key} ({slot.primary}, falling back to {" or ".join(_options(slot))})' for slot in SLOTS)


def configured(corpus):
    chosen = _read(corpus / CONFIG)
    _refuse_shared_lineage([chosen.get(slot.key, slot.primary) for slot in SLOTS])
    return chosen


def of_take(chosen, outputs):
    voters = [name if (name := chosen.get(slot.key, slot.primary)) in outputs else None for slot in SLOTS]
    for number, slot in enumerate(SLOTS):
        if voters[number] is None and slot.key not in chosen:
            taken = {LINEAGES[name] for name in voters if name}
            voters[number] = next(
                (name for name in slot.fallbacks if name in outputs and LINEAGES[name] not in taken), None)
    return voters


def known():
    return {name for slot in SLOTS for name in (slot.primary, *slot.fallbacks)}


def _read(path):
    if not path.exists():
        return {}
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(config, dict):
            raise ValueError
    except (OSError, ValueError):
        raise Refused(f'no readable JSON object in {path}') from None
    slots = {slot.key: slot for slot in SLOTS}
    chosen = {}
    for key, value in config.items():
        if key not in slots:
            raise Refused(f'{CONFIG} names no slot "{key}", the slots are {", ".join(slots)}')
        allowed = _options(slots[key])
        if value not in list(allowed):
            raise Refused(f'{CONFIG} can only set "{key}" to {" or ".join(allowed)}, its fallbacks')
        chosen[key] = allowed[value]
    return chosen


def _options(slot):
    return {option: local.name for option, local in run.LOCAL_MODELS.items() if local.name in slot.fallbacks}


def _refuse_shared_lineage(names):
    for first, second in itertools.combinations(names, 2):
        if LINEAGES[first] == LINEAGES[second]:
            raise Refused(f'{CONFIG} makes {first} and {second} vote together, and both are {LINEAGES[first]}-lineage')
