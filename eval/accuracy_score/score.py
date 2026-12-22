#!/usr/bin/env python3
DESCRIPTION = 'Formatting-only token boundaries have zero cost. Other edits cost one word; number, listed-term and other counts partition that same alignment. Meaning-changing errors (negation, number value, name) are counted beside them.'
import csv
import re
from collections import Counter
from decimal import Decimal
from difflib import SequenceMatcher
from itertools import product
from typing import NamedTuple

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import normalization
from stop_wait_sweep import variant as variant_mod

REVISION = 'dictionary-words-v3'

STOP_WORDS = frozenset(('and', 'und', 'frau', 'herr', 'mrs', 'mr', 'station', 'chip', 'bahnhof'))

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
CURRENCIES = ('franken', 'pounds', 'euros')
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


class _Value(NamedTuple):
    value: object
    at: object
    optional: bool = False


def normalise(text, language, fold_numbers=True):
    protected = {}

    def decimal(match):
        if re.match(r'\s*(?:uhr\b|[ap]\.?\s?m\b)', text[match.end():], re.I):
            return match[0]
        key = 'zzdecimal' + 'z' * len(protected) + 'q'
        protected[key] = format(Decimal(match[0].replace(',', '.')).normalize(), 'f')
        return key

    text = re.sub(r'(?<=[^\W\d_])(?=\d)', ' ', text)
    text = re.sub(r'(?<=\d)[\u2019\x27](?=\d)', '', text)
    text = re.sub(r'(\b\d+[.,]\d+)(?=[^\W\d_])', r'\1 ', text)
    text = re.sub(r'\b\d+[.,]\d+\b', decimal, text)
    text = re.sub(r'([£€])\s*(zzdecimalz*q)', lambda m: m[2] + ' ' + normalization.CURRENCY[m[1]], text)
    words = [protected.get(word, word) for word in normalization.normalise(text, language, fold_numbers)]
    if not fold_numbers:
        return words
    result, i = [], 0
    while i < len(words):
        if (i + 2 < len(words) and words[i].isdigit()
                and words[i + 1] in ('franken', 'pounds', 'euros')
                and words[i + 2].isdigit() and 0 <= int(words[i + 2]) < 100):
            result.extend((format(Decimal(words[i] + '.' + words[i + 2].zfill(2)).normalize(), 'f'), words[i + 1]))
            i += 3
        else:
            result.append(words[i])
            i += 1
    return result


def _equal_span(reference, hypothesis, i, j):
    if i == len(reference) or j == len(hypothesis):
        return None
    a, b = reference[i], hypothesis[j]
    if a != b and any(c.isdigit() for c in a + b):
        return None
    end_i, end_j = i + 1, j + 1
    while a != b:
        if len(a) < len(b) and b.startswith(a) and end_i < len(reference):
            if any(c.isdigit() for c in reference[end_i]):
                return None
            a += reference[end_i]; end_i += 1
        elif len(b) < len(a) and a.startswith(b) and end_j < len(hypothesis):
            if any(c.isdigit() for c in hypothesis[end_j]):
                return None
            b += hypothesis[end_j]; end_j += 1
        else:
            return None
    return end_i, end_j


def align(reference, hypothesis):
    n, m = len(reference), len(hypothesis)
    costs = [[0] * (m + 1) for _ in range(n + 1)]
    steps = {}
    for i in range(n, -1, -1):
        for j in range(m, -1, -1):
            if i == n and j == m:
                continue
            choices = []
            equal = _equal_span(reference, hypothesis, i, j)
            if equal:
                a, b = equal
                choices.append((costs[a][b], 'equal', a, b))
            if i < n and j < m:
                choices.append((1 + costs[i + 1][j + 1], 'substitution', i + 1, j + 1))
            if i < n:
                choices.append((1 + costs[i + 1][j], 'deletion', i + 1, j))
            if j < m:
                choices.append((1 + costs[i][j + 1], 'insertion', i, j + 1))
            best = min(choices, key=lambda item: item[0])
            costs[i][j], operation, a, b = best
            steps[i, j] = operation, a, b
    result, i, j = [], 0, 0
    while i < n or j < m:
        operation, a, b = steps[i, j]
        result.append({'operation': operation, 'reference': reference[i:a], 'hypothesis': hypothesis[j:b]})
        i, j = a, b
    return result


