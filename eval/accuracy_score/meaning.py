import re
from decimal import Decimal
from difflib import SequenceMatcher
from typing import NamedTuple

from accuracy_score import normalization
from accuracy_score.normalization import transcript_words

NEGATIONS = {
    'en': {**{word: word for word in ('not', 'no', 'never', 'none', 'nothing', 'nobody', 'nowhere',
                                      'neither', 'nor', 'without')}, 'cannot': 'not'},
    'de': {**{word: word for word in ('nicht', 'nichts', 'nie', 'niemand', 'nirgends', 'nein', 'ohne',
                                      'weder', 'keinerlei', 'keineswegs',
                                      'keinesfalls')},
           **dict.fromkeys(('kein', 'keine', 'keinen', 'keinem', 'keiner', 'keines', 'keins'), 'kein'),
           'niemals': 'nie', 'niemanden': 'niemand', 'niemandem': 'niemand', 'nirgendwo': 'nirgends',
           'nirgendwohin': 'nirgends'},
}
NT_STEMS = frozenset('ain aren can couldn didn doesn don hadn hasn haven isn mightn mustn needn '
                     'shan shouldn wasn weren won wouldn'.split())
NEGATIONS['en'].update({stem + 't': 'not' for stem in NT_STEMS})
OPENING = '"\'“„‘«('
SENTENCE_END = re.compile(r'[.!?…][^\w\s]*$')
PRONOUN_I = re.compile(r'I(?:[’\']\w+)?\W*$')
TITLES = frozenset(('mr.', 'mrs.', 'ms.', 'dr.', 'prof.', 'st.'))
NUMBER_WORDS = {
    'en': {'zero': (0, False), 'one': (1, True)},
    'de': {'null': (0, False),
           **dict.fromkeys(('ein', 'eine', 'einen', 'einem', 'einer', 'eines', 'eins'), (1, True))},
}
DIGITS = re.compile(r'\d+(\.\d+)?')
EN_VALUES = {**normalization.NUM['en'], **normalization.EN_UNITS, **normalization.EN_ORDINAL_UNITS,
             **normalization.EN_TENS, **dict(fortieth=40, fiftieth=50, sixtieth=60, seventieth=70, eightieth=80,
                                             ninetieth=90)}
ORDINAL_ENDINGS = ('st', 'nd', 'rd', 'th')
GERMAN_HALF = re.compile(r'(?:anderthalb|(.*)einhalb)(?:e|en|er|es|em)?')
MINUS_SIGN = re.compile(r'(?<![\w.,])[-−](?=[£€]?\d)')
SPACED_DASH = re.compile(r'(?<![\w.,])[-−](?=\s+[£€]?\d)')
DASH = 'zzdash'
HALVES = {'en': ('half',), 'de': ('halbe', 'halben', 'halber', 'halbes', 'halbem')}
GERMAN_ARTICLES = [['ein'], ['eine'], ['einen'], ['einem'], ['einer']]
CURRENCIES = ('franken', 'pounds', 'euros')
CLOCK_EXCEPTIONS = [[unit] for unit in ('minuten', 'gramm', 'kilometer', 'liter', 'franken')]
CONNECTORS = {'en': 'and', 'de': 'und'}
DECIMAL_POINTS = {'en': 'point', 'de': 'komma'}
THOUSANDS = {language: re.compile(rf'(?<![\d.,])[1-9]\d{{0,2}}(?:{separator}\d{{3}})+(?!\d)')
             for language, separator in (('en', ','), ('de', r'\.'))}
GERMAN_CARDINALS = {**normalization.NUM['de'], **normalization._german_numbers(), 'zwanzig': 20}
GERMAN_ORDINAL_STEMS = {
    **dict(erst=1, zweit=2, dritt=3, viert=4, fünft=5, sechst=6, siebt=7, siebent=7, acht=8, neunt=9, zehnt=10,
           elft=11, zwölft=12),
    **{word + ('t' if number < 20 else 'st'): number
       for word, number in GERMAN_CARDINALS.items() if number > 12},
}
GERMAN_VALUES = {
    **GERMAN_CARDINALS, 'eins': 1,
    **{stem + ending: number for stem, number in GERMAN_ORDINAL_STEMS.items()
       for ending in ('e', 'en', 'er', 'es', 'em')},
}
MULTIPLIERS = {'en': {'hundred': 100, 'hundredth': 100, 'thousand': 10**3, 'million': 10**6, 'billion': 10**9},
               'de': {'hundert': 100, 'tausend': 10**3, 'million': 10**6, 'millionen': 10**6,
                      'milliarde': 10**9, 'milliarden': 10**9, 'billion': 10**12, 'billionen': 10**12}}
