#!/usr/bin/env python3
import argparse
import copy
import csv
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from stop_wait_sweep import stop_wait
from stop_wait_sweep import variant as variant_mod
from stop_wait_sweep.variant import FEEDS

REPOSITORY = Path(__file__).resolve().parents[2]
CONTROL = REPOSITORY / 'app/src/test/golden/manifest/candidate_a.json'
COMPARED = ('errors', 'meaning_changing_errors', 'listed_errors')
DESCRIPTION = ('Stop-wait sweep on the laptop: a grid of minimum chunk length, beam width, encoder quantisation and\n'
               'threads, with and without the dictionary, each scored by the accuracy guard against Candidate A on\n'
               'the same audio, with an estimated Stop wait. Writes runs/, results.json, ranking.csv and comment.md\n'
               'into a corpus folder; no transcript text in the last three. Needs sherpa-onnx: run it with\n'
               'models/venv/bin/python. Thresholds have no default; @FILE reads arguments, one per line.')
EXIT_STATUS = 'Exit status: 0 the files are written; 1 a needed input is missing or invalid; 2 wrong usage.'


def configuration(control, model, paths, dictionary, min_chunk, threads):
    v = copy.deepcopy(control)
    decoding = 'greedy' if not paths else f'beam{paths}'
    v['name'] = f"{model}-{decoding}-{'dict' if dictionary else 'nodict'}-chunk{min_chunk:g}-t{threads}"
    v['description'] = 'stop-wait sweep'
    v['model'], v['threads'] = model, threads
    v['decoding']['method'] = 'modified_beam_search' if paths else 'greedy_search'
    v['decoding']['max_active_paths'] = paths or 4
    v['cutting']['min_chunk_s'] = float(min_chunk)
    if not dictionary:
        v['hotwords'] = dict(variant_mod.DEFAULT['hotwords'])
    return variant_mod.validate(v)


def grid(control, options):
    for model in options.models:
        for threads in options.threads:
            for paths in [0, *options.beams]:
                for dictionary in ([False, True] if paths else [False]):
                    for min_chunk in options.min_chunk:
                        yield configuration(control, model, paths, dictionary, min_chunk, threads)


def group(v):
    paths = 0 if v['decoding']['method'] == 'greedy_search' else v['decoding']['max_active_paths']
    return v['model'], paths, bool(v['hotwords']['file']), v['threads']


def total(pairs):
    pairs = list(pairs)
    return sum(seconds for seconds, _ in pairs) / sum(audio for _, audio in pairs)


class PhoneCosts:
    def __init__(self, folder):
        self.measured = list(stop_wait.measurements(folder, variant_mod.validate))
        overheads = [overhead for *_, found in self.measured for overhead in found]
        self.overhead = statistics.median(overheads) if overheads else None

    def cost(self, key, digests):
        encoder = {digest for name, digest in digests.items() if Path(name).name.startswith('encoder')}
        chunks = [chunk for variant, shas, found, _ in self.measured
                  if group(variant)[1:] == key[1:] and encoder <= shas for chunk in found]
        return total(chunks) if chunks else None


def costs(measured, laptop):
    result = {key: (cost, 'phone-measured') for key, cost in measured.items()}
    for key in laptop:
        if key in result:
            continue
        if not measured:
            raise SystemExit('no phone-measured decode cost for any configuration in this run')
        reference = min(measured, key=lambda other: (
            other[0] != key[0], other[2] != key[2], (other[1] == 0) != (key[1] == 0),
            abs(other[1] - key[1]), abs(other[3] - key[3]), other))
        result[key] = (measured[reference] * laptop[key] / laptop[reference], 'extrapolated')
    return result


class Decodes:
    def __init__(self, backend, variant):
        self.backend = backend
        self.decode = backend.decoder(variant)
        self.done = {}

    def __call__(self, audio, seconds):
        key = self.backend.key(audio)
        if key not in self.done:
            text, spent = self.decode(audio)
            self.done[key] = text, spent, seconds
        return self.done[key][0]

    def cost(self):
        return total((spent, seconds) for _, spent, seconds in self.done.values())