def _listed_words(dictionary, language):
    listed = set()
    for entry in dictionary:
        words = normalise(entry, language)
        listed.update(word for word in words if not any(c.isdigit() for c in word))
        if words and not any(c.isdigit() for c in ''.join(words)):
            listed.add(''.join(words))
    return listed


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
        elif end > start and _half(words, end, language):
            current = Decimal(largest) / 2 if current is None else current + Decimal('0.5')
            end, below = _half(words, end, language), None
            continue
        elif word == CONNECTORS[language] and end > start and end not in parted and _connects(words, end, language):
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
            elif below and number[0] < below and not (language == 'de' and number[1]):
                current = (current or 0) + number[0]
            else:
                break
            below = None
        end += 1
    if end == start:
        return None
    first = _number_word(words[start], language)
    return _Value(total + (current or 0), (start, end), end - start == 1 and bool(first) and first[1])


def _numbers(words, language, parted):
    values, start = [], 0
    while start < len(words):
        phrase = _phrase(words, start, language, parted)
        if not phrase:
            start += 1
            continue
        values.append(phrase)
        start = phrase.at[1]
    return _signed(words, _prices(words, values))


def _signed(words, values):
    result = []
    for value in values:
        start, end = value.at
        subtracted = result and result[-1].at[1] == start - 1
        if start and words[start - 1] == 'minus' and not subtracted:
            value = _Value(-value.value, (start - 1, end))
        result.append(value)
    return result


def _prices(words, values):
    result = []
    for value in values:
        before = result[-1] if result else None
        if (before and before.at[1] + 1 == value.at[0] and words[before.at[1]] in CURRENCIES
                and before.value == int(before.value) and value.value in range(100) and not value.optional):
            result[-1] = _Value(before.value + value.value / 100, (before.at[0], value.at[1]))
        else:
            result.append(value)
    return result


def _positions(spelled, words):
    positions = []
    for _, i1, i2, j1, j2 in SequenceMatcher(None, spelled, words, autojunk=False).get_opcodes():
        positions += [min(j1 + k, max(j2 - 1, j1), len(words) - 1) for k in range(i2 - i1)]
    return positions


def _number_readings(text, words, language):
    grouped = THOUSANDS[language].sub(lambda match: re.sub(r'\D', '', match[0]), MINUS_SIGN.sub(' minus ', text))
    spelled = normalise(grouped, language, fold_numbers=False)
    positions = _positions(spelled, words)
    ambiguous = _ambiguous_connectors(spelled, language)
    for choices in product((False, True), repeat=len(ambiguous)):
        parted = {index for index, part in zip(ambiguous, choices) if part}
        yield [value._replace(at=(positions[value.at[0]], positions[value.at[1] - 1] + 1))
               for value in _numbers(spelled, language, parted) if words]


def _pairs(reference, hypothesis):
    n, m = len(reference), len(hypothesis)
    costs, steps = [[0] * (m + 1) for _ in range(n + 1)], {}
    for i in range(n, -1, -1):
        for j in range(m, -1, -1):
            choices = []
            if i < n and j < m:
                choices.append((costs[i + 1][j + 1] + (reference[i].value != hypothesis[j].value), i + 1, j + 1))
            if i < n:
                choices.append((costs[i + 1][j] + (not reference[i].optional), i + 1, j))
            if j < m:
                choices.append((costs[i][j + 1] + (not hypothesis[j].optional), i, j + 1))
            if choices:
                costs[i][j], *steps[i, j] = min(choices, key=lambda choice: choice[0])
    i, j = 0, 0
    while i < n or j < m:
        a, b = steps[i, j]
        yield reference[i] if a > i else None, hypothesis[j] if b > j else None
        i, j = a, b


def _differs(before, after):
    if before and after:
        return before.value != after.value
    return not (before or after).optional


