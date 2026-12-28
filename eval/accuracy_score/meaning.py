import re
import unicodedata
from decimal import Decimal
from typing import NamedTuple

from accuracy_score import normalization
from accuracy_score.normalization import spelled_words

NEGATIONS = {
    'en': {**{word: word for word in ('not', 'no', 'never', 'none', 'nothing', 'nobody', 'nowhere',
                                      'neither', 'nor', 'without')}, 'cannot': 'not'},
    'de': {**{word: word for word in ('nicht', 'nichts', 'nie', 'niemand', 'nirgends', 'nein', 'ohne',
                                      'weder', 'keinerlei', 'keineswegs',
                                      'keinesfalls')},
           'garnicht': 'nicht', 'garnichts': 'nichts',
           **dict.fromkeys(('kein', 'keine', 'keinen', 'keinem', 'keiner', 'keines', 'keins'), 'kein'),
           'niemals': 'nie', 'niemanden': 'niemand', 'niemandem': 'niemand', 'nirgendwo': 'nirgends',
           'nirgendwohin': 'nirgends'},
}
NT_STEMS = frozenset('n ain aren can couldn didn doesn don hadn hasn haven isn mightn mustn needn '
                     'shan shouldn wasn weren won wouldn'.split())
NEGATIONS['en'].update({stem + 't': 'not' for stem in NT_STEMS})
PRONOUN_I = re.compile(r'I(?:[’\']\w+)?\W*$')
TITLES = frozenset(('mr.', 'mrs.', 'ms.', 'dr.', 'prof.', 'st.'))
NUMBER_WORDS = {
    'en': {'zero': (0, False), 'one': (1, True)},
    'de': {'null': (0, False),
           **dict.fromkeys(('ein', 'eine', 'einen', 'einem', 'einer', 'eines'), (1, True)), 'eins': (1, False)},
}
DIGITS = re.compile(r'\d+(\.\d+)?')
EN_VALUES = {**normalization.NUM['en'], **normalization.EN_UNITS, **normalization.EN_ORDINAL_UNITS,
             **normalization.EN_TENS, **dict(fortieth=40, fiftieth=50, sixtieth=60, seventieth=70, eightieth=80,
                                             ninetieth=90)}
ORDINAL_ENDINGS = {'en': ('st', 'nd', 'rd', 'th'), 'de': ('te', 'ten', 'ter', 'tes', 'tem')}
GERMAN_HALF = re.compile(r'(?:anderthalb|(.*)einhalb)(?:e|en|er|es|em)?')
CURRENCY = {**normalization.CURRENCY, '$': 'dollars'}
CURRENCIES = (*normalization.CURRENCIES, 'dollars')
SIGNS = ''.join(CURRENCY)
TOKEN = re.compile(r"(?:[^\W_]|(?<=\d)[.,'’](?=\d))+")
READABLE = re.compile(r"(?:\d{1,3}(?:['’]\d{3})+|\d+)(?:[.,]\d+)?([^\W\d_]*)")
ATTACHED = {language: frozenset(('', *units, *'st nd rd th km kmh cm mm kg g mg µg mcg l ml cl dl h min am pm uhr mal kwh kw '
                                              'gb mb tb hz mhz ghz'.split()))
            for language, units in (('en', ()), ('de', ('m', 'mio', 'mrd')))}
