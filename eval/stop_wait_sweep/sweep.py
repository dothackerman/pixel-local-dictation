#!/usr/bin/env python3
import argparse
import copy
import csv
import hashlib
import json
import os
import statistics
import subprocess
import sys
import time
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from stop_wait_sweep import stop_wait
from stop_wait_sweep import variant as variant_mod
from stop_wait_sweep.chunk_loop import decoded, take_report
from stop_wait_sweep.variant import FEEDS

REPOSITORY = Path(__file__).resolve().parents[2]
MANIFEST = REPOSITORY / 'app/src/test/golden/manifest/candidate_a.json'
LANGUAGES = ('de', 'en')
SETS = {'whole': 'whole takes', 'phrase': 'phrase-end Stops'}
DESCRIPTION = ('Stop-wait sweep on the laptop: a grid of minimum chunk length, beam width, encoder quantisation and\n'
               'threads, with and without the dictionary, each scored by the accuracy guard against Candidate A on\n'
               'the same audio, with an estimated Stop wait. Writes runs/, results.json, ranking.csv and comment.md\n'
               'into the gitignored corpus; no transcript text in the last three. A restart reuses the decodes in\n'
               'cache/; native.log holds what sherpa-onnx prints. Needs sherpa-onnx: run it with\n'
               'models/venv/bin/python. Thresholds have no default; @FILE reads arguments, one per line.')
EXIT_STATUS = 'Exit status: 0 the files are written; 1 a needed input is missing or invalid; 2 wrong usage.'

Group = namedtuple('Group', 'model paths dictionary threads')
Entry = namedtuple('Entry', 'variant group absent artifacts identity recognizer')
Loaded = namedtuple('Loaded', 'options engine out references clip_references terms takes clips phone overhead control')