def _negation_rows(alignment, reference_values, hypothesis_values):
    rows, lost, added, i, j = set(), [], [], 0, 0
    for number, row in enumerate([*alignment, {'operation': 'equal', 'reference': [], 'hypothesis': []}]):
        end_i, end_j = i + len(row['reference']), j + len(row['hypothesis'])
        if row['operation'] == 'equal':
            rows.update((before or after).at for before, after in _pairs(lost, added) if _differs(before, after))
            lost, added = [], []
        else:
            lost += [_Value(value, number) for value in reference_values[i:end_i] if value]
            added += [_Value(value, number) for value in hypothesis_values[j:end_j] if value]
        i, j = end_i, end_j
    return rows


def _agreeing_readings(reference_readings, hypothesis_readings):
    return min(product(reference_readings, hypothesis_readings),
               key=lambda readings: sum(_differs(*pair) for pair in _pairs(*readings)))


def _number_changes(alignment, reference_numbers, hypothesis_numbers):
    owners = [[number for number, row in enumerate(alignment) for _ in row[side]]
              for side in ('reference', 'hypothesis')]
    rows, respelled = [], (set(), set())
    for pair in _pairs(reference_numbers, hypothesis_numbers):
        if _differs(*pair):
            candidates = [owners[side][k] for side, value in enumerate(pair) if value for k in range(*value.at)]
            rows.append(next((n for n in candidates if alignment[n]['operation'] != 'equal'), candidates[0]))
        elif all(pair):
            for positions, value in zip(respelled, pair):
                positions.update(range(*value.at))
    return rows, respelled


def _capitalised_mid_sentence(text, words):
    spelled, starts = [], True
    for token in text.split():
        bare = token.lstrip(OPENING)
        name = not starts and bare[:1].isupper() and not PRONOUN_I.match(bare)
        spelled += [(word, name) for word in normalise(token, 'en')]
        starts = bool(SENTENCE_END.search(token)) and bare.lower() not in TITLES
    matcher = SequenceMatcher(None, [word for word, _ in spelled], words, autojunk=False)
    return {b + k for a, b, size in matcher.get_matching_blocks() for k in range(size) if spelled[a + k][1]}


def _name_rows(alignment, listed, capitalised, respelled):
    rows, i, j = set(), 0, 0
    for number, row in enumerate(alignment):
        end_i, end_j = i + len(row['reference']), j + len(row['hypothesis'])
        same_number = respelled[0].issuperset(range(i, end_i)) and respelled[1].issuperset(range(j, end_j))
        if row['operation'] != 'equal' and not same_number and (
                any(word in listed for word in row['reference'] + row['hypothesis'])
                or not capitalised.isdisjoint(range(i, end_i))):
            rows.add(number)
        i, j = end_i, end_j
    return rows


def score_text(reference, hypothesis, language, dictionary=()):
    r, h = normalise(reference, language), normalise(hypothesis, language)
    alignment = align(r, h)
    listed = _listed_words(dictionary, language)
    strict = listed - STOP_WORDS
    result = dict(revision=REVISION, errors=0, words=len(r), listed_errors=0,
                  number_format_errors=0, other_errors=0,
                  dictionary_insertions=0, dictionary_substitutions=0,
                  strict_listed_errors=0, strict_dictionary_insertions=0,
                  strict_dictionary_substitutions=0, alignment=alignment)
    number_rows, respelled = _number_changes(alignment, *_agreeing_readings(
        _number_readings(reference, r, language), _number_readings(hypothesis, h, language)))
    negation_rows = _negation_rows(alignment, _negations(r, language), _negations(h, language))
    name_rows = _name_rows(alignment, listed,
                           _capitalised_mid_sentence(reference, r) if language == 'en' else set(), respelled)
    result.update(negation_errors=len(negation_rows), number_value_errors=len(number_rows), name_errors=len(name_rows),
                  meaning_changing_errors=len(negation_rows.union(number_rows, name_rows)))
    for row in alignment:
        operation = row['operation']
        if operation == 'equal':
            continue
        before, after = row['reference'], row['hypothesis']
        result['errors'] += 1
        attributed = before or after
        if any(word in listed for word in attributed):
            category = 'listed_errors'
        elif any(c.isdigit() for word in attributed for c in word):
            category = 'number_format_errors'
        else:
            category = 'other_errors'
        row['category'] = category
        result[category] += 1
        row['strict_listed'] = any(word in strict for word in attributed)
        result['strict_listed_errors'] += row['strict_listed']
        for words, prefix in ((listed, ''), (strict, 'strict_')):
            if any(word in words for word in after):
                if operation == 'insertion':
                    result[prefix + 'dictionary_insertions'] += 1
                elif operation == 'substitution':
                    result[prefix + 'dictionary_substitutions'] += 1
    return result