LEADING_ZERO = re.compile(r'0\d+')
VULGAR_FRACTION = re.compile('[¼-¾⅐-⅞↉]')
CLOCK_HOUR_ZERO = re.compile(r'(?<![\w:.,])0(\d)(?=:\d\d(?!\d)|\s?(?:uhr|[ap]m)\b)', re.I)
CLOCK_SPACED = re.compile(r'(?<![\w:.,])(?<!\d\s)0(\d)(?=\s[0-5]\d\b(?!\s?\d))')
CLOCK_FULL_HOUR = re.compile(r'(?<![\w:.,])(\d{1,2}):00(?![\d:])')
CLOCK_MINUTE_ZERO = re.compile(r'((?<=\d:)|(?<=\buhr\s))0(\d)(?!\d)', re.I)
CLOCK_UHR = re.compile(r'\b(\d{1,2})[:.](\d\d)\s*uhr\b', re.I)
CLOCK_AM_PM = re.compile(r'\b(\d{1,2})[:.](\d\d)\s*([ap])\.?\s?m\b\.?', re.I)
AM_PM = re.compile(r'\b([ap])\.?\s?m\b\.?', re.I)
SIGN_AFTER_CURRENCY = re.compile(rf'(?<!\d)([{SIGNS}])\s?([-−–])(?=\.?\d)')
MINUS_SIGN = re.compile(rf'(?<![\w.,%{SIGNS}])[-−–](?=[^\w\s−–-]?\.?\d)')
RANGE_DASH = re.compile(rf'(?<=\d[%{SIGNS}])[-−–](?=[^\w\s]?\d)')
SPACED_DASH = re.compile(rf'(?<![\w.,])[-−](?=\s+[{SIGNS}]?\.?\d)')
CURRENCY_SIGN = re.compile(rf'([{SIGNS}])(\s*)(?=(\d?))')
BARE_FRACTION = re.compile(r'(?<![\w.,])\.(?=\d)')
FRACTION = re.compile(r'(?<![\w./,])(?:(\d+)\s+)?(\d{1,2})/(\d{1,3})(?![\w/])')
NUMERO_SIGN = re.compile(r'\bno\.(?=\s*\d)', re.I)
MARK = re.compile(r'[.,;:!?…]+(?=[^\w\s]*(?:\s|$))|["“”„«»()\[\]…–—\n]|(?<=\d)[-−:](?=\d)|(?<=\s)[-−](?=\s)')
DASH, CLAUSE_END, SENTENCE_END, SIGN, NUMERO = 'zzdash', 'zzclause', 'zzsentence', 'zzsign', 'zznumero'
NEGATIONS['en'][NUMERO] = 'no'
HALVES = {'en': ('half',), 'de': ('halb', 'halbe', 'halben', 'halber', 'halbes', 'halbem')}
ADDED_PARTS = {
    'en': {('and', article, part): Decimal(1) / under for article in ('a', 'one')
           for part, under in (('half', 2), ('quarter', 4), ('third', 3))},
    'de': {('und', article, part): value for article in ('ein', 'eine', 'einen', 'einem', 'einer')
           for part, value in (*((half, Decimal('0.5')) for half in HALVES['de']), ('viertel', Decimal('0.25')),
                               ('drittel', Decimal(1) / 3))},
}
TIMES = {'once': 1, 'twice': 2, 'thrice': 3}
SUBUNITS = ('cent', 'cents', 'penny', 'pence', 'rappen')
CONNECTORS = {'en': 'and', 'de': 'und'}
DECIMAL_POINTS = {'en': 'point', 'de': 'komma'}
ABSORBED = frozenset(('minus', 'a', 'oh', *SUBUNITS, *CONNECTORS.values(), *DECIMAL_POINTS.values()))
THOUSANDS = {language: re.compile(rf'(?<![\d.,])[1-9]\d{{0,2}}(?:{separator}\d{{3}})+(?!\d|{separator}\d)')
             for language, separator in (('en', ','), ('de', r'\.'))}
GERMAN_CARDINALS = {**normalization.NUM['de'], **normalization.GERMAN_NUMBERS, 'zwanzig': 20}
GERMAN_ORDINAL_STEMS = {
    **dict(erst=1, zweit=2, dritt=3, viert=4, fünft=5, sechst=6, siebt=7, siebent=7, acht=8, neunt=9, zehnt=10,
           elft=11, zwölft=12),
    **{word + ('t' if number < 20 else 'st'): number
       for word, number in GERMAN_CARDINALS.items() if number > 12},
    **dict(tausendst=10**3, millionst=10**6, milliardst=10**9),
}
GERMAN_ORDINAL_TAILS = ('ste', 'sten', 'ster', 'stes', 'stem')
GERMAN_VALUES = {
    **GERMAN_CARDINALS, 'eins': 1,
    **{stem + ending: number for stem, number in GERMAN_ORDINAL_STEMS.items()
       for ending in ('e', 'en', 'er', 'es', 'em')},
}
ENGLISH_ORDINALS = {word: number for word, number in EN_VALUES.items()
                    if number > 2 and word.endswith(ORDINAL_ENDINGS['en'])}