class Stopped(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        required = message.startswith('the following arguments are required')
        super().error(message if required else 'wrong arguments or unreadable @file')


def git(folder, *arguments):
    while not folder.is_dir():
        folder = folder.parent
    environment = {name: value for name, value in os.environ.items() if not name.startswith('GIT_')}
    return subprocess.run(['git', *arguments], cwd=folder, env=environment, capture_output=True, text=True)


def ignored_corpus(out, corpus, repository):
    def common(folder):
        return git(folder, 'rev-parse', '--path-format=absolute', '--git-common-dir').stdout.strip()

    def ignored(path):
        return git(path.parent, 'check-ignore', '--quiet', str(path)).returncode == 0

    corpus, out = corpus.resolve(), out.resolve()
    if common(corpus) != common(repository) or not ignored(corpus):
        return False
    written = ['results.json', 'ranking.csv', 'comment.md', 'native.log', 'runs/run.json', 'cache/decodes.jsonl']
    return all(corpus in path.resolve().parents and ignored(path) for path in (out / name for name in written))


class Store:
    def __init__(self, path):
        self.path, self.done = path, {}
        written = path.read_text(encoding='utf-8') if path.is_file() else ''
        self.cut_off = bool(written) and not written.endswith('\n')
        for line in written.split('\n'):
            try:
                row = json.loads(line)
                self.done[row['chunk']] = row['text'], row['seconds']
            except (ValueError, KeyError, TypeError):
                continue

    def add(self, chunk, text, seconds):
        self.done[chunk] = text, seconds
        with self.path.open('a', encoding='utf-8') as destination:
            if self.cut_off:
                destination.write('\n')
                self.cut_off = False
            destination.write(json.dumps({'chunk': chunk, 'text': text, 'seconds': seconds}, ensure_ascii=False) + '\n')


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
    reference = control['threads'] if control['threads'] in options.threads else options.threads[0]
    for model in options.models:
        for threads in options.threads:
            for paths in [*([0] if threads == reference else []), *options.beams]:
                for dictionary in ([False, True] if paths else [False]):
                    for min_chunk in options.min_chunk:
                        yield configuration(control, model, paths, dictionary, min_chunk, threads)


def group(v):
    paths = 0 if v['decoding']['method'] == 'greedy_search' else v['decoding']['max_active_paths']
    return Group(v['model'], paths, bool(v['hotwords']['file']), v['threads'])


def total(pairs):
    pairs = list(pairs)
    return sum(seconds for seconds, _ in pairs) / sum(audio for _, audio in pairs)


class PhoneCosts:
    def __init__(self, folder):
        self.measured = list(stop_wait.measurements(folder, variant_mod.validate))
        overheads = [overhead for *_, found in self.measured for overhead in found]
        self.overhead = statistics.median(overheads) if overheads else None

    def cost(self, identity):
        chunks = [chunk for found, measured, _ in self.measured if found == identity for chunk in measured]
        return total(chunks) if chunks else None


def nearest(entry, other):
    return (other.group.model != entry.group.model, other.group.dictionary != entry.group.dictionary,
            (other.group.paths == 0) != (entry.group.paths == 0), abs(other.group.paths - entry.group.paths),
            abs(other.group.threads - entry.group.threads),
            abs(other.variant['cutting']['min_chunk_s'] - entry.variant['cutting']['min_chunk_s']),
            other.variant['name'])


def costs(entries, phone, laptop):
    measured = {name: phone.cost(entry.identity) for name, entry in entries.items() if name in laptop}
    measured = {name: cost for name, cost in measured.items() if cost is not None}
    result = {}
    for name in laptop:
        if name in measured:
            result[name] = measured[name], 'phone-measured'
            continue
        reference = min(measured, key=lambda other: nearest(entries[name], entries[other]))
        result[name] = measured[reference] * laptop[name] / laptop[reference], 'extrapolated'
    return result


def load(options, backend, manifest, repository):
    corpus = Path(options.corpus)
    out = Path(options.out) if options.out else corpus / 'sweep'
    if not ignored_corpus(out, corpus, Path(repository)):
        raise Stopped("results stay in the ignored corpus of this repository: --out inside --corpus")
    options.out = str(out)
    pinned = json.loads(Path(manifest).read_text(encoding='utf-8'))
    control = variant_mod.validate(pinned['variant'])
    engine = backend(options)
    absent = engine.missing(control)
    if absent:
        named = ['the Dictionary' if name == control['hotwords']['file'] else name for name in absent]
        raise Stopped('the control cannot run, a file is missing: ' + ', '.join(named))
    if engine.artifacts(control) != {name.removeprefix('models/'): digest
                                     for name, digest in pinned['artifacts'].items()}:
        raise Stopped('the control is not Candidate A: its model files or Dictionary differ from the manifest')
    guard = Path(options.guard) if options.guard else Path(options.models_root) / 'guard'
    references = score.scripted_references(corpus)
    clip_references = score.clip_table(guard / 'refs.tsv')
    terms = (corpus / 'lab' / control['hotwords']['file']).read_text(encoding='utf-8').splitlines()
    takes = {name: engine.read(corpus / 'files/benchmark' / name) for name in references}
    clips = {key: (language, engine.read(guard / language / (key + '.wav')))
             for key, (language, _) in clip_references.items()}
    phone = PhoneCosts(corpus / 'lab')
    overhead = phone.overhead if options.overhead_seconds is None else options.overhead_seconds
    if overhead is None:
        raise Stopped('no phone result gives the fixed overhead: pass --overhead-seconds')
    return Loaded(options, engine, out, references, clip_references, terms, takes, clips, phone, overhead, control)


def spoken(engine, variant, audio, feed):
    found = engine.cuts(variant, audio, feed).chunks
    kept = decoded([(chunk, chunk.speech) for chunk in found], variant['post']['skip_silent_chunks'],
                   lambda chunk: chunk, lambda chunk: None)
    return [chunk for chunk in kept if chunk is not None]


def needed(loaded, variant):
    takes = [(audio, feed) for audio in loaded.takes.values() for feed in FEEDS]
    clips = [(audio, FEEDS[0]) for _, audio in loaded.clips.values()]

    def chunks(sources):
        return {loaded.engine.key(chunk.audio).hex(): (chunk.audio, chunk.end - chunk.start)
                for audio, feed in sources for chunk in spoken(loaded.engine, variant, audio, feed)}

    return chunks(takes), chunks(clips)


def plan(loaded):
    entries = {}
    for v in [loaded.control, *grid(loaded.control, loaded.options)]:
        absent = loaded.engine.missing(v)
        artifacts = {} if absent else loaded.engine.artifacts(v)
        entries[v['name']] = Entry(v, group(v), absent, artifacts,
                                   None if absent else stop_wait.identity(v, artifacts),
                                   None if absent else recognizer_key(loaded.engine, v, artifacts))
    check(loaded, entries)
    return entries


def check(loaded, entries):
    for language, reference in [*loaded.references.values(), *loaded.clip_references.values()]:
        score.score_text(reference, reference, language, loaded.terms)
    if not any(loaded.phone.cost(entry.identity) for entry in entries.values() if not entry.absent):
        raise Stopped('no phone-measured decode cost for any configuration in this run')
    v, takes = loaded.control, loaded.takes.values()
    longest = loaded.options.max_take_seconds
    cuts = [loaded.engine.cuts(v, audio, FEEDS[0]) for audio in takes]
    if not any(stop_wait.phrase_stops(found, v['cutting']['pad_s'], longest)
               or stop_wait.whole_stops(found, longest) for found in cuts):
        raise Stopped('no Stop lies within the take limit')
    if not any(spoken(loaded.engine, v, audio, FEEDS[0]) for audio in takes):
        raise Stopped('the takes hold no speech')


def recognizer_key(engine, variant, artifacts):
    files = sorted(digest for name, digest in artifacts.items() if name != 'silero_vad.onnx')
    settings = [variant[key] for key in ('family', 'threads', 'decoding', 'runtime')]
    boost = variant['hotwords']['score'] if variant['hotwords']['file'] else None
    written = json.dumps([engine.version(), files, settings, boost], sort_keys=True)
    return hashlib.sha256(written.encode()).hexdigest()


def decode(loaded, entries):
    chunks = {name: needed(loaded, entry.variant) for name, entry in entries.items() if not entry.absent}
    wanted = {}
    for name, (takes, clips) in chunks.items():
        variant, found = wanted.setdefault(entries[name].recognizer, (entries[name].variant, {}))
        found.update(takes)
        found.update(clips)
    (loaded.out / 'cache').mkdir(parents=True, exist_ok=True)
    stores = {recognizer: Store(loaded.out / 'cache' / (recognizer + '.jsonl')) for recognizer in wanted}
    missing = {recognizer: [key for key in found if key not in stores[recognizer].done]
               for recognizer, (_, found) in wanted.items()}
    to_do = sum(map(len, missing.values()))
    reused = sum(len(found) for _, found in wanted.values()) - to_do
    print(f'sweep: {to_do} decodes to do, {reused} reused', file=sys.stderr, flush=True)
    started = time.monotonic()
    for number, (recognizer, (variant, found)) in enumerate(wanted.items(), 1):
        if missing[recognizer]:
            run = loaded.engine.decoder(variant)
            for key in missing[recognizer]:
                stores[recognizer].add(key, *run(found[key][0]))
        progress(f'{number}/{len(wanted)} decode settings done', started)
    return chunks, {recognizer: store.done for recognizer, store in stores.items()}


def replay(loaded, variant, done):
    def text(audio, feed):
        return loaded.engine.join(variant, [done[loaded.engine.key(chunk.audio).hex()][0]
                                            for chunk in spoken(loaded.engine, variant, audio, feed)])

    report = {'variant': variant, 'takes': [], 'guard': []}
    for name, audio in loaded.takes.items():
        report['takes'].append(take_report(name, FEEDS, lambda feed: {'text': text(audio, feed)}))
    for key, (language, audio) in loaded.clips.items():
        report['guard'].append({'id': key, 'lang': language, 'text': text(audio, FEEDS[0])})
    return report


def guard_by_language(totals, max_word_rise):
    found = {row['language']: row for row in score.guard_rows(totals, max_word_rise)}
    return [found.get(language, {'language': language, 'admissible': 'no verdict', 'reason': 'no data'})
            for language in LANGUAGES]


def run(loaded, entries):
    options, engine = loaded.options, loaded.engine
    chunks, results = decode(loaded, entries)
    (loaded.out / 'runs').mkdir(parents=True, exist_ok=True)

    def report(entry):
        made = replay(loaded, entry.variant, results[entry.recognizer])
        (loaded.out / 'runs' / (entry.variant['name'] + '.json')).write_text(
            json.dumps(made, ensure_ascii=False, indent=1), encoding='utf-8')
        return made

    control, *members = entries.values()
    control_report = report(control)
    laptop = {name: total((results[entries[name].recognizer][key][1], seconds)
                          for key, (_, seconds) in takes.items())
              for name, (takes, _) in chunks.items()}
    chosen = costs(entries, loaded.phone, laptop)
    rows, totals = [], {}
    for entry in members:
        v, key = entry.variant, entry.group
        name = v['name']
        row = {'name': name, 'status': 'ran', 'reference_only': not key.paths,
               'settings': {'model': key.model, 'decoding': f'beam {key.paths}' if key.paths else 'greedy',
                            'dictionary': key.dictionary, 'min_chunk_s': v['cutting']['min_chunk_s'],
                            'threads': key.threads}}
        rows.append(row)
        if entry.absent:
            row['status'] = 'not run: file missing: ' + ', '.join(entry.absent)
            continue
        totals[name] = score.guard_totals(report(entry), control_report, loaded.references, loaded.terms,
                                          clip_references=loaded.clip_references)
        row['guard'] = guard_by_language(totals[name], options.max_word_rise)
        row['admissible'] = all(g['admissible'] == 'yes' for g in row['guard'])
        row['release_lacks'] = sorted(path for path, digest in entry.artifacts.items()
                                      if path != v['hotwords']['file'] and digest not in engine.release_holds())
        cost, basis = chosen[name]
        model = stop_wait.WaitModel(cost, loaded.overhead, v['post']['skip_silent_chunks'])
        recorded = [engine.cuts(v, audio, FEEDS[0]) for audio in loaded.takes.values()]
        row['stop_wait'] = dict(stop_wait.estimate(recorded, v['cutting']['pad_s'], options.max_take_seconds, model),
                                basis=basis, cost=cost)
    dictionary_effects(entries, rows, totals)
    return rows


def dictionary_effects(entries, rows, totals):
    by_name = {row['name']: row for row in rows}

    def settings(name, dictionary):
        key = entries[name].group._replace(dictionary=dictionary)
        return key, entries[name].variant['cutting']['min_chunk_s']

    without = {settings(name, True): name for name in totals if not entries[name].group.dictionary}

    def summed(name, language):
        return {field: sum(counts[field] for (found, _), counts in totals[name].items() if found == language)
                for field in score.GUARD_COUNTS}

    for name in totals:
        other = without.get(settings(name, True))
        if not entries[name].group.dictionary or other is None:
            continue
        by_name[name]['dictionary_effect'] = {
            'without': other,
            'stop_wait_without': {key: by_name[other]['stop_wait'][key] for key in SETS},
            'languages': [{'language': language, 'with': summed(name, language), 'without': summed(other, language)}
                          for language in sorted({language for language, _ in totals[name]})]}


def fails(row, options):
    return [name for name in SETS
            if not row['stop_wait'][name]['stops']
            or row['stop_wait'][name]['median_s'] > options.median_target
            or row['stop_wait'][name]['p95_s'] > options.p95_target]


def rank(rows, options):
    def worst(row, field):
        return max((row['stop_wait'][name][field] for name in SETS if row['stop_wait'][name]['stops']),
                   default=float('inf'))

    admissible = [row for row in rows if row['status'] == 'ran' and row['admissible'] and not row['reference_only']]
    for row in rows:
        row['meets_target'] = row in admissible and not fails(row, options)
    return sorted(admissible, key=lambda row: (not row['meets_target'], worst(row, 'p95_s'),
                                               worst(row, 'median_s'), row['name']))


def described(row, options):
    settings = row['settings']
    wait = row['stop_wait']
    lines = [f"### {row['name']}",
             f"- model {settings['model']}, {settings['decoding']}, dictionary {'on' if settings['dictionary'] else 'off'},"
             f" minimum chunk {settings['min_chunk_s']:g} s, {settings['threads']} threads",
             f"- Stop wait, estimated ({wait['basis']}):"]
    for name, label in SETS.items():
        found, verdict = wait[name], 'fails' if name in fails(row, options) else 'meets'
        times = (f"median {found['median_s']:.2f} s, p95 {found['p95_s']:.2f} s" if found['stops']
                 else 'none within the limit')
        lines.append(f"  - {label} ({found['stops']}): {times}, {verdict}")
    lines += [f"- accuracy guard {g['language']}: {g['admissible']} ({g['reason']})" for g in row['guard']]
    for language in row.get('dictionary_effect', {}).get('languages', []):
        changes = ', '.join(f"{field.replace('_', ' ')} {language['without'][field]} -> {language['with'][field]}"
                            for field in score.GUARD_COUNTS)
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
        lines += described(by_name[name], options)
    if not named and ranking:
        lines += ['Fastest admissible, does not meet the target:', '', *described(ranking[0], options)]
    lines.append(f'Stop wait: {overhead:.2f} s fixed overhead (phone) + decode cost per audio second x audio not'
                 ' decoded at Stop. The target must hold on both sets: the whole takes within the limit, and a Stop at'
                 ' the end of every pause-bounded phrase of the scripted takes (plus the pad). p95 is nearest-rank.'
                 ' Below 20 Stops the p95 is the maximum; Stops within one take are not independent.'
                 ' Extrapolated: the nearest phone-measured cost scaled by the laptop ratio, each configuration on its'
                 ' own Chunks of the takes. Laptop timings are those of the first run that decoded a Chunk.'
                 ' Laptop estimate only; no phone run.')
    return '\n'.join(lines) + '\n'


def table(path, ranking, rows):
    ordered = ranking + [row for row in rows if row not in ranking]
    with open(path, 'w', newline='', encoding='utf-8') as destination:
        writer = csv.writer(destination)
        writer.writerow(['rank', 'name', 'status', 'admissible', 'reference_only', 'meets_target', 'basis',
                         'phrase_stops', 'phrase_median_s', 'phrase_p95_s',
                         'whole_takes', 'whole_median_s', 'whole_p95_s', 'release_lacks'])
        for row in ordered:
            wait = row.get('stop_wait', {})
            figures = [wait.get(name, {}).get(field, '') for name in ('phrase', 'whole')
                       for field in ('stops', 'median_s', 'p95_s')]
            writer.writerow([ranking.index(row) + 1 if row in ranking else '', row['name'], row['status'],
                             row.get('admissible', ''), row['reference_only'], row['meets_target'],
                             wait.get('basis', ''), *figures, ' '.join(row.get('release_lacks', []))])


def write(loaded, rows):
    ranking = rank(rows, loaded.options)
    named = [row['name'] for row in ranking if row['meets_target']][:2]
    results = {'overhead_s': loaded.overhead, 'incomplete': any(row['status'] != 'ran' for row in rows),
               'named': named, 'ranking': [row['name'] for row in ranking], 'configurations': rows}
    (loaded.out / 'results.json').write_text(json.dumps(results, indent=1), encoding='utf-8')
    table(loaded.out / 'ranking.csv', ranking, rows)
    (loaded.out / 'comment.md').write_text(
        comment(rows, ranking, named, loaded.options, loaded.overhead), encoding='utf-8')
    print(f'sweep: results.json, ranking.csv and comment.md are in {loaded.out}', file=sys.stderr)


def progress(done, started):
    print(f'sweep: {done} after {time.monotonic() - started:.0f} s', file=sys.stderr, flush=True)


def parser():
    p = Parser(description=DESCRIPTION, epilog=EXIT_STATUS, fromfile_prefix_chars='@',
               formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--corpus', default='corpus', help='private corpus: takes, references, dictionary, phone results')
    p.add_argument('--models', nargs='+', default=['parakeet-v3-fp32', 'parakeet-v3-matmul8', 'var-A-enc8'],
                   help='model folders, one per encoder quantisation')
    p.add_argument('--models-root', default='models')
    p.add_argument('--guard', default=None, help='public clips; default <models-root>/guard')
    p.add_argument('--out', default=None, help='inside --corpus, ignored by Git; default <corpus>/sweep')
    p.add_argument('--min-chunk', nargs='+', type=float, default=[3, 5, 8, 12, 16, 20], help='seconds')
    p.add_argument('--beams', nargs='+', type=int, default=[2, 4, 8], help='greedy also runs, at one thread count, as a reference')
    p.add_argument('--threads', nargs='+', type=int, default=[2, 4, 6, 8])
    p.add_argument('--overhead-seconds', type=float, help='default: median of the phone results')
    p.add_argument('--median-target', type=float, required=True, help='Stop wait, seconds')
    p.add_argument('--p95-target', type=float, required=True, help='Stop wait, seconds')
    p.add_argument('--max-take-seconds', type=float, required=True, help='longest take the target covers')
    p.add_argument('--max-word-rise', type=score.margin, required=True, help='accuracy guard margin, percent')
    return p


def main(argv=None, *, backend=None, manifest=MANIFEST, repository=REPOSITORY):
    try:
        options = parser().parse_args(argv)
        if backend is None:
            from stop_wait_sweep.replay import SherpaReplay as backend
        loaded = load(options, backend, manifest, repository)
        write(loaded, run(loaded, plan(loaded)))
    except Stopped as stopped:
        raise SystemExit(f'Sweep failed: {stopped}.') from None
    except ImportError:
        raise SystemExit('Sweep failed: run it with models/venv/bin/python, which has sherpa-onnx.') from None
    except Exception as error:
        raise SystemExit(f'Sweep failed ({type(error).__name__}): invalid or inaccessible input.') from None
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
