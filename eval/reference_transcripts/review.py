from dataclasses import asdict, dataclass
from enum import StrEnum


class Reason(StrEnum):
    MISSING_OUTPUT = 'missing-output'
    NO_SPEECH = 'no-speech'
    TEXT_OVER_SILENCE = 'text-over-silence'
    DISPUTED = 'disputed'
    NUMBER = 'number'
    DATE = 'date'
    UNIT = 'unit'
    NAME = 'name'
    DICTIONARY = 'dictionary'
    LANGUAGE_MISMATCH = 'language-mismatch'


@dataclass(frozen=True)
class AgreedText:
    text: str


@dataclass(frozen=True)
class Alternative:
    text: str
    models: list


@dataclass(frozen=True)
class DisputedSlot:
    start: float
    end: float
    alternatives: list
    delete_preselected: bool = False


def restore_reasons(reasons):
    return [Reason(reason) for reason in reasons]


def stored(parts):
    return [asdict(part) for part in parts]


def restore(review):
    return [DisputedSlot(part['start'], part['end'], [Alternative(**choice) for choice in part['alternatives']],
                         part['delete_preselected'])
            if 'alternatives' in part else AgreedText(**part) for part in review]