GERMAN_PARTS = {stem + 'el': number for stem, number in GERMAN_ORDINAL_STEMS.items() if number > 2}
DENOMINATORS = {'en': {'quarter': 4, 'quarters': 4, 'halves': 2,
                       **{word + 's': number for word, number in ENGLISH_ORDINALS.items()}},
                'de': GERMAN_PARTS}
DENOMINATORS_OF_ONE = {'en': {'half': 2, **ENGLISH_ORDINALS}, 'de': dict.fromkeys(HALVES['de'], 2)}
LONE_PARTS = {'en': {'quarter': Decimal('0.25'), 'half': Decimal('0.5')},
              'de': {**{word + part: Decimal(above) / under for part, under in GERMAN_PARTS.items() if under <= 12
                        for word, above in normalization.NUM['de'].items() if above < under},
                     **{part: Decimal(1) / under for part, under in GERMAN_PARTS.items()},
                     **dict.fromkeys(HALVES['de'], Decimal('0.5'))}}
MULTIPLIERS = {'en': {'hundred': 100, 'hundredth': 100, 'thousand': 10**3, 'million': 10**6, 'billion': 10**9,
                      'bn': 10**9, 'trillion': 10**12, 'thousandth': 10**3, 'millionth': 10**6, 'billionth': 10**9},
               'de': {'hundert': 100, 'tausend': 10**3, 'million': 10**6, 'millionen': 10**6,
                      'mio': 10**6, 'milliarde': 10**9, 'milliarden': 10**9, 'mrd': 10**9,
                      'billion': 10**12, 'billionen': 10**12}}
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
    value: object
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
            after = _german_value(right.removeprefix('und')) if right and right not in GERMAN_ORDINAL_TAILS else 0
            return None if before is None or after is None else before * factor + after
    return None


def _german_half(word):
    match = GERMAN_HALF.fullmatch(word)
    if not match:
        return None
    whole = match[1]
    if whole is None:
        return Decimal('1.5')
    whole = whole.removesuffix('und')
    before = 0 if not whole else 1 if whole == 'ein' else _german_value(whole)
    return None if before is None else before + Decimal('0.5')


def _number_word(word, language):
    if LEADING_ZERO.fullmatch(word):
        return None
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
    if not before or not number or number[0] >= 100 or words[index + 1].isdecimal():
        return False
    return index + 2 == len(words) or MULTIPLIERS[language].get(words[index + 2]) != before


def _year(words, start, index, language):
    first, second = (_number_word(words[k], language) for k in (start, index))
    return (language == 'en' and index == start + 1 and first is not None and first[0] in range(13, 21)
            and second[0] in range(10, 100) and not words[start].endswith(ORDINAL_ENDINGS['en'])
            and not words[start].isdecimal())


TAKES_THE_ONE_BEFORE = frozenset((*CURRENCIES, *SUBUNITS, '%', *(
    word for language, units in ATTACHED.items() for unit in units if unit and unit not in ('mal', *ORDINAL_ENDINGS['en'])
    for word in spelled_words(unit, language))))


def _taken(text, index):
    words, language = text.words, text.language
    before = words[index - 1] if index and index not in text.ends else ''
    after = words[index + 1:index + 3] if index + 1 not in text.ends else []
    return (_combines(text, index) or before in LONE_PARTS[language] or before == 'minus'
            or after[:1] and after[0].removeprefix(SIGN) in TAKES_THE_ONE_BEFORE or after == ['o', 'clock']
            or language == 'en' and (before in CURRENCIES or before == 'oh' and _spells_number(words, index - 2, language)
                                     or after[:1] == ['oh'] and _spells_number(words, index + 2, language)))


def _spells_number(words, index, language):
    return 0 <= index < len(words) and words[index].isalpha() and _number_word(words[index], language)


def _combines(text, index):
    words, language = text.words, text.language
    for step in (-1, 1):
        other = index + step
        connected = 0 <= other < len(words) and words[other] == CONNECTORS[language]
        other += step * connected
        if not 0 <= other < len(words) or not words[other].isalpha():
            continue
        word, number = words[other], _number_word(words[other], language)
        multiplies = word in MULTIPLIERS[language] or _open_below(word, language)
        if not multiplies and (not number or word.endswith(ORDINAL_ENDINGS[language])):
            continue
        marked = any(end in text.ends for end in range(min(index, other) + 1, max(index, other) + 1))
        if multiplies and step < 0 or not marked and (multiplies or not connected or number[0] >= 20):
            return True
    return False