WORD, NUMBER, NEGATION = 'word', 'number', 'negation'
EDIT, MEANING_CHANGE = 1 << 40, 1 << 20


class Changes(NamedTuple):
    negations: set
    numbers: set
    names: set


class _Phrase(NamedTuple):
    value: Decimal
    start: int
    end: int
    optional: bool


class _Token(NamedTuple):
    kind: str
    value: object
    optional: bool
    named: bool
    surface: object


class _Step(NamedTuple):
    token: _Token
    after: object
    rank: int
    changes_meaning: bool


def _negations(words, language):
    values = []
    for index, word in enumerate(words):
        if language == 'en' and word == 't' and index and words[index - 1] in NT_STEMS:
            values.append('not')
        else:
            values.append(NEGATIONS[language].get(word))
    return values


def _german_value(word):
    if word in GERMAN_VALUES:
        return GERMAN_VALUES[word]
    for name, factor in (('tausend', 1000), ('hundert', 100)):
        if name in word:
            left, right = word.split(name, 1)
            before = 1 if left in ('', 'ein') else _german_value(left)
            after = _german_value(right.removeprefix('und')) if right else 0
            return None if before is None or after is None else before * factor + after
    return None


def _german_half(word):
    match = GERMAN_HALF.fullmatch(word)
    if not match:
        return None
    whole = match[1]
    if whole is None:
        return Decimal('1.5')
    before = 0 if not whole else 1 if whole == 'ein' else _german_value(whole)
    return None if before is None else before + Decimal('0.5')


def _number_word(word, language):
    if DIGITS.fullmatch(word):
        return Decimal(word), False
    if word in NUMBER_WORDS[language]:
        value, optional = NUMBER_WORDS[language][word]
        return Decimal(value), optional
    value = EN_VALUES.get(word) if language == 'en' else _german_half(word) or _german_value(word)
    return None if value is None else (Decimal(value), False)


def _tens_unit(words, index, language):
    return (language == 'en' and 0 < index < len(words) and words[index - 1] in normalization.EN_TENS
            and (words[index] in normalization.EN_UNITS or words[index] in normalization.EN_ORDINAL_UNITS))


def _factor_after(words, index, language):
    after = index + 3 if _tens_unit(words, index + 2, language) else index + 2
    return MULTIPLIERS[language].get(words[after]) if after < len(words) else None


def _connects(words, index, language):
    number = _number_word(words[index + 1], language) if index + 1 < len(words) else None
    before = MULTIPLIERS[language].get(words[index - 1])
    if not before or not number or number[0] >= 100 or (language == 'de' and number[1]):
        return False
    own = _factor_after(words, index, language)
    return own is None or own > before


def _ambiguous_connectors(words, language):
    return [index for index in range(1, len(words)) if words[index] == CONNECTORS[language]
            and _connects(words, index, language) and _factor_after(words, index, language)]


def _year(words, start, index, language):
    first, second = (_number_word(words[k], language) for k in (start, index))
    return (language == 'en' and index == start + 1 and first is not None and first[0] in range(11, 21) and second[0] in range(10, 100)
            and not words[start].endswith(ORDINAL_ENDINGS)
            and bool(DIGITS.fullmatch(words[start])) == bool(DIGITS.fullmatch(words[index])))


def _decimals(words, start, language):
    digits, end = '', start
    while end < len(words):
        number = _number_word(words[end], language)
        if not number or number[0] != int(number[0]):
            break
        value, end = int(number[0]), end + 1
        if _tens_unit(words, end, language):
            value, end = value + int(_number_word(words[end], language)[0]), end + 1
        digits += str(value)
    return digits, end


def _half(words, index, language):
    if language == 'en' and words[index:index + 3] == ['and', 'a', 'half']:
        return index + 3
    if (language == 'de' and words[index] == 'und' and words[index + 1:index + 2] in GERMAN_ARTICLES
            and words[index + 2:index + 3] in [[half] for half in HALVES['de']]
            and ' '.join(words[index + 3:index + 4]) not in MULTIPLIERS['de']):
        return index + 3
    return None