def score_guard(reference, hypothesis, control, language, dictionary=()):
    dictionary = tuple(dictionary)
    result = score_text(reference, hypothesis, language, dictionary)
    baseline = score_text(reference, control, language, dictionary)
    listed = _listed_words(dictionary, language)

    def occurrences(scored, words):
        found = Counter()
        position = 0
        for row in scored['alignment']:
            end = position + len(row['reference'])
            if row['operation'] in ('insertion', 'substitution'):
                for word in row['hypothesis']:
                    if word in words:
                        found[position, end, word] += 1
            position = end
        return found

    for prefix, words in (('', listed), ('strict_', listed - STOP_WORDS)):
        introduced = occurrences(result, words) - occurrences(baseline, words)
        result[prefix + 'introduced_dictionary_false_accepts'] = sum(introduced.values())
    return result


COUNTS = ('errors', 'words', 'listed_errors', 'number_format_errors', 'other_errors',
          'dictionary_insertions', 'dictionary_substitutions',
          'strict_listed_errors', 'strict_dictionary_insertions', 'strict_dictionary_substitutions',
          'meaning_changing_errors', 'negation_errors', 'number_value_errors', 'name_errors')


def _digest(value):
    import hashlib
    import json
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _runs(report, references):
    rows = {}
    for take in report['takes']:
        name = take['file']
        if name not in references:
            raise ValueError('unknown take: ' + name)
        runs = [dict(take, feed=take.get('feed', 640)), *take.get('jitter', [])]
        for run in runs:
            key = name, run['feed']
            if key in rows:
                raise ValueError('duplicate take/feed')
            if not isinstance(run.get('text'), str):
                raise ValueError('missing hypothesis')
            rows[key] = run['text']
    feeds = {feed for _, feed in rows}
    if not feeds or set(rows) != {(name, feed) for name in references for feed in feeds}:
        raise ValueError('incomplete take/feed coverage')
    return rows


def same_pipeline(left, right, dictionary_twin=False):
    try:
        a, b = variant_mod.validate(left), variant_mod.validate(right)
    except (variant_mod.VariantError, TypeError):
        return False
    for v in (a, b):
        v.pop("name"); v.pop("description")
    if dictionary_twin:
        if b["hotwords"]["file"]:
            return False
        a.pop("hotwords"); b.pop("hotwords")
    return a == b


def add_counts(row, scored):
    for field in COUNTS:
        row[field] += scored[field]


def score_report(report, references, dictionary=(), *, run_id, control=None, control_run_id=None):
    if not run_id:
        raise ValueError('run identity is required')
    candidate = bool(report.get('variant', {}).get('hotwords', {}).get('file'))
    runs = _runs(report, references)
    if candidate:
        if control is None or not control_run_id:
            raise ValueError('dictionary run requires an identified no-dictionary control')
        if not same_pipeline(report.get('variant'), control.get('variant'), dictionary_twin=True):
            raise ValueError('control must use the same pipeline without dictionary')
        if set(_runs(control, references)) != set(runs):
            raise ValueError('control take/feed coverage differs')
    dictionary = tuple(dictionary)
    common = dict(revision=REVISION, run_id=run_id, report_sha256=_digest(report),
                  references_sha256=_digest(references), dictionary_sha256=_digest(dictionary),
                  control_run_id=control_run_id or '', control_sha256=_digest(control) if control else '')
    totals = {}
    for (name, feed), text in runs.items():
        language, reference = references[name]
        scored = score_text(reference, text, language, dictionary)
        row = totals.setdefault((language, feed), dict(common, language=language, feed=feed, takes=0,
                                                       **dict.fromkeys(COUNTS, 0)))
        row['takes'] += 1
        add_counts(row, scored)
    return [totals[key] for key in sorted(totals)]