def _times(word, language):
    if language == 'en':
        return (TIMES[word], False) if word in TIMES else None
    return _number_word(word.removesuffix('mal'), language) if word.endswith('mal') else None


def _unreadable(word):
    return any(c.isnumeric() for c in word) and not DIGITS.fullmatch(word) or LEADING_ZERO.fullmatch(word)


def _phrases(text, start):
    words, language = text.words, text.language
    if start >= len(words):
        return []
    if _unreadable(words[start]):
        return [_Phrase(words[start], start + 1, False)]
    times = _times(words[start], language)
    if times:
        return [_Phrase(Decimal(times[0]), start + 1, times[1])]
    total, current, largest, below, mark = Decimal(0), None, None, None, start
    whole, decimals, connected, end = None, None, False, start
    one = words[start] in NUMBER_WORDS[language] and NUMBER_WORDS[language][words[start]][1]
    optional = one and not _taken(text, start)
    readings = {}
    while end < len(words):
        word, number = words[end], _number_word(words[end], language)
        following = words[end + 1] if end + 1 < len(words) else ''
        factor, digits = MULTIPLIERS[language].get(word), word[0].isdecimal()
        connects = end > start and word == CONNECTORS[language] and _connects(words, end, language)
        if end > start and not connected and (end in text.ends or connects):
            readings[end] = _Phrase(total + (current or 0), end, optional and end == start + 1)
        connected = False
        if decimals is not None and end not in text.ends and (
                word == 'oh' or number and not digits and number[0] == int(number[0])):
            if decimals and _tens_unit(words, end, language):
                decimals = decimals[:-1] + str(number[0])
            else:
                decimals += '0' if word == 'oh' else str(number[0])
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
            if language == 'en' and word.endswith('th'):
                end += 1
                break
        elif end == start and word in LONE_PARTS[language]:
            current = LONE_PARTS[language][word]
            if following == 'a' and MULTIPLIERS[language].get(' '.join(words[end + 2:end + 3])):
                end += 1
        elif end > start and tuple(words[end:end + 3]) in ADDED_PARTS[language]:
            if language == 'de' and ' '.join(words[end + 3:end + 4]) in MULTIPLIERS['de']:
                break
            part = ADDED_PARTS[language][tuple(words[end:end + 3])]
            current, end, below = largest * part if current is None else current + part, end + 2, None
        elif end == start + 1 and end not in text.ends and current and word in DENOMINATORS[language]:
            current = current / DENOMINATORS[language][word]
        elif (end == start + 1 and end not in text.ends and (one or words[start] == '1')
              and word in DENOMINATORS_OF_ONE[language]):
            current = current / DENOMINATORS_OF_ONE[language][word]
        elif connects:
            connected = True
        elif (word == DECIMAL_POINTS[language] and decimals is None and (current is not None or end == start)
              and end + 1 not in text.ends and (following == 'oh' or following.isdecimal()
                                                or _number_word(following, language))):
            whole, decimals, below, connected = current or Decimal(0), '', None, True
            if following.isdecimal():
                current, end = whole + Decimal('0.' + following), end + 2
                decimals = None
                continue
        elif word == 'oh' and end == start + 1 and current in range(13, 21) and not words[start].isdecimal() and (
                following in normalization.EN_UNITS):
            current, end = current * 100 + normalization.EN_UNITS[following], end + 1
        elif number is None:
            break
        else:
            if end == start:
                current = number[0]
            elif end in text.ends and not below or digits and not (
                    below and number[0] < below and MULTIPLIERS[language].get(following, below) < below):
                break
            elif _year(words, start, end, language):
                current = current * 100 + number[0]
            elif _tens_unit(words, end, language):
                current += number[0]
            elif below and number[0] < below:
                current = (current or 0) + number[0]
            else:
                break
            below = _open_below(word, language)
        end += 1
    if end == start:
        return []
    readings[end] = _Phrase(total + (current or 0), end, optional and end == start + 1)
    marks = [index for index in range(start + 1, end) if index in text.ends]
    first_end = marks[0] if marks else end
    whole_ends = {mark: max((phrase.end for phrase in _phrases(text, mark)), default=mark) for mark in marks}
    kept = [phrase for phrase in readings.values()
            if all(whole_ends[mark] <= phrase.end for mark in marks if mark < phrase.end)]
    return sorted(kept, key=lambda phrase: (phrase.end > first_end, -phrase.end))