def replay(backend, variant, decodes, takes, clips):
    def text(audio, feed):
        chunks = backend.cuts(variant, audio, feed)[0]
        gate = variant['post']['skip_silent_chunks']
        return backend.join(variant, [decodes(audio_part, end - start)
                                      for _, start, end, speech, audio_part in chunks if speech or not gate])

    report = {'variant': variant, 'takes': [], 'guard': []}
    for name, audio in takes.items():
        runs = [{'feed': feed, 'text': text(audio, feed)} for feed in FEEDS]
        report['takes'].append(dict(runs[0], file=name, jitter=runs[1:]))
    for key, (language, audio) in clips.items():
        report['guard'].append({'id': key, 'lang': language, 'text': text(audio, FEEDS[0])})
    return report


def counts(report, references, clip_references, terms):
    pairs = [(references[take['file']], run['text']) for take in report['takes']
             for run in [take, *take['jitter']]]
    pairs += [(clip_references[clip['id']], clip['text']) for clip in report['guard']] * len(FEEDS)
    totals = {}
    for (language, reference), text in pairs:
        scored = score.score_text(reference, text, language, terms)
        row = totals.setdefault(language, dict.fromkeys(COMPARED, 0))
        for field in COMPARED:
            row[field] += scored[field]
    return totals


def dictionary_effects(rows, totals):
    by_name = {row['name']: row for row in rows}
    for row in rows:
        other = by_name.get(row['name'].replace('-dict-', '-nodict-'))
        if '-dict-' not in row['name'] or row['status'] != 'ran' or other['status'] != 'ran':
            continue
        row['dictionary_effect'] = {
            'without': other['name'],
            'median_s_without': other['stop_wait']['median_s'], 'p95_s_without': other['stop_wait']['p95_s'],
            'languages': [{'language': language, 'with': totals[row['name']][language],
                           'without': totals[other['name']][language]} for language in sorted(totals[row['name']])]}


def rank(rows, options):
    for row in rows:
        row['meets_target'] = (row['status'] == 'ran' and row['admissible'] and not row['reference_only']
                               and row['stop_wait']['median_s'] <= options.median_target
                               and row['stop_wait']['p95_s'] <= options.p95_target)
    admissible = [row for row in rows if row['status'] == 'ran' and row['admissible'] and not row['reference_only']]
    return sorted(admissible, key=lambda row: (not row['meets_target'], row['stop_wait']['p95_s'],
                                               row['stop_wait']['median_s'], row['name']))


def described(row):
    settings = row['settings']
    wait = row['stop_wait']
    lines = [f"### {row['name']}",
             f"- model {settings['model']}, {settings['decoding']}, dictionary {'on' if settings['dictionary'] else 'off'},"
             f" minimum chunk {settings['min_chunk_s']:g} s, {settings['threads']} threads",
             f"- Stop wait, estimated ({wait['basis']}): median {wait['median_s']:.2f} s, p95 {wait['p95_s']:.2f} s"
             f" over {wait['stops']} stops"]
    if wait['whole_takes']:
        lines.append(f"- whole takes only ({wait['whole_takes']}): median {wait['whole_takes_median_s']:.2f} s,"
                     f" p95 {wait['whole_takes_p95_s']:.2f} s")
    lines += [f"- accuracy guard {g['language']}: {g['admissible']} ({g['reason']})" for g in row['guard']]
    for language in row.get('dictionary_effect', {}).get('languages', []):
        changes = ', '.join(f"{field.replace('_', ' ')} {language['without'][field]} -> {language['with'][field]}"
                            for field in COMPARED)
        lines.append(f"- dictionary off -> on, {language['language']}: {changes}")
    lacking = ', '.join(row['release_lacks'])
    lines.append(f'- needs model files the release app does not hold: {lacking}' if lacking
                 else '- needs no model file the release app does not hold')
    return lines + ['']


