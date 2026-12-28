#!/usr/bin/env python3
DESCRIPTION = 'Formatting-only token boundaries have zero cost. Other edits cost one word; number, listed-term and other counts partition that same alignment. Meaning-changing errors (negation, number value, name) come from a second alignment, of whole number phrases, negations and words.'
NUMBERS_HELP = 'Which number forms count as equal, and which changes are overcounted or missed: score.py numbers'
import csv
import math
from collections import Counter

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import meaning, number_forms
from accuracy_score.normalization import transcript_words
from stop_wait_sweep import variant as variant_mod

REVISION = 'dictionary-words-v3'

STOP_WORDS = frozenset(('and', 'und', 'frau', 'herr', 'mrs', 'mr', 'station', 'chip', 'bahnhof'))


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
        words = transcript_words(entry, language)
        listed.update(word for word in words if not any(c.isdigit() for c in word))
        if words and not any(c.isdigit() for c in ''.join(words)):
            listed.add(''.join(words))
    return listed


def score_text(reference, hypothesis, language, dictionary=()):
    r, h = transcript_words(reference, language), transcript_words(hypothesis, language)
    alignment = align(r, h)
    listed = _listed_words(dictionary, language)
    strict = listed - STOP_WORDS
    result = dict(revision=REVISION, errors=0, words=len(r), listed_errors=0,
                  number_format_errors=0, other_errors=0,
                  dictionary_insertions=0, dictionary_substitutions=0,
                  strict_listed_errors=0, strict_dictionary_insertions=0,
                  strict_dictionary_substitutions=0, alignment=alignment)
    changes = meaning.changes(reference, hypothesis, language, listed)
    result.update(negation_errors=len(changes.negations), number_value_errors=len(changes.numbers),
                  name_errors=len(changes.names), meaning_changing_errors=len(set().union(*changes)))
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
            raise ValueError('invalid clip row: ' + key)
        result[key] = row['text']
    if set(result) != set(references):
        raise ValueError('incomplete clip coverage')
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


GUARD_COUNTS = ('errors', 'meaning_changing_errors', 'listed_errors')


def guard_totals(report, control, references, dictionary=(), *, clip_references=None):
    dictionary = tuple(dictionary)
    clip_references = clip_references or {}
    if not clip_references and (report.get('guard') or control.get('guard')):
        raise ValueError('report has public clips: clip references required')
    runs, controls = _runs(report, references), _runs(control, references)
    if set(runs) != set(controls):
        raise ValueError('control take/feed coverage differs')
    if {feed for _, feed in runs} != set(variant_mod.FEEDS):
        raise ValueError('incomplete feed coverage')
    clips = _clips(report, clip_references) if clip_references else {}
    control_clips = _clips(control, clip_references) if clip_references else {}

    def count(language, reference, text, control_text):
        counts = Counter()
        for prefix, hypothesis in (('', text), ('control_', control_text)):
            scored = score_text(reference, hypothesis, language, dictionary)
            for field in GUARD_COUNTS:
                counts[prefix + field] += scored[field]
        return language, counts

    takes = {key: count(*references[key[0]], text, controls[key]) for key, text in runs.items()}
    public = [count(*clip_references[key], text, control_clips[key]) for key, text in clips.items()]
    totals = {}
    for feed in sorted({feed for _, feed in runs}):
        for language, counts in [*(value for key, value in takes.items() if key[1] == feed), *public]:
            totals.setdefault((language, feed), Counter()).update(counts)
    return totals


def _worse(counts, max_word_rise):
    meaning_worse = counts['meaning_changing_errors'] > counts['control_meaning_changing_errors']
    words_worse = counts['errors'] * 100 > counts['control_errors'] * (100 + max_word_rise)
    return meaning_worse, words_worse


def guard_rows(totals, max_word_rise):
    margin(max_word_rise)
    verdicts = {}
    for (language, feed), counts in sorted(totals.items()):
        meaning_worse, words_worse = _worse(counts, max_word_rise)
        reason = (f"feed {feed}: meaning-changing errors {counts['meaning_changing_errors']} "
                  f"vs {counts['control_meaning_changing_errors']}{' (worse)' if meaning_worse else ''}, "
                  f"word errors {counts['errors']} vs {counts['control_errors']}"
                  f"{f' (more than {max_word_rise:g}% worse)' if words_worse else ''}")
        row = verdicts.setdefault(language, dict(language=language, admissible='yes', reason=[]))
        row['reason'].append(reason)
        if meaning_worse or words_worse:
            row['admissible'] = 'no'
    return [dict(row, reason='; '.join(row['reason'])) for row in verdicts.values()]


def near_miss(totals, max_word_rise):
    failing = []
    for (language, feed), counts in sorted(totals.items()):
        worse = _worse(counts, max_word_rise)
        for field, failed in zip(('meaning_changing_errors', 'errors'), worse):
            if not failed:
                continue
            control = [found['control_' + field] for (other, _), found in totals.items() if other == language]
            if counts[field] - counts['control_' + field] > max(control) - min(control):
                return []
            failing.append(dict(language=language, feed=feed, count=field, errors=counts[field],
                                control=counts['control_' + field], control_spread=max(control) - min(control)))
    return failing


def accuracy_guard_verdict(report, control, references, dictionary=(), *, max_word_rise, clip_references=None):
    margin(max_word_rise)
    totals = guard_totals(report, control, references, dictionary, clip_references=clip_references)
    return guard_rows(totals, max_word_rise)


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


def margin(written):
    value = float(written)
    if not (math.isfinite(value) and value >= 0):
        raise ValueError('margin must be a finite number of zero or more')
    return value


def clip_table(path):
    with open(path, newline='', encoding='utf-8') as source:
        return {row['id']: (row['lang'], row['reference']) for row in csv.DictReader(source, delimiter='\t')}


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=NUMBERS_HELP)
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
    commands.add_parser('numbers', help='Say which number forms the scorer reads, and its known limits')
    verdict = commands.add_parser('verdict', help='Accuracy guard: a run against a control; one CSV row per language',
                                  epilog=NUMBERS_HELP)
    verdict.add_argument('report')
    verdict.add_argument('control')
    verdict.add_argument('references', help='JSON mapping take filenames to [language, reference text]')
    verdict.add_argument('output')
    verdict.add_argument('--corpus', action='store_true', help='references argument is the scripted corpus directory')
    verdict.add_argument('--clips', help='refs.tsv of the public clips in the reports')
    verdict.add_argument('--dictionary')
    verdict.add_argument('--max-word-rise', type=margin, required=True,
                         help='allowed relative rise in word errors, percent, zero or more')
    dictionary = commands.add_parser('dictionary', help='Prepare plain bilingual dictionary entries')
    dictionary.add_argument('terms')
    dictionary.add_argument('output')
    dictionary.add_argument('--names', help='One full personal name per line; components become separate entries')
    args = parser.parse_args()
    if args.command == 'numbers':
        print(number_forms.text())
    elif args.command == 'dictionary':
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