def _open_below(word, language):
    if language == 'de' and word.endswith('tausend'):
        return 1000
    return 100 if language == 'de' and word.endswith('hundert') else None


def _price(text, phrase):
    words, at = text.words, phrase.end + 1
    if (at >= len(words) or words[phrase.end] not in CURRENCIES or isinstance(phrase.value, str)
            or phrase.value != int(phrase.value)):
        return None
    connected = words[at] == CONNECTORS[text.language]
    first = at + connected
    padded = first < len(words) and re.fullmatch(r'0\d', words[first])
    for cents in [_Phrase(Decimal(words[first]), first + 1, False)] if padded else _phrases(text, first):
        if isinstance(cents.value, str):
            continue
        subunit = cents.end < len(words) and words[cents.end] in SUBUNITS
        two_digits = cents.value >= 10 or len(words[at]) == 2 and words[at].isdecimal()
        if cents.value in range(100) and (subunit or two_digits and not connected and at not in text.ends):
            return _Phrase(phrase.value + cents.value / 100, cents.end + subunit, False)
    return None


def _token_step(token, after, rank=0):
    return _Step(token, after, rank, token.named or token.kind != WORD and not token.optional)


def _amounts(text, start):
    if start < len(text.words) and text.words[start].startswith(SIGN):
        return [(phrase, start) for phrase in _phrases(text, start + 1)]
    amounts = []
    for phrase in _phrases(text, start):
        price = _price(text, phrase)
        amounts.append((price, phrase.end) if price else (phrase, None))
    return amounts


def _signed(value, sign):
    if sign == 1:
        return value
    return ('-', value) if isinstance(value, str) else -value


def _number_steps(text, start, signs=(1,), first=None):
    steps = []
    for sign in signs:
        for phrase, currency in _amounts(text, start):
            spoken = range(start if first is None else first, phrase.end)
            absorbed = {index for index in spoken if index == currency or text.words[index] in ABSORBED}
            units = tuple(index for index in spoken if index == currency or index in absorbed and text.named[index])
            token = _Token(NUMBER, _signed(phrase.value, sign), phrase.optional and sign == 1,
                           any(text.named[index] for index in spoken if index not in absorbed), None)
            after = (phrase.end, UNIT, units) if units else (phrase.end, AFTER_NUMBER)
            steps.append(_token_step(token, after, len(steps)))
    return steps