def _phrase(words, start, language, parted):
    total, current, largest, below, mark, end = Decimal(0), None, None, None, start, start
    while end < len(words):
        word = words[end]
        factor = MULTIPLIERS[language].get(word)
        if factor == 100:
            if current is not None and current >= 100:
                break
            current, below = (1 if current is None else current) * factor, factor
            if word == 'hundredth':
                end += 1
                break
        elif factor:
            if largest and factor >= largest:
                if current is not None:
                    current, end = None, mark
                break
            total += (1 if current is None else current) * factor
            current, largest, below, mark = None, factor, factor, end + 1
        elif end == start and word in HALVES[language]:
            current = Decimal('0.5')
            if words[end + 1:end + 2] == ['a'] and MULTIPLIERS[language].get(' '.join(words[end + 2:end + 3])):
                end += 1
        elif end > start and _half(words, end, language):
            current = Decimal(largest) / 2 if current is None else current + Decimal('0.5')
            end, below = _half(words, end, language), None
            continue
        elif word == CONNECTORS[language] and end > start and end != parted and _connects(words, end, language):
            pass
        elif word == DECIMAL_POINTS[language] and current is not None and _decimals(words, end + 1, language)[0]:
            digits, end = _decimals(words, end + 1, language)
            current, below = current + Decimal('0.' + digits), None
            continue
        else:
            number = _number_word(word, language)
            if number is None:
                break
            if end == start:
                current = number[0]
            elif _year(words, start, end, language):
                current = current * 100 + number[0]
            elif _tens_unit(words, end, language):
                current += number[0]
            elif below and number[0] < below and (word == 'eins' or not (language == 'de' and number[1])):
                current = (current or 0) + number[0]
            else:
                break
            below = None
        end += 1
    if end == start:
        return None
    first = _number_word(words[start], language)
    return _Phrase(total + (current or 0), start, end, end - start == 1 and bool(first) and first[1])


def _cents(words, phrase, language):
    end = phrase.end
    if end < len(words) and words[end] in CURRENCIES and phrase.value == int(phrase.value):
        cents = _phrase(words, end + 1, language, None)
        if cents and cents.value in range(100) and not cents.optional:
            return cents
    return None


def _capitalised_mid_sentence(text, words):
    spelled, starts = [], True
    for token in text.split():
        bare = token.lstrip(OPENING)
        name = not starts and bare[:1].isupper() and not PRONOUN_I.match(bare)
        spelled += [(word, name) for word in transcript_words(token, 'en', fold_numbers=False)]
        starts = bool(SENTENCE_END.search(token)) and bare.lower() not in TITLES
    matcher = SequenceMatcher(None, [word for word, _ in spelled], words, autojunk=False)
    return {b + k for a, b, size in matcher.get_matching_blocks() for k in range(size) if spelled[a + k][1]}


def _token_step(token, after, rank=0):
    return _Step(token, after, rank, token.named or token.kind != WORD and not token.optional)


def _number_steps(words, start, language, connectors, named, sign=1, sign_at=None):
    joined = _phrase(words, start, language, None)
    if not joined:
        return []
    parted = [_phrase(words, start, language, index) for index in connectors if start < index < joined.end]
    steps = []
    for rank, phrase in enumerate(dict.fromkeys([joined, *parted])):
        cents = _cents(words, phrase, language)
        value = phrase.value + cents.value / 100 if cents else phrase.value
        alone = phrase.end == start + 1 and not cents and sign_at is None and words[start].isalpha()
        first = start if sign_at is None else sign_at
        token = _Token(NUMBER, value * sign, phrase.optional and sign == 1, any(named[first:phrase.end]),
                       words[start] if alone else None)
        steps.append(_token_step(token, (phrase.end, 'currency' if cents else 'number'), rank))
    return steps


def _steps(words, node, language, connectors, negations, named):
    position, reached = node
    word = words[position]
    single = _Token(NEGATION if negations[position] else WORD, negations[position] or word, False,
                    named[position], word)
    if reached == 'currency':
        cents = _phrase(words, position + 1, language, None)
        return [_token_step(single, (cents.end, 'number'))]
    if word in ('minus', DASH):
        positive = _number_steps(words, position + 1, language, connectors, named, 1, position)
        negative = _number_steps(words, position + 1, language, connectors, named, -1, position)
        if positive:
            return positive if reached == 'number' else negative if word == 'minus' else positive + negative
    return (_number_steps(words, position, language, connectors, named)
            or [_token_step(single, (position + 1, 'word'))])


