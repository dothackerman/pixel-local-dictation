import re
from decimal import Decimal
from typing import NamedTuple

from accuracy_score import normalization
from accuracy_score.normalization import CURRENCIES, CURRENCY, spelled_words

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
SIGNS = ''.join(CURRENCY)
CLOCK_UHR = re.compile(r'\b(\d{1,2})[:.](\d\d)\s*uhr\b', re.I)
CLOCK_AM_PM = re.compile(r'\b(\d{1,2})[:.](\d\d)\s*([ap])\.?\s?m\b\.?', re.I)
AM_PM = re.compile(r'\b([ap])\.?\s?m\b\.?', re.I)
MINUS_SIGN = re.compile(rf'(?<![\w.,])[-−](?=[{SIGNS}]?\d)')
SPACED_DASH = re.compile(rf'(?<![\w.,])[-−](?=\s+[{SIGNS}]?\d)')
CURRENCY_SIGN = re.compile(rf'([{SIGNS}])(\s*)(?=(\d?))')
BARE_FRACTION = re.compile(r'(?<![\w.,])\.(?=\d)')
SLASH = re.compile(r'(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])')
MARK = re.compile(r'[.,;:!?…]+(?=[^\w\s]*(?:\s|$))|["“”„«»()\[\]…–—\n]|(?<=\d)[-−:](?=\d)|(?<=\s)[-−](?=\s)')
DASH, CLAUSE_END, SENTENCE_END, OVER, SIGN = 'zzdash', 'zzclause', 'zzsentence', 'zzover', 'zzsign'
HALVES = {'en': ('half',), 'de': ('halbe', 'halben', 'halber', 'halbes', 'halbem')}
ADDED_PARTS = {
    'en': {('and', 'a', part): value for part, value in (('half', Decimal('0.5')), ('quarter', Decimal('0.25')))},
    'de': {('und', article, part): value for article in ('ein', 'eine', 'einen', 'einem', 'einer')
           for part, value in (*((half, Decimal('0.5')) for half in HALVES['de']), ('viertel', Decimal('0.25')))},
}
DENOMINATORS = {'en': {'quarter': 4, 'quarters': 4, 'third': 3, 'thirds': 3}, 'de': {'viertel': 4, 'drittel': 3}}
LONE_PARTS = {'en': {'quarter': (Decimal('0.25'), True), **dict.fromkeys(HALVES['en'], (Decimal('0.5'), False))},
              'de': {'viertel': (Decimal('0.25'), True), 'dreiviertel': (Decimal('0.75'), False),
                     **dict.fromkeys(HALVES['de'], (Decimal('0.5'), False))}}
TIMES = {'once': (1, True), 'twice': (2, False), 'thrice': (3, False)}
SUBUNITS = ('cent', 'cents', 'pence', 'rappen')
CONNECTORS = {'en': 'and', 'de': 'und'}
DECIMAL_POINTS = {'en': 'point', 'de': 'komma'}
THOUSANDS = {language: re.compile(rf'(?<![\d.,])[1-9]\d{{0,2}}(?:{separator}\d{{3}})+(?!\d)')
             for language, separator in (('en', ','), ('de', r'\.'))}
GERMAN_CARDINALS = {**normalization.NUM['de'], **normalization.GERMAN_NUMBERS, 'zwanzig': 20}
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
UNIT, AFTER_NUMBER, START = range(3)


class Changes(NamedTuple):
    negations: set
    numbers: set
    names: set


class _Text(NamedTuple):
    words: list
    named: list
    ends: set
    language: str


class _Phrase(NamedTuple):
    value: Decimal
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


def _connects(words, index, language):
    number = _number_word(words[index + 1], language) if index + 1 < len(words) else None
    before = MULTIPLIERS[language].get(words[index - 1])
    if not before or not number or number[0] >= 100 or (language == 'de' and number[1]):
        return False
    return index + 2 == len(words) or MULTIPLIERS[language].get(words[index + 2]) != before


def _year(words, start, index, language):
    first, second = (_number_word(words[k], language) for k in (start, index))
    return (language == 'en' and index == start + 1 and first is not None and first[0] in range(11, 21) and second[0] in range(10, 100)
            and not words[start].endswith(ORDINAL_ENDINGS)
            and bool(DIGITS.fullmatch(words[start])) == bool(DIGITS.fullmatch(words[index])))


def _times(word, language):
    if language == 'en':
        return TIMES.get(word)
    return _number_word(word.removesuffix('mal'), language) if word.endswith('mal') else None


