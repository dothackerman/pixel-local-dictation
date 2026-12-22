#!/usr/bin/env python3
DESCRIPTION = 'Formatting-only token boundaries have zero cost. Other edits cost one word; number, listed-term and other counts partition that same alignment. Meaning-changing errors (negation, number value, name) are counted beside them.'
import csv
import re
from collections import Counter
from decimal import Decimal
from difflib import SequenceMatcher
from itertools import zip_longest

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
                                      'weder', 'keinerlei', 'keineswegs')},
           **dict.fromkeys(('kein', 'keine', 'keinen', 'keinem', 'keiner', 'keines'), 'kein'),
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
NUMBER_WORDS = {'en': {'zero': '0', 'one': '1'}, 'de': {'null': '0', 'eins': '1'}}
MULTIPLIERS = {'en': {'hundred': 100, 'thousand': 1000, 'million': 1000000},
               'de': {'hundert': 100, 'tausend': 1000, 'million': 1000000, 'millionen': 1000000}}


def normalise(text, language):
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
    words = [protected.get(word, word) for word in normalization.normalise(text, language)]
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


def _numbers(words, language):
    values, skip = [], False
    for index, word in enumerate(words):
        following = words[index + 1] if index + 1 < len(words) else ''
        number = NUMBER_WORDS[language].get(word, word)
        multiplier = MULTIPLIERS[language].get(word)
        if skip:
            values.append(None); skip = False
        elif re.fullmatch(r'\d+(\.\d+)?', number):
            skip = following in MULTIPLIERS[language]
            amount = Decimal(number) * MULTIPLIERS[language].get(following, 1)
            values.append(format(amount.normalize(), 'f'))
        else:
            values.append(str(multiplier) if multiplier else None)
    return values


def _changed_rows(lost, added):
    matcher = SequenceMatcher(None, [item[0] for item in lost], [item[0] for item in added], autojunk=False)
    matched_lost, matched_added = set(), set()
    for a, b, size in matcher.get_matching_blocks():
        matched_lost.update(range(a, a + size))
        matched_added.update(range(b, b + size))
    lost = [item for index, item in enumerate(lost) if index not in matched_lost]
    added = [item for index, item in enumerate(added) if index not in matched_added]
    rows = set()
    for before, after in zip_longest(lost, added):
        if (before and after) or not (before or after)[2]:
            rows.add((before or after)[1])
    return rows


def _value_changes(alignment, reference_values, hypothesis_values, optional=(frozenset(), frozenset())):
    changed, lost, added, i, j = set(), [], [], 0, 0
    for number, row in enumerate([*alignment, {'operation': 'equal', 'reference': [], 'hypothesis': []}]):
        end_i, end_j = i + len(row['reference']), j + len(row['hypothesis'])
        if row['operation'] == 'equal':
            changed |= _changed_rows(lost, added)
            lost, added = [], []
        else:
            for items, values, start, end, side in ((lost, reference_values, i, end_i, 0),
                                                   (added, hypothesis_values, j, end_j, 1)):
                items += [(values[k], number, k in optional[side]) for k in range(start, end) if values[k] is not None]
        i, j = end_i, end_j
    return changed


def _capitalised_mid_sentence(text, words):
    spelled, starts = [], True
    for token in text.split():
        bare = token.lstrip(OPENING)
        name = not starts and bare[:1].isupper() and not PRONOUN_I.match(bare)
        spelled += [(word, name) for word in normalise(token, 'en')]
        starts = bool(SENTENCE_END.search(token)) and bare.lower() not in TITLES
    matcher = SequenceMatcher(None, [word for word, _ in spelled], words, autojunk=False)
    return {b + k for a, b, size in matcher.get_matching_blocks() for k in range(size) if spelled[a + k][1]}


def _name_rows(alignment, listed, capitalised):
    rows, i = set(), 0
    for number, row in enumerate(alignment):
        end = i + len(row['reference'])
        if row['operation'] != 'equal' and (any(word in listed for word in row['reference'] + row['hypothesis'])
                                            or not capitalised.isdisjoint(range(i, end))):
            rows.add(number)
        i = end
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
    ones = tuple(frozenset(k for k, word in enumerate(words) if word in ('one', 'eins')
                           and words[k + 1:k + 2] != ['million']) for words in (r, h))
    changes = {'negation_errors': _value_changes(alignment, _negations(r, language), _negations(h, language)),
               'number_errors': _value_changes(alignment, _numbers(r, language), _numbers(h, language), ones),
               'name_errors': _name_rows(alignment, listed,
                                         _capitalised_mid_sentence(reference, r) if language == 'en' else set())}
    for field, rows in changes.items():
        result[field] = len(rows)
    result['meaning_changing_errors'] = len(set().union(*changes.values()))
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
          'meaning_changing_errors', 'negation_errors', 'number_errors', 'name_errors')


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


def accuracy_guard(report, control, references, dictionary=(), *, max_word_rise, clip_references=None):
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
                rows = accuracy_guard(report, control, refs, terms, max_word_rise=args.max_word_rise,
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