def scripted_references(root):
    import json
    root = Path(root)
    takes = json.loads((root / 'takes.json').read_text(encoding='utf-8'))
    baseline = json.loads((root / 'references/baseline-v1.json').read_text(encoding='utf-8'))
    if baseline.get('schema_version') != 1:
        raise ValueError('unsupported baseline reference schema')
    result = {}
    for name, script in takes.items():
        if script in baseline['references']:
            result[name] = tuple(baseline['references'][script])
        else:
            result[name] = (script[:2], (root / 'scripts' / (script + '.txt')).read_text(encoding='utf-8').strip())
    return result


def _clips(report, references):
    result = {}
    for row in report.get('guard', []):
        key = row['id']
        if key in result or key not in references or row['lang'] != references[key][0] or not isinstance(row.get('text'), str):
            raise ValueError('invalid guard row: ' + key)
        result[key] = row['text']
    if set(result) != set(references):
        raise ValueError('incomplete guard coverage')
    return result


def score_guard_report(report, references, dictionary=(), control=None):
    hypotheses = _clips(report, references)
    if control is not None and (not report.get('variant', {}).get('hotwords', {}).get('file')
                                or not same_pipeline(report.get('variant'), control.get('variant'), dictionary_twin=True)):
        raise ValueError('control must use the same pipeline without dictionary')
    controls = _clips(control, references) if control is not None else None
    totals = {}
    for key, (language, reference) in references.items():
        scored = score_text(reference, hypotheses[key], language, dictionary)
        row = totals.setdefault(language, dict(language=language, clips=0, **dict.fromkeys(COUNTS, 0)))
        row['clips'] += 1
        add_counts(row, scored)
        if controls is not None:
            comparison = score_guard(reference, hypotheses[key], controls[key], language, dictionary)
            for field in ('introduced_dictionary_false_accepts', 'strict_introduced_dictionary_false_accepts'):
                row[field] = row.get(field, 0) + comparison[field]
    return [totals[key] for key in sorted(totals)]


def accuracy_guard_verdict(report, control, references, dictionary=(), *, max_word_rise, clip_references=None):
    dictionary = tuple(dictionary)
    clip_references = clip_references or {}
    if not clip_references and (report.get('guard') or control.get('guard')):
        raise ValueError('report has public clips: clip references required')
    runs, controls = _runs(report, references), _runs(control, references)
    if set(runs) != set(controls):
        raise ValueError('control take/feed coverage differs')
    clips = _clips(report, clip_references) if clip_references else {}
    control_clips = _clips(control, clip_references) if clip_references else {}

    def count(language, reference, text, control_text):
        counts = Counter()
        for prefix, hypothesis in (('', text), ('control_', control_text)):
            scored = score_text(reference, hypothesis, language, dictionary)
            for field in ('errors', 'meaning_changing_errors'):
                counts[prefix + field] += scored[field]
        return language, counts

    takes = {key: count(*references[key[0]], text, controls[key]) for key, text in runs.items()}
    public = [count(*clip_references[key], text, control_clips[key]) for key, text in clips.items()]
    totals = {}
    for feed in sorted({feed for _, feed in runs}):
        for language, counts in [*(value for key, value in takes.items() if key[1] == feed), *public]:
            totals.setdefault((language, feed), Counter()).update(counts)
    verdicts = {}
    for (language, feed), counts in sorted(totals.items()):
        meaning_worse = counts['meaning_changing_errors'] > counts['control_meaning_changing_errors']
        words_worse = counts['errors'] * 100 > counts['control_errors'] * (100 + max_word_rise)
        reason = (f"feed {feed}: meaning-changing errors {counts['meaning_changing_errors']} "
                  f"vs {counts['control_meaning_changing_errors']}{' (worse)' if meaning_worse else ''}, "
                  f"word errors {counts['errors']} vs {counts['control_errors']}"
                  f"{f' (more than {max_word_rise:g}% worse)' if words_worse else ''}")
        row = verdicts.setdefault(language, dict(language=language, admissible='yes', reason=[]))
        row['reason'].append(reason)
        if meaning_worse or words_worse:
            row['admissible'] = 'no'
    return [dict(row, reason='; '.join(row['reason'])) for row in verdicts.values()]


