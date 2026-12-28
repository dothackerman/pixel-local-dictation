import array
from dataclasses import dataclass, replace

from owner_corpus.store import RATE


def pcm_to_samples(pcm):
    return array.array('f', (value / 32768 for value in array.array('h', pcm)))


@dataclass(frozen=True)
class Word:
    text: str
    start: float | None
    end: float | None


@dataclass(frozen=True)
class Segment:
    start: int
    end: int

    @classmethod
    def restore(cls, stored):
        return cls(round(stored['start'] * RATE), round(stored['end'] * RATE))

    def stored(self):
        return {'start': self.start / RATE, 'end': self.end / RATE}

    def audio(self, pcm):
        return pcm[self.start * 2:self.end * 2]

    def place(self, word):
        if word.start is None:
            return word
        offset = self.start / RATE
        return replace(word, start=word.start + offset, end=word.end + offset)


def timed_words(words, aligned, form):
    forms = [form(word) for word in words]
    times, reached = {}, 0
    for text, span in aligned:
        if (found := form(text)) in forms[reached:]:
            number = forms.index(found, reached)
            times[number], reached = span, number + 1
    return [Word(word, *times.get(number, (None, None))) for number, word in enumerate(words)]