def comment(rows, ranking, named, options, overhead):
    target = (f'median <= {options.median_target:g} s, p95 <= {options.p95_target:g} s,'
              f' takes up to {options.max_take_seconds:g} s')
    by_name = {row['name']: row for row in rows}
    skipped = [row for row in rows if row['status'] != 'ran']
    lines = ['## Stop-wait sweep (#155)', '']
    lines.append(f"Verdict: {', '.join(named)} ({target})." if named
                 else f'Verdict: No configuration meets the target ({target}).')
    lines.append(f'{len(rows)} configurations, {len(rows) - len(skipped)} ran. Accuracy guard: against Candidate A'
                 f' on the same audio, word errors at most {options.max_word_rise:g}% worse.')
    if skipped:
        reasons = sorted({row['status'] for row in skipped})
        lines.append(f'The grid was incomplete, {len(skipped)} configurations: ' + '; '.join(reasons) + '.')
    lines.append('')
    for name in named:
        lines += described(by_name[name])
    if not named and ranking:
        lines += ['Fastest admissible, does not meet the target:', '', *described(ranking[0])]
    lines.append(f'Stop wait: {overhead:.2f} s fixed overhead (phone) + decode cost per audio second x audio not'
                 ' decoded at Stop. Stops: the end of every pause-bounded phrase of the scripted takes (plus the pad)'
                 ' and every take end, within the take limit. p95 is nearest-rank. Extrapolated: phone cost scaled'
                 ' by the laptop ratio. Laptop estimate only; no phone run.')
    return '\n'.join(lines) + '\n'


def table(path, ranking, rows):
    ordered = ranking + [row for row in rows if row not in ranking]
    with open(path, 'w', newline='', encoding='utf-8') as destination:
        writer = csv.writer(destination)
        writer.writerow(['rank', 'name', 'status', 'admissible', 'reference_only', 'meets_target', 'median_s',
                         'p95_s', 'basis', 'release_lacks'])
        for row in ordered:
            wait = row.get('stop_wait', {})
            writer.writerow([ranking.index(row) + 1 if row in ranking else '', row['name'], row['status'],
                             row.get('admissible', ''), row['reference_only'], row['meets_target'],
                             wait.get('median_s', ''), wait.get('p95_s', ''), wait.get('basis', ''),
                             ' '.join(row.get('release_lacks', []))])


def progress(done, started):
    print(f'sweep: {done} after {time.monotonic() - started:.0f} s', file=sys.stderr, flush=True)


def parser():
    p = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS, fromfile_prefix_chars='@',
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--corpus', default='corpus', help='private corpus: takes, references, dictionary, phone results')
    p.add_argument('--models', nargs='+', default=['parakeet-v3-fp32', 'parakeet-v3-matmul8', 'var-A-enc8'],
                   help='model folders, one per encoder quantisation')
    p.add_argument('--models-root', default='models')
    p.add_argument('--guard', default=None, help='public clips; default <models-root>/guard')
    p.add_argument('--out', default=None, help='inside a corpus folder; default <corpus>/sweep')
    p.add_argument('--control', default=str(CONTROL), help='Candidate A as a variant or a manifest')
    p.add_argument('--min-chunk', nargs='+', type=float, default=[3, 5, 8, 12, 16, 20], help='seconds')
    p.add_argument('--beams', nargs='+', type=int, default=[2, 4, 8], help='greedy always runs, as a reference')
    p.add_argument('--threads', nargs='+', type=int, default=[2, 4, 6, 8])
    p.add_argument('--overhead-seconds', type=float, help='default: median of the phone results')
    p.add_argument('--median-target', type=float, required=True, help='Stop wait, seconds')
    p.add_argument('--p95-target', type=float, required=True, help='Stop wait, seconds')
    p.add_argument('--max-take-seconds', type=float, required=True, help='longest take the target covers')
    p.add_argument('--max-word-rise', type=score.margin, required=True, help='accuracy guard margin, percent')
    return p


