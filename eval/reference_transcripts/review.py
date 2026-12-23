from dataclasses import asdict, dataclass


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


def stored(parts):
    return [asdict(part) for part in parts]


def restore(review):
    return [DisputedSlot(part['start'], part['end'], [Alternative(**choice) for choice in part['alternatives']])
            if 'alternatives' in part else AgreedText(**part) for part in review]
