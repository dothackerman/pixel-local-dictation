from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from reference_transcripts.segment import Word


@dataclass(frozen=True)
class LocalModel:
    name: str
    environment: str
    files: tuple[str, ...]
    load: Callable[[Path], object]


def require_files(models, files):
    missing = [str(models / name) for name in files if not (models / name).is_file()]
    if missing:
        raise FileNotFoundError('missing model files: ' + ', '.join(missing))


def timed_words(words, aligned, form):
    forms = [form(word) for word in words]
    times, reached = {}, 0
    for text, span in aligned:
        if (found := form(text)) in forms[reached:]:
            number = forms.index(found, reached)
            times[number], reached = span, number + 1
    return [Word(word, *times.get(number, (None, None))) for number, word in enumerate(words)]