def _phrases(text, start):
    words, language = text.words, text.language
    if start >= len(words):
        return []
    times = _times(words[start], language)
    if times:
        return [_Phrase(Decimal(times[0]), start + 1, times[1])]
    total, current, largest, below, mark = Decimal(0), None, None, None, start
    whole, decimals, connected, optional, end = None, None, False, False, start
    readings = {}
    while end < len(words):
        word, number = words[end], _number_word(words[end], language)
        factor = MULTIPLIERS[language].get(word)
        bound = connected or factor or word == DECIMAL_POINTS[language] or (
            end == start + 1 and word != 'third' and word in DENOMINATORS[language])
        if end > start and (end in text.ends or not bound):
            readings[end] = _Phrase(total + (current or 0), end, optional)
        connected = False
        if decimals is not None and (number and number[0] == int(number[0]) or word == 'oh'):
            if decimals and _tens_unit(words, end, language):
                decimals = decimals[:-1] + str(number[0])
            else:
                decimals += '0' if word == 'oh' else word if word.isdigit() else str(number[0])
            current = whole + Decimal('0.' + decimals)
        elif factor == 100:
            if current is not None and current >= 100:
                break
            current, below, decimals = (Decimal(1) if current is None else current) * factor, factor, None
            if word == 'hundredth':
                end += 1
                break
        elif factor:
            if largest and factor >= largest:
                if current is not None:
                    current, end = None, mark
                break
            total += (Decimal(1) if current is None else current) * factor
            current, largest, below, mark, decimals = None, factor, factor, end + 1, None
        elif end == start and word in LONE_PARTS[language]:
            current, optional = LONE_PARTS[language][word]
            if words[end + 1:end + 2] == ['a'] and MULTIPLIERS[language].get(' '.join(words[end + 2:end + 3])):
                end += 1
        elif end > start and tuple(words[end:end + 3]) in ADDED_PARTS[language]:
            if language == 'de' and ' '.join(words[end + 3:end + 4]) in MULTIPLIERS['de']:
                break
            part = ADDED_PARTS[language][tuple(words[end:end + 3])]
            current, end, below = largest * part if current is None else current + part, end + 2, None
        elif word in DENOMINATORS[language] and end == start + 1 and current and (word != 'third' or current == 1):
            current, end = current / DENOMINATORS[language][word], end + 1
            break
        elif word == OVER and end == start + 1 and current is not None and int(words[end + 1]):
            current, end = current / int(words[end + 1]), end + 2
            break
        elif word == CONNECTORS[language] and end > start and _connects(words, end, language):
            connected = True
        elif (word == DECIMAL_POINTS[language] and current is not None and decimals is None and end + 1 < len(words)
              and (words[end + 1] == 'oh' or _number_word(words[end + 1], language))):
            whole, decimals, below, connected = current, '', None, True
        elif word == 'oh' and end == start + 1 and current in range(11, 21) and (
                ' '.join(words[end + 1:end + 2]) in normalization.EN_UNITS):
            current, end = current * 100 + normalization.EN_UNITS[words[end + 1]], end + 1
        elif number is None:
            break
        else:
            if end == start:
                current, optional = number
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
        optional = optional and end == start + 1
    if end == start:
        return []
    readings[end] = _Phrase(total + (current or 0), end, optional and end == start + 1)
    first_end = next((index for index in range(start + 1, end) if index in text.ends), end)
    return sorted(readings.values(), key=lambda phrase: (phrase.end > first_end, -phrase.end))


def _prices(text, phrase):
    words, at = text.words, phrase.end + 1
    if at >= len(words) or words[phrase.end] not in CURRENCIES or phrase.value != int(phrase.value):
        return
    connected = words[at] == CONNECTORS[text.language]
    for cents in _phrases(text, at + connected):
        subunit = cents.end < len(words) and words[cents.end] in SUBUNITS
        if cents.value in range(100) and (subunit or not connected and not cents.optional):
            yield _Phrase(phrase.value + cents.value / 100, cents.end + subunit, False)


def _token_step(token, after, rank=0):
    return _Step(token, after, rank, token.named or token.kind != WORD and not token.optional)


def _amounts(text, start):
    if start < len(text.words) and text.words[start].startswith(SIGN):
        return [(phrase, phrase.end, (phrase.end, UNIT, start, phrase.end)) for phrase in _phrases(text, start + 1)]
    amounts = []
    for phrase in _phrases(text, start):
        alone = [(phrase, phrase.end, (phrase.end, AFTER_NUMBER))]
        priced = [(price, phrase.end, (phrase.end, UNIT, phrase.end, price.end)) for price in _prices(text, phrase)]
        amounts += alone + priced if phrase.end + 1 in text.ends else priced + alone
    return amounts