def main(argv=None, *, backend=None):
    options = parser().parse_args(argv)
    corpus = Path(options.corpus)
    out = Path(options.out) if options.out else corpus / 'sweep'
    if 'corpus' not in out.resolve().parts:
        raise SystemExit('results stay in a corpus folder, which Git ignores')
    options.guard = Path(options.guard) if options.guard else Path(options.models_root) / 'guard'
    control = json.loads(Path(options.control).read_text(encoding='utf-8'))
    control = variant_mod.validate(control.get('variant', control))
    if backend is None:
        from stop_wait_sweep.replay import SherpaReplay as backend
    engine = backend(options)
    absent = engine.missing(control)
    if absent:
        raise SystemExit('the control cannot run, file missing: ' + ', '.join(absent))
    references = score.scripted_references(corpus)
    clip_references = score.clip_table(options.guard / 'refs.tsv')
    terms = (corpus / 'lab' / control['hotwords']['file']).read_text(encoding='utf-8').splitlines()
    takes = {name: engine.read(corpus / 'files/benchmark' / name) for name in references}
    clips = {key: (language, engine.read(options.guard / language / (key + '.wav')))
             for key, (language, _) in clip_references.items()}
    started = time.monotonic()
    phone = PhoneCosts(corpus / 'lab')
    overhead = phone.overhead if options.overhead_seconds is None else options.overhead_seconds
    if overhead is None:
        raise SystemExit('no phone result gives the fixed overhead: pass --overhead-seconds')
    (out / 'runs').mkdir(parents=True, exist_ok=True)

    def keep(report):
        (out / 'runs' / (report['variant']['name'] + '.json')).write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
        return report

    control_decodes = Decodes(engine, control)
    control_report = keep(replay(engine, control, control_decodes, takes, clips))
    progress('control done', started)
    groups = {}
    for v in grid(control, options):
        groups.setdefault(group(v), []).append(v)
    rows, variants, totals, laptop, measured = [], {}, {}, {}, {}

    def timed(key, v, decodes):
        laptop[key] = decodes.cost()
        cost = phone.cost(key, engine.files(v))
        if cost is not None:
            measured[key] = cost

    timed(group(control), control, control_decodes)
    for number, (key, members) in enumerate(groups.items(), 1):
        absent = engine.missing(members[0])
        decodes = None
        if not absent:
            decodes = control_decodes if key == group(control) else Decodes(engine, members[0])
        for v in members:
            variants[v['name']] = v
            row = {'name': v['name'], 'status': 'ran', 'reference_only': not group(v)[1],
                   'settings': {'model': v['model'], 'decoding': f'beam {key[1]}' if key[1] else 'greedy',
                                'dictionary': key[2], 'min_chunk_s': v['cutting']['min_chunk_s'],
                                'threads': v['threads']}}
            rows.append(row)
            if absent:
                row['status'] = 'not run: file missing: ' + ', '.join(absent)
                continue
            report = keep(replay(engine, v, decodes, takes, clips))
            row['guard'] = score.accuracy_guard_verdict(report, control_report, references, terms,
                                                        max_word_rise=options.max_word_rise,
                                                        clip_references=clip_references)
            row['admissible'] = all(g['admissible'] == 'yes' for g in row['guard'])
            row['release_lacks'] = sorted(name for name, digest in engine.files(v).items()
                                          if digest not in engine.release_holds())
            totals[v['name']] = counts(report, references, clip_references, terms)
        if decodes:
            timed(key, members[0], decodes)
        progress(f'{number}/{len(groups)} decode settings done', started)
    chosen = costs(measured, laptop)
    for row in rows:
        if row['status'] != 'ran':
            continue
        v = variants[row['name']]
        cost, basis = chosen[group(v)]
        recorded = [engine.cuts(v, audio, FEEDS[0]) for audio in takes.values()]
        row['stop_wait'] = dict(stop_wait.estimate(recorded, v['cutting']['pad_s'], options.max_take_seconds, cost,
                                                   overhead, v['post']['skip_silent_chunks']), basis=basis)
    dictionary_effects(rows, totals)
    ranking = rank(rows, options)
    named = [row['name'] for row in ranking if row['meets_target']][:2]
    results = {'overhead_s': overhead, 'incomplete': any(row['status'] != 'ran' for row in rows),
               'named': named, 'ranking': [row['name'] for row in ranking], 'configurations': rows}
    (out / 'results.json').write_text(json.dumps(results, indent=1), encoding='utf-8')
    table(out / 'ranking.csv', ranking, rows)
    (out / 'comment.md').write_text(comment(rows, ranking, named, options, overhead), encoding='utf-8')
    print(f'sweep: results.json, ranking.csv and comment.md are in {out}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