def _clock_order(words, language):
    words = list(words)
    for index in range(1, len(words) - 1):
        if (words[index] == 'uhr' and _number_word(words[index - 1], language)
                and not (index > 1 and _number_word(words[index - 2], language))):
            minutes = _phrase(words, index + 1, language, None)
            if (minutes and minutes.value in range(60) and not minutes.optional
                    and words[minutes.end:minutes.end + 1] not in CLOCK_EXCEPTIONS):
                words[index:minutes.end] = [*words[index + 1:minutes.end], 'uhr']
    return words


def _stream(text, language, listed, names_count):
    signed = SPACED_DASH.sub(f' {DASH} ', MINUS_SIGN.sub(' minus ', text))
    grouped = THOUSANDS[language].sub(lambda match: re.sub(r'\D', '', match[0]), signed)
    words = _clock_order(transcript_words(grouped, language, fold_numbers=False), language)
    capitalised = _capitalised_mid_sentence(grouped, words) if names_count and language == 'en' else set()
    named = [word in listed or index in capitalised for index, word in enumerate(words)]
    negations, connectors = _negations(words, language), _ambiguous_connectors(words, language)
    nodes, waiting = {}, [(0, 'word')]
    while waiting:
        node = waiting.pop()
        if node[0] < len(words) and node not in nodes:
            nodes[node] = _steps(words, node, language, connectors, negations, named)
            waiting += [step.after for step in nodes[node]]
    order = {node: index for index, node in enumerate(sorted(nodes, key=lambda node: (node != (0, 'word'), node)))}
    return [[step._replace(after=order.get(step.after, len(order))) for step in nodes[node]] for node in order] + [[]]


def _same_letters(reference, hypothesis, before, after):
    a, b = before.token.surface, after.token.surface
    i, j = before.after, after.after
    while a != b:
        if b.startswith(a):
            step = next((step for step in reference[i] if step.token.surface), None)
            if not step or not step.token.surface.isalpha():
                return None
            a, i = a + step.token.surface, step.after
        elif a.startswith(b):
            step = next((step for step in hypothesis[j] if step.token.surface), None)
            if not step or not step.token.surface.isalpha():
                return None
            b, j = b + step.token.surface, step.after
        else:
            return None
    return i, j


def _align(reference, hypothesis):
    n, m = len(reference), len(hypothesis)
    costs, choices = [[0] * m for _ in range(n)], [[None] * m for _ in range(n)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best, choice = None, None
            for before in reference[i]:
                for after in hypothesis[j]:
                    a, b = before.token, after.token
                    same = a.kind == b.kind and a.value == b.value
                    if a.kind == b.kind:
                        cost = costs[before.after][after.after] + before.rank + after.rank
                        if not same:
                            cost += EDIT + MEANING_CHANGE * (before.changes_meaning or after.changes_meaning)
                        if best is None or cost < best:
                            best, choice = cost, (before.after, after.after, None if same else (a, b))
                    if not same and a.surface and b.surface and a.surface[0] == b.surface[0]:
                        end = _same_letters(reference, hypothesis, before, after)
                        if end and (best is None or costs[end[0]][end[1]] <= best):
                            best, choice = costs[end[0]][end[1]], (*end, None)
            for before in reference[i]:
                cost = costs[before.after][j] + EDIT + MEANING_CHANGE * before.changes_meaning + before.rank
                if best is None or cost < best:
                    best, choice = cost, (before.after, j, (before.token,))
            for after in hypothesis[j]:
                cost = costs[i][after.after] + EDIT + MEANING_CHANGE * after.changes_meaning + after.rank
                if best is None or cost < best:
                    best, choice = cost, (i, after.after, (after.token,))
            if choice:
                costs[i][j], choices[i][j] = best, choice
    rows, i, j = [], 0, 0
    while choices[i][j]:
        i, j, row = choices[i][j]
        if row:
            rows.append(row)
    return rows


def changes(reference, hypothesis, language, listed):
    rows = _align(_stream(reference, language, listed, True), _stream(hypothesis, language, listed, False))

    def where(counts):
        return {number for number, row in enumerate(rows) if any(counts(token) for token in row)}

    return Changes(negations=where(lambda token: token.kind == NEGATION),
                   numbers=where(lambda token: token.kind == NUMBER and not token.optional),
                   names=where(lambda token: token.named))