def _number_steps(text, start, signs=(1,), first=None):
    steps, at = [], start + (start < len(text.words) and text.words[start].startswith(SIGN))
    for sign in signs:
        for phrase, end, after in _amounts(text, start):
            alone = first is None and end == start + 1 and after[1] != UNIT and text.words[start].isalpha()
            token = _Token(NUMBER, phrase.value * sign, phrase.optional and sign == 1,
                           any(text.named[at:end]), text.words[start] if alone else None)
            steps.append(_token_step(token, after, len(steps)))
    return steps


def _steps(text, node, negations):
    position, reached = node[:2]
    if reached == UNIT:
        word = text.words[node[2]].removeprefix(SIGN)
        return [_token_step(_Token(WORD, word, False, text.named[node[2]], word), (node[3], AFTER_NUMBER))]
    word = text.words[position]
    if word in ('minus', DASH):
        subtracted = reached == AFTER_NUMBER and position not in text.ends
        signs = (1, -1) if subtracted or word == DASH else (-1,)
        steps = _number_steps(text, position + 1, signs, position)
    else:
        steps = _number_steps(text, position)
    kind = NEGATION if negations[position] else WORD
    return steps or [_token_step(_Token(kind, negations[position] or word, False, text.named[position], word),
                                 (position + 1, START))]


def _marked(text, language):
    def mark(match):
        title = text[:match.start()].split()[-1:]
        if title and title[0].lower() + match[0] in TITLES:
            return ' '
        return f' {SENTENCE_END if re.search("[.!?…]", match[0]) else CLAUSE_END} '

    def currency(match):
        written = text[:match.start()]
        last = ''.join(written.split()[-1:]).lower()
        counted = last[-1:].isdigit() or last in MULTIPLIERS[language] or _number_word(last, language)
        belongs_before = match[3] and not (counted and (match[2] or written[-1:].isdigit()))
        return f' {SIGN if belongs_before else ""}{CURRENCY[match[1]]} '

    def minutes(match, unit=''):
        return f'{match[1]}{unit}' + (f' {match[2]}' if int(match[2]) else '')

    text = CLOCK_UHR.sub(lambda match: minutes(match, ' uhr'), text)
    text = CLOCK_AM_PM.sub(lambda match: f'{minutes(match)} {match[3]}m', text)
    text = AM_PM.sub(r'\1m', text)
    text = SPACED_DASH.sub(f' {DASH} ', MINUS_SIGN.sub(' minus ', text))
    text = THOUSANDS[language].sub(lambda match: re.sub(r'\D', '', match[0]), text)
    text = BARE_FRACTION.sub('0.', text)
    text = SLASH.sub(rf'\1 {OVER} \2', text)
    text = CURRENCY_SIGN.sub(currency, text)
    return MARK.sub(mark, text)


def _read(text, language, listed, names_count):
    words, named, ends, starts = [], [], set(), True
    for written in _marked(text, language).split():
        if written in (CLAUSE_END, SENTENCE_END):
            ends.add(len(words))
            starts = starts or written == SENTENCE_END
            continue
        bare = written.lstrip('\'‘')
        name = names_count and language == 'en' and not starts and bare[:1].isupper() and not PRONOUN_I.match(bare)
        for word in spelled_words(written, language):
            words.append(word)
            named.append(name or word.removeprefix(SIGN) in listed)
        starts = False
    return _Text(words, named, ends, language)


def _stream(text, language, listed, names_count):
    text = _read(text, language, listed, names_count)
    negations = _negations(text.words, language)
    nodes, waiting = {}, [(0, START)]
    while waiting:
        node = waiting.pop()
        if node not in nodes and (node[1] == UNIT or node[0] < len(text.words)):
            nodes[node] = _steps(text, node, negations)
            waiting += [step.after for step in nodes[node]]
    order = {node: index for index, node in enumerate(sorted(nodes))}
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
                    cost = costs[before.after][after.after] + before.rank + after.rank
                    if not same:
                        cost += (EDIT * (1 if a.kind == b.kind else 2)
                                 + MEANING_CHANGE * (before.changes_meaning or after.changes_meaning))
                    if best is None or cost < best:
                        best, choice = cost, (before.after, after.after, None if same else (a, b))
                    if not same and a.surface and b.surface and a.surface[0] == b.surface[0]:
                        end = _same_letters(reference, hypothesis, before, after)
                        if end and costs[end[0]][end[1]] <= best:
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