def prepare_dictionary(terms, *, names=()):
    result = []
    for term in [*terms, *(part for name in names for part in name.split())]:
        term = ' '.join(word for word in term.split() if not any(c.isdigit() for c in word))
        if not term or not any(c.isalpha() for c in term):
            continue
        for form in (term, term.replace('ß', 'ss')):
            if form not in result:
                result.append(form)
    return result


def clip_table(path):
    with open(path, newline='', encoding='utf-8') as source:
        return {row['id']: (row['lang'], row['reference']) for row in csv.DictReader(source, delimiter='\t')}


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=DESCRIPTION)
    commands = parser.add_subparsers(dest='command', required=True)
    scoring = commands.add_parser('report', help='Score a pipeline report; write one CSV row per language/feed')
    scoring.add_argument('report')
    scoring.add_argument('references', help='JSON mapping take filenames to [language, reference text]')
    scoring.add_argument('output')
    scoring.add_argument('--corpus', action='store_true', help='references argument is the scripted corpus directory')
    scoring.add_argument('--dictionary')
    scoring.add_argument('--run-id', required=True)
    scoring.add_argument('--control')
    scoring.add_argument('--control-run-id')
    guard = commands.add_parser('guard', help='Score public clips against refs.tsv')
    guard.add_argument('report')
    guard.add_argument('references')
    guard.add_argument('output')
    guard.add_argument('--dictionary')
    guard.add_argument('--control')
    verdict = commands.add_parser('verdict', help='Accuracy guard: a run against a control; one CSV row per language')
    verdict.add_argument('report')
    verdict.add_argument('control')
    verdict.add_argument('references', help='JSON mapping take filenames to [language, reference text]')
    verdict.add_argument('output')
    verdict.add_argument('--corpus', action='store_true', help='references argument is the scripted corpus directory')
    verdict.add_argument('--clips', help='refs.tsv of the public clips in the reports')
    verdict.add_argument('--dictionary')
    verdict.add_argument('--max-word-rise', type=float, required=True,
                         help='allowed relative rise in word errors, percent')
    dictionary = commands.add_parser('dictionary', help='Prepare plain bilingual dictionary entries')
    dictionary.add_argument('terms')
    dictionary.add_argument('output')
    dictionary.add_argument('--names', help='One full personal name per line; components become separate entries')
    args = parser.parse_args()
    if args.command == 'dictionary':
        entries = prepare_dictionary(Path(args.terms).read_text().splitlines(),
                                     names=Path(args.names).read_text().splitlines() if args.names else ())
        Path(args.output).write_text('\n'.join(entries) + '\n')
    else:
        report = json.loads(Path(args.report).read_text())
        terms = Path(args.dictionary).read_text().splitlines() if args.dictionary else ()
        control = json.loads(Path(args.control).read_text()) if args.control else None
        if args.command == 'guard':
            rows = score_guard_report(report, clip_table(args.references), terms, control)
        else:
            refs = scripted_references(args.references) if args.corpus else json.loads(Path(args.references).read_text())
            if args.command == 'verdict':
                rows = accuracy_guard_verdict(report, control, refs, terms, max_word_rise=args.max_word_rise,
                                      clip_references=clip_table(args.clips) if args.clips else None)
            else:
                rows = score_report(report, refs, terms, run_id=args.run_id, control=control,
                                    control_run_id=args.control_run_id)
        with open(args.output, 'w', newline='') as destination:
            writer = csv.DictWriter(destination, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, csv.Error):
        raise SystemExit('Scoring failed: invalid or inaccessible input.') from None