def _steps(text, node, negations):
    position, reached = node[:2]
    if reached == UNIT:
        unit, *others = node[2]
        word = text.words[unit].removeprefix(SIGN)
        after = (position, UNIT, tuple(others)) if others else (position, AFTER_NUMBER)
        return [_token_step(_Token(WORD, word, False, text.named[unit], word), after)]
    word = text.words[position]
    if word in ('minus', DASH):
        subtracted = reached == AFTER_NUMBER and position not in text.ends
        signs = (1, -1) if subtracted or word == DASH else (-1,)
        steps = _number_steps(text, position + 1, signs, position)
    else:
        steps = _number_steps(text, position)
    kind, surface = NEGATION if negations[position] else WORD, 'number' if word == NUMERO else word
    return steps or [_token_step(_Token(kind, negations[position] or word, False, text.named[position], surface),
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
        counted = last[-1:].isdecimal() or last in MULTIPLIERS[language] or _number_word(last, language)
        belongs_before = match[3] and not (counted and (match[2] or written[-1:].isdecimal()))
        return f' {SIGN if belongs_before else ""}{CURRENCY[match[1]]} '

    def minutes(match, unit=''):
        return f'{int(match[1])}{unit}' + (f' {int(match[2])}' if int(match[2]) else '')

    def fraction(match):
        above, under = int(match[2]), int(match[3])
        if above >= under:
            return match[0]
        return format(int(match[1] or 0) + Decimal(above) / under, 'f')

    text = text.replace('ʼ', "'")
    text = re.sub(r'(?<=\d)(?=[¼-¾⅐-⅞↉])', ' ', text)
    text = VULGAR_FRACTION.sub(lambda match: unicodedata.normalize('NFKC', match[0]) + ' ', text).replace('⁄', '/')
    text = NUMERO_SIGN.sub(f' {NUMERO} ', text) if language == 'en' else text
    text = CLOCK_UHR.sub(lambda match: minutes(match, ' uhr'), text)
    text = CLOCK_AM_PM.sub(lambda match: f'{minutes(match)} {match[3]}m', text)
    text = AM_PM.sub(r'\1m', text)
    text = CLOCK_SPACED.sub(r'\1', CLOCK_HOUR_ZERO.sub(r'\1', text))
    text = CLOCK_MINUTE_ZERO.sub(r'\2', CLOCK_FULL_HOUR.sub(r'\1', text))
    text = RANGE_DASH.sub(f' {CLAUSE_END} ', text)
    text = SIGN_AFTER_CURRENCY.sub(r'\2\1', text)
    text = SPACED_DASH.sub(f' {DASH} ', MINUS_SIGN.sub(' minus ', text))
    text = THOUSANDS[language].sub(lambda match: re.sub(r'\D', '', match[0]), text)
    text = BARE_FRACTION.sub('0.', text)
    text = FRACTION.sub(fraction, text)
    text = CURRENCY_SIGN.sub(currency, text)
    return MARK.sub(mark, text)


def _token_words(written, language, priced):
    words, at = [], 0
    for match in TOKEN.finditer(written):
        if any(c.isnumeric() for c in match[0]):
            readable = READABLE.fullmatch(match[0])
            if not readable or readable[1].lower() not in (('',) if priced else ATTACHED[language]):
                words += [*spelled_words(written[at:match.start()], language), match[0].lower()]
                at = match.end()
    words += spelled_words(written[at:], language)
    return ['dollars' if word == 'dollar' else word for word in words]


def _read(text, language, listed, names_count, drop_fillers):
    words, named, ends, starts = [], [], set(), True
    for written in _marked(text, language).split():
        if written in (CLAUSE_END, SENTENCE_END):
            ends.add(len(words))
            starts = starts or written == SENTENCE_END
            continue
        bare = written.lstrip('\'‘')
        name = names_count and language == 'en' and not starts and bare[:1].isupper() and not PRONOUN_I.match(bare)
        heard = _token_words(written, language, bool(words) and words[-1].startswith(SIGN))
        kept = normalization.without_fillers(heard, language) if drop_fillers else heard
        if heard and not kept:
            continue
        for word in kept:
            words.append(word)
            named.append(name or word.removeprefix(SIGN) in listed)
        starts = False
    return _Text(words, named, ends, language)


def _stream(text, language, listed, names_count, drop_fillers=False):
    text = _read(text, language, listed, names_count, drop_fillers)
    negations = _negations(text.words, language)
    nodes, waiting = {}, [(0, START)]
    while waiting:
        node = waiting.pop()
        if node not in nodes and (node[1] == UNIT or node[0] < len(text.words)):
            nodes[node] = _steps(text, node, negations)
            waiting += [step.after for step in nodes[node]]
    order = {node: index for index, node in enumerate(sorted(nodes))}
    return [[step._replace(after=order.get(step.after, len(order))) for step in nodes[node]] for node in order] + [[]]


def _joins(token):
    return token.kind == WORD and not token.named and token.surface.isalpha()


def _same_letters(reference, hypothesis, before, after):
    a, b = before.token.surface, after.token.surface
    i, j = before.after, after.after
    if a != b and not (_joins(before.token) and _joins(after.token)):
        return None
    while a != b:
        if b.startswith(a):
            step = next((step for step in reference[i] if _joins(step.token)), None)
            if not step:
                return None
            a, i = a + step.token.surface, step.after
        elif a.startswith(b):
            step = next((step for step in hypothesis[j] if _joins(step.token)), None)
            if not step:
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


def changes(reference, hypothesis, language, listed, drop_fillers=False):
    if 'dollar' in listed:
        listed = {*listed, 'dollars'}
    rows = _align(_stream(reference, language, listed, True, drop_fillers),
                  _stream(hypothesis, language, listed, False, drop_fillers))

    def where(counts):
        return {number for number, row in enumerate(rows) if any(counts(token) for token in row)}

    return Changes(negations=where(lambda token: token.kind == NEGATION),
                   numbers=where(lambda token: token.kind == NUMBER and not token.optional),
                   names=where(lambda token: token.named))
