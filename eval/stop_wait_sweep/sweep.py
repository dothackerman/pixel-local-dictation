#!/usr/bin/env python3
import argparse
import copy
import csv
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from stop_wait_sweep import phone as phone_runs
from stop_wait_sweep import stop_wait
from stop_wait_sweep import timing as laptop_timing
from stop_wait_sweep import variant as variant_mod
from stop_wait_sweep.chunk_loop import decoded, take_report
from stop_wait_sweep.variant import FEEDS

REPOSITORY = Path(__file__).resolve().parents[2]
MANIFEST = REPOSITORY / 'app/src/test/golden/manifest/candidate_a.json'
LANGUAGES = ('de', 'en')
SETS = {'whole': 'whole takes', 'inside': 'Stops inside a take'}
PHONE, EXTRAPOLATED, WITHOUT = 'phone-measured', 'extrapolated', 'without phone basis'
THREADS = (2, 4, 6, 8)
TARGETS = ('median_target', 'p95_target', 'max_take_seconds', 'max_word_rise')
DESCRIPTION = ('Stop-wait sweep on the laptop: a grid of minimum chunk length, beam width, encoder quantisation and\n'
               'threads, with and without the dictionary, each scored by the accuracy guard against Candidate A on\n'
               'the same audio, with an estimated Stop wait. Writes runs/, results.json, ranking.csv and comment.md\n'
               'into the gitignored corpus; no transcript text in the last three. A restart reuses the decodes in\n'
               'cache/; native.log holds what sherpa-onnx prints. Laptop ratios come from timing.json only: --time\n'
               'writes it, decodes no text and ranks nothing; run it on an idle laptop. Needs sherpa-onnx: run it with\n'
               'models/venv/bin/python. Thresholds have no default and --time needs none; @FILE reads arguments, one per\n'
               'line.')
EXIT_STATUS = 'Exit status: 0 the files are written; 1 a needed input is missing or invalid; 2 wrong usage.'

Group = namedtuple('Group', 'model paths dictionary threads')
Entry = namedtuple('Entry', 'variant group absent artifacts phone_key encoder recognizer')
Loaded = namedtuple('Loaded', 'options engine out references clip_references terms takes clips phone timing overhead '
                              'control')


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
    written = ['results.json', 'ranking.csv', 'comment.md', 'timing.json', 'native.log', 'runs/run.json',
               'cache/decodes.jsonl']
    return all(corpus in path.resolve().parents and ignored(path) for path in (out / name for name in written))


class Store:
    def __init__(self, path):
        self.path, self.done = path, {}
        written = path.read_text(encoding='utf-8') if path.is_file() else ''
        self.cut_off = bool(written) and not written.endswith('\n')
        for line in written.split('\n'):
            try:
                row = json.loads(line)
                self.done[row['chunk']] = row['text']
            except (ValueError, KeyError, TypeError):
                continue

    def add(self, chunk, text):
        self.done[chunk] = text
        with self.path.open('a', encoding='utf-8') as destination:
            if self.cut_off:
                destination.write('\n')
                self.cut_off = False
            destination.write(json.dumps({'chunk': chunk, 'text': text}, ensure_ascii=False) + '\n')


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
    return Group(v['model'], phone_runs.beam_paths(v['decoding']), bool(v['hotwords']['file']), v['threads'])


def encoder_of(artifacts):
    return frozenset(digest for name, digest in artifacts.items() if 'encoder' in name.rsplit('/', 1)[-1])


def nearest(entry, other):
    return (other.group.dictionary != entry.group.dictionary, (other.group.paths == 0) != (entry.group.paths == 0),
            abs(other.group.paths - entry.group.paths), abs(other.group.threads - entry.group.threads),
            other.phone_key[3] != entry.phone_key[3], other.variant['name'])


def scaled(entry, known, present, measured, timing):
    reference = min(known, key=lambda other: nearest(entry, present[other]))
    ratio = timing.total(entry.recognizer) / timing.total(present[reference].recognizer)
    return measured[reference].scaled(ratio), reference


def phone_fits(present, phone):
    return {name: stop_wait.fit(phone.chunks(entry.phone_key))
            for name, entry in present.items() if phone.chunks(entry.phone_key)}


def same_encoder(entry, names, present):
    return [name for name in names if entry.encoder and present[name].encoder == entry.encoder]


def decode_times(present, phone, timing):
    measured = phone_fits(present, phone)
    result = {}
    for name, entry in present.items():
        timed = entry.recognizer in timing
        same = same_encoder(entry, measured, present)
        decode_time, basis, reference = None, EXTRAPOLATED, None
        if name in measured:
            decode_time, basis = measured[name], PHONE
        elif not same:
            decode_time, basis = stop_wait.fit(timing.pairs(entry.recognizer)) if timed else None, WITHOUT
        else:
            known = [other for other in same if present[other].recognizer in timing]
            if timed and known:
                decode_time, reference = scaled(entry, known, present, measured, timing)
        result[name] = decode_time, basis, reference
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
    phone = phone_runs.PhoneResults(corpus / 'lab', variant_mod.validate)
    timing = laptop_timing.Timing({}) if options.time else laptop_timing.Timing.read(out / 'timing.json')
    overhead = phone.overhead if options.overhead_seconds is None else options.overhead_seconds
    if overhead is None:
        raise Stopped('no phone result gives the fixed overhead: pass --overhead-seconds')
    return Loaded(options, engine, out, references, clip_references, terms, takes, clips, phone, timing, overhead,
                  control)


def spoken(engine, variant, audio, feed):
    found = engine.cuts(variant, audio, feed).chunks
    kept = decoded([(chunk, chunk.speech) for chunk in found], variant['post']['skip_silent_chunks'],
                   lambda chunk: chunk, lambda chunk: None)
    return [chunk for chunk in kept if chunk is not None]


def chunk_pool(engine, variant, sources):
    return {engine.key(chunk.audio).hex(): (chunk.audio, chunk.end - chunk.start)
            for audio, feed in sources for chunk in spoken(engine, variant, audio, feed)}


def needed(loaded, variant):
    takes = [(audio, feed) for audio in loaded.takes.values() for feed in FEEDS]
    clips = [(audio, FEEDS[0]) for _, audio in loaded.clips.values()]
    return chunk_pool(loaded.engine, variant, takes), chunk_pool(loaded.engine, variant, clips)


def entry_of(engine, v):
    absent = engine.missing(v)
    artifacts = {} if absent else engine.artifacts(v)
    return Entry(v, group(v), absent, artifacts, None if absent else phone_runs.key(v, artifacts),
                 encoder_of(artifacts), None if absent else recognizer_key(engine, v, artifacts))


def outside_grid(loaded, entries):
    held = {entry.phone_key for entry in entries.values()}
    encoders = {entry.encoder for entry in entries.values() if entry.encoder}
    models = [entry.variant['model'] for entry in entries.values()]
    found = {}
    for key, runs in loaded.phone.configurations.items():
        if key in held or not loaded.phone.chunks(key):
            continue
        for model in dict.fromkeys([runs[0].variant['model'], *models]):
            name = f'phone-{len(found) + 1}-{model}'
            try:
                made = entry_of(loaded.engine, dict(runs[0].variant, model=model, name=name))
            except (OSError, AssertionError):
                continue
            if made.phone_key == key and made.encoder in encoders:
                found[name] = made
                break
    return found


def usable(entries, extras):
    return {**{name: entry for name, entry in entries.items() if not entry.absent}, **extras}


def plan(loaded):
    entries = {v['name']: entry_of(loaded.engine, v)
               for v in [loaded.control, *grid(loaded.control, loaded.options)]}
    extras = outside_grid(loaded, entries)
    check(loaded, usable(entries, extras))
    return entries, extras


def check(loaded, present):
    for language, reference in [*loaded.references.values(), *loaded.clip_references.values()]:
        score.score_text(reference, reference, language, loaded.terms)
    if not any(loaded.phone.chunks(entry.phone_key) for entry in present.values()):
        raise Stopped('no phone-measured decode cost for any configuration in this run (a decode time is fitted from'
                      f' {phone_runs.FEWEST_CHUNKS} phone Chunks or more)')
    v, takes = loaded.control, loaded.takes.values()
    longest = loaded.options.max_take_seconds
    cuts = [loaded.engine.cuts(v, audio, FEEDS[0]) for audio in takes]
    if not loaded.options.time and not any(stop_wait.inside_stops(found, v['cutting']['pad_s'], longest)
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
                stores[recognizer].add(key, run(found[key][0])[0])
        progress(f'{number}/{len(wanted)} decode settings done', started)
    return chunks, {recognizer: store.done for recognizer, store in stores.items()}


def replay(loaded, variant, done):
    def text(audio, feed):
        return loaded.engine.join(variant, [done[loaded.engine.key(chunk.audio).hex()]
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


def settings_of(variant):
    return {key: value for key, value in variant.items() if key not in ('name', 'description')}


def label(group):
    decoding = f'beam {group.paths}' if group.paths else 'greedy'
    return f"{group.model}, {decoding}, dictionary {'on' if group.dictionary else 'off'}, {group.threads} threads"


def fit_fields(decode_time):
    names = ('fixed_s', 'rate', 'fit', 'fit_chunks', 'fit_shortest_s', 'fit_longest_s')
    return dict(zip(names, decode_time or [None] * len(names)))


def estimated(loaded, v, decode_time):
    model = decode_time and stop_wait.WaitModel(decode_time, loaded.overhead, v['post']['skip_silent_chunks'])
    recorded = [loaded.engine.cuts(v, audio, FEEDS[0]) for audio in loaded.takes.values()]
    figures, lengths = stop_wait.estimate(recorded, v['cutting']['pad_s'], loaded.options.max_take_seconds, model)
    shortest, longest = lengths or (None, None)
    outside = None
    if lengths:
        outside = shortest < decode_time.shortest - 1e-6 or longest > decode_time.longest + 1e-6
    return dict(figures, **fit_fields(decode_time), estimated_shortest_s=shortest, estimated_longest_s=longest,
                outside_fit=outside)


def run(loaded, entries, extras):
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
    present = usable(entries, extras)
    times = decode_times(present, loaded.phone, loaded.timing)
    rows, totals = [], {}
    for entry in members:
        v, key = entry.variant, entry.group
        name = v['name']
        row = {'name': name, 'status': 'ran', 'reference_only': not key.paths,
               'control': settings_of(v) == settings_of(loaded.control),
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
        judged = all(g['admissible'] != 'no verdict' for g in row['guard'])
        row['near_miss'] = score.near_miss(totals[name], options.max_word_rise) if judged else []
        row['release_lacks'] = sorted(path for path, digest in entry.artifacts.items()
                                      if path != v['hotwords']['file'] and digest not in engine.release_holds())
        decode_time, basis, reference = times[name]
        row['stop_wait'] = dict(estimated(loaded, v, decode_time), basis=basis)
        rests_on = [entry.recognizer, *([present[reference].recognizer] if reference else [])]
        row['timing_unsteady'] = any(found in loaded.timing and loaded.timing.unsteady(found) for found in rests_on)
    dictionary_effects(entries, rows, totals)
    return rows, phone_checks(loaded, present)


def phone_labels(loaded):
    control = phone_runs.key(loaded.control, loaded.engine.artifacts(loaded.control))
    found = {}
    for key, runs in loaded.phone.configurations.items():
        name = label(group(runs[0].variant))
        if key[3] and key[3] != control[3]:
            name += ' (another Dictionary or boost than Candidate A)'
        used = sum(other.split(' #')[0] == name for other in found.values())
        found[key] = f'{name} #{used + 1}' if used else name
    return found


def back_test(loaded, runs):
    if len(runs) < 2:
        return {'note': 'one run, not back-tested out of sample'}
    found, without_overhead = [], 0
    for run_left_out in runs:
        others = [other for other in runs if other is not run_left_out]
        overhead = loaded.options.overhead_seconds
        if overhead is None:
            overhead = phone_runs.median_overhead(others)
        if overhead is None:
            without_overhead += len(run_left_out.takes)
            continue
        model = stop_wait.WaitModel(stop_wait.fit(phone_runs.pooled(others)), overhead, True)
        found += stop_wait.errors(run_left_out.takes, model)
    return dict(stop_wait.compared(found, loaded.options.max_take_seconds), without_overhead=without_overhead)


def as_unmeasured(loaded, key, present, labels):
    if not loaded.timing.settings:
        return {'note': 'no timing pass, not checked'}
    entry = next((found for found in present.values() if found.phone_key == key), None)
    if entry is None:
        return {'note': 'no setting of this sweep has its model files and Dictionary, not checked'}
    measured = {name: fitted for name, fitted in phone_fits(present, loaded.phone).items()
                if present[name].phone_key != key}
    same = same_encoder(entry, measured, present)
    if not same:
        return {'note': 'no other phone-measured configuration with its encoder'}
    known = [name for name in same if present[name].recognizer in loaded.timing]
    if entry.recognizer not in loaded.timing or not known:
        return {'note': 'not in the timing pass, not checked'}
    decode_time, reference = scaled(entry, known, present, measured, loaded.timing)
    unsteady = any(loaded.timing.unsteady(found) for found in (entry.recognizer, present[reference].recognizer))
    return dict(fit_fields(decode_time), unsteady=unsteady, **{'from': labels[present[reference].phone_key]})


def phone_check(loaded, key, runs, present, labels):
    found = {'configuration': labels[key], 'runs': len(runs), 'phone_measured': bool(loaded.phone.chunks(key))}
    if not found['phone_measured']:
        return dict(found, fit_chunks=len(phone_runs.pooled(runs)))
    return dict(found, **fit_fields(stop_wait.fit(phone_runs.pooled(runs))), **back_test(loaded, runs),
                not_replayed=sum(run.unreplayable for run in runs),
                as_unmeasured=as_unmeasured(loaded, key, present, labels))


def phone_checks(loaded, present):
    labels = phone_labels(loaded)
    return [phone_check(loaded, key, runs, present, labels) for key, runs in loaded.phone.configurations.items()]


def dictionary_effects(entries, rows, totals):
    by_name = {row['name']: row for row in rows}

    def settings(name, dictionary):
        key = entries[name].group._replace(dictionary=dictionary)
        return key, entries[name].variant['cutting']['min_chunk_s']

    without = {settings(name, True): name for name in totals if not entries[name].group.dictionary}

    def counted(name, language):
        return {field: totals[name][language, FEEDS[0]][field] for field in score.GUARD_COUNTS}

    for name in totals:
        other = without.get(settings(name, True))
        if not entries[name].group.dictionary or other is None:
            continue
        by_name[name]['dictionary_effect'] = {
            'without': other, 'feed': FEEDS[0],
            'stop_wait_without': {key: by_name[other]['stop_wait'][key] for key in SETS},
            'languages': [{'language': language, 'with': counted(name, language), 'without': counted(other, language)}
                          for language in sorted({language for language, _ in totals[name]})]}


def fails(row, options):
    return [name for name in SETS
            if row['stop_wait'][name]['median_s'] is None
            or row['stop_wait'][name]['median_s'] > options.median_target
            or row['stop_wait'][name]['p95_s'] > options.p95_target]


def speed(row):
    wait = row['stop_wait']
    worst = [max((wait[name][field] for name in SETS if wait[name]['median_s'] is not None), default=float('inf'))
             for field in ('p95_s', 'median_s')]
    return wait['basis'] == WITHOUT, *worst, row['name']


def comparable(rows):
    return [row for row in rows if row['status'] == 'ran' and not row['reference_only'] and not row['control']]


def rank(rows, options):
    admissible = [row for row in comparable(rows) if row['admissible']]
    for row in rows:
        row['meets_target'] = (row in admissible and row['stop_wait']['basis'] != WITHOUT
                               and not fails(row, options))
    return sorted(admissible, key=lambda row: (not row['meets_target'], *speed(row)))


def times_of(row, name):
    found = row['stop_wait'][name]
    if not found['stops']:
        return 'none within the limit'
    if found['median_s'] is None:
        return 'no estimate, not timed'
    return f"median {found['median_s']:.2f} s, p95 {found['p95_s']:.2f} s"


def parts_of(found):
    return f"{found['fixed_s']:.2f} s per Chunk + {found['rate']:.3f} s per audio second"


def chunks_of(found):
    return f"{found['fit_chunks']} Chunks of {found['fit_shortest_s']:.1f} to {found['fit_longest_s']:.1f} s"


def described(row, options):
    settings = row['settings']
    wait = row['stop_wait']
    basis = wait['basis'] + (': laptop timing, not a phone estimate' if wait['basis'] == WITHOUT else '')
    lines = [f"### {row['name']}",
             f"- model {settings['model']}, {settings['decoding']}, dictionary {'on' if settings['dictionary'] else 'off'},"
             f" minimum chunk {settings['min_chunk_s']:g} s, {settings['threads']} threads",
             f'- Stop wait, estimated ({basis}):']
    for name, title in SETS.items():
        verdict = 'fails' if name in fails(row, options) else 'meets'
        lines.append(f"  - {title} ({wait[name]['stops']}): {times_of(row, name)}, {verdict}")
    if row['timing_unsteady']:
        lines.append(f'- timing repeats of this setting differ by more than {laptop_timing.SPREAD_LIMIT:.0%}')
    lines += [f"- accuracy guard {g['language']}: {g['admissible']} ({g['reason']})" for g in row['guard']]
    effect = row.get('dictionary_effect', {})
    for language in effect.get('languages', []):
        changes = ', '.join(f"{field.replace('_', ' ')} {language['without'][field]} -> {language['with'][field]}"
                            for field in score.GUARD_COUNTS)
        lines.append(f"- dictionary off -> on at Feed size {effect['feed']}, {language['language']}: {changes}")
    if wait['fit']:
        source = {PHONE: '', EXTRAPOLATED: ' of the configuration it is scaled from',
                  WITHOUT: ' of the laptop timing pass'}[wait['basis']]
        outside = (f"; estimates Chunks of {wait['estimated_shortest_s']:.1f} to {wait['estimated_longest_s']:.1f} s,"
                   ' outside the fitted range' if wait['outside_fit'] else '')
        lines.append(f"- decode time: {parts_of(wait)} ({wait['fit']}), fitted on {chunks_of(wait)}{source}{outside}")
    lacking = ', '.join(row['release_lacks'])
    lines.append(f'- needs model files the release app does not hold: {lacking}' if lacking
                 else '- needs no model file the release app does not hold')
    return lines + ['']


def near_misses(rows):
    lines = ['Near misses, not admissible: every failing count exceeds the control by no more than the control differs'
             ' from itself between Feed sizes.']
    for row in sorted((row for row in comparable(rows) if row['near_miss']), key=speed):
        counts = '; '.join(f"{f['language']} feed {f['feed']} {f['count'].replace('_', ' ')} {f['errors']}"
                           f" vs {f['control']} (control differs by {f['control_spread']})" for f in row['near_miss'])
        waits = ', '.join(f"{title} ({row['stop_wait'][name]['stops']}) {times_of(row, name)}"
                          for name, title in SETS.items())
        lines.append(f"- {row['name']} ({row['stop_wait']['basis']}; {waits}): {counts}")
    return lines + ([] if len(lines) > 1 else ['- none']) + ['']


def back_test_line(found, options):
    if 'note' in found:
        return found['note']
    parts = []
    for name, title in (('all', 'all takes'), ('within_limit', f'takes up to {options.max_take_seconds:g} s')):
        part = found[name]
        figures = (f"median {part['median_s']:+.2f} s, smallest {part['smallest_s']:+.2f} s,"
                   f" largest {part['largest_s']:+.2f} s" if part['count'] else 'nothing to compare')
        parts.append(f"{title} ({part['count']}): {figures}")
    if found['not_replayed']:
        parts.append(f"{found['not_replayed']} takes without a replayable timeline")
    if found['without_overhead']:
        parts.append(f"{found['without_overhead']} takes with no overhead from the other runs")
    return f"back-test over {found['runs']} runs: {'; '.join(parts)}"


def phone_lines(checks, options):
    lines = [f'Phone configurations. A configuration is phone-measured from {phone_runs.FEWEST_CHUNKS} Chunks on; fewer'
             ' are no fit. Decode time: fitted on all their phone Chunks. Back-test: estimate minus the'
             " phone's Stop to final text, each run estimated with decode time and overhead fitted on the"
             " configuration's other runs. The phone figure ends when the final text is ready: inserting it is not in"
             ' it. As if unmeasured: both parts scaled by the laptop ratio from another phone-measured configuration'
             ' with the same encoder.']
    for found in checks:
        if not found['phone_measured']:
            lines.append(f"- {found['configuration']}: {found['fit_chunks']} Chunks in {found['runs']} runs, fewer than"
                         f' the {phone_runs.FEWEST_CHUNKS} a decode time is fitted from: not phone-measured')
            continue
        other = found['as_unmeasured']
        unmeasured = other.get('note') or (f"scaled from {other['from']} by the laptop ratio {parts_of(other)},"
                                           f' phone {parts_of(found)}')
        if other.get('unsteady'):
            unmeasured += ('; a setting of this ratio had timing repeats more than'
                           f' {laptop_timing.SPREAD_LIMIT:.0%} apart')
        lines += [f"- {found['configuration']}: {parts_of(found)} ({found['fit']}), {chunks_of(found)}",
                  f'  - {back_test_line(found, options)}', f'  - as if unmeasured: {unmeasured}']
    return lines + ([] if checks else ['- none']) + ['']


def timing_lines(rows, timing):
    if not timing.settings:
        return ['No timing pass yet (--time): a configuration the phone did not measure has no estimate.']
    loads = timing.loads()
    lines = [f'Laptop ratios: timing pass over {len(timing.chunks)} Chunks, {laptop_timing.REPEATS} repeats, each Chunk'
             f' twice in a row, smallest time per Chunk; load average {min(loads):.1f} to {max(loads):.1f}, including the'
             ' pass itself.']
    ratio = timing.first_to_second()
    if ratio:
        lines.append(f'Of the two decodes of a Chunk the first decode takes {ratio:.2f} times the second (median).')
    unsteady = [row['name'] for row in rows if row.get('timing_unsteady')]
    if unsteady:
        lines.append(f'Repeats differ by more than {laptop_timing.SPREAD_LIMIT:.0%} for: {", ".join(unsteady)}.')
    untimed = sum(row['status'] == 'ran' and row['stop_wait']['rate'] is None for row in rows)
    if untimed:
        lines.append(f'{untimed} configurations have no estimate: the timing pass does not hold their setting.')
    return lines


def threads_line(rows):
    ran = sorted({row['settings']['threads'] for row in rows if row['status'] == 'ran'})
    missing = [threads for threads in THREADS if threads not in ran]
    listed = ', '.join(map(str, ran))
    return (f'Thread counts run: {listed}; not run from the grid default:'
            f" {', '.join(map(str, missing)) if missing else 'none'}.")


def in_verdict(row):
    wait = row['stop_wait']
    if not wait['outside_fit']:
        return row['name']
    return (f"{row['name']} [estimates Chunks of {wait['estimated_shortest_s']:.1f} to"
            f" {wait['estimated_longest_s']:.1f} s, outside the fitted {wait['fit_shortest_s']:.1f} to"
            f" {wait['fit_longest_s']:.1f} s]")


def comment(loaded, rows, ranking, named, checks):
    options = loaded.options
    target = (f'median <= {options.median_target:g} s, p95 <= {options.p95_target:g} s,'
              f' takes up to {options.max_take_seconds:g} s')
    by_name = {row['name']: row for row in rows}
    skipped = [row for row in rows if row['status'] != 'ran']
    lines = ['## Stop-wait sweep (#155)', '']
    marked = ', '.join(in_verdict(by_name[name]) for name in named)
    found = f'{marked} ({target})' if named else f'No configuration meets the target ({target})'
    lines.append(f'Verdict: {found}. {threads_line(rows)}')
    lines.append(f'{len(rows)} configurations, {len(rows) - len(skipped)} ran. Accuracy guard: against Candidate A'
                 f' on the same audio, word errors at most {options.max_word_rise:g}% worse.')
    if skipped:
        reasons = sorted({row['status'] for row in skipped})
        lines.append(f'The grid was incomplete, {len(skipped)} configurations: ' + '; '.join(reasons) + '.')
    lines += timing_lines(rows, loaded.timing)
    estimates = [row['stop_wait']['outside_fit'] for row in rows if row['status'] == 'ran']
    if any(estimates):
        lines.append(f'{sum(map(bool, estimates))} of {len(estimates)} configurations estimate Chunks outside the'
                     ' range their decode time was fitted on (outside_fit in ranking.csv).')
    lines.append('')
    for name in named:
        lines += described(by_name[name], options)
    if not named and ranking:
        lines += ['Fastest admissible beside the control, does not meet the target:', '',
                  *described(ranking[0], options)]
    if not ranking:
        lines += ['No configuration other than the control is admissible.', '']
    for row in rows:
        if row['control'] and row['status'] == 'ran':
            lines += ['Control (Candidate A), not ranked:', '', *described(row, options)]
    lines += near_misses(rows)
    lines += phone_lines(checks, options)
    speech_limit = loaded.control['cutting']['vad_max_speech_s']
    lines.append(f'Stop wait: {loaded.overhead:.2f} s fixed overhead (phone) + decode time of the audio not decoded at'
                 ' Stop; it ends when the final text is ready, so inserting the text is not in it. Decode time is a'
                 ' fixed part per Chunk + a part per audio second, the two-part fit by plain least squares (no outlier'
                 f' handling), fitted on {phone_runs.FEWEST_CHUNKS} phone Chunks or more. Extrapolated: both parts'
                 ' scaled by the laptop ratio from a phone-measured configuration with the same encoder. The target must'
                 ' hold on both sets, reported apart: the whole takes within the limit,'
                 ' and the Stops inside a take, at the end of a speech segment (a pause, or a forced cut at the speech'
                 f' limit of {speech_limit:g} s) plus the pad. p95 is nearest-rank. Below 20 Stops the p95 is the'
                 ' maximum; Stops within one take are not independent. Accuracy counts are per Feed size; the public'
                 f' clips are decoded once, at Feed size {FEEDS[0]}, and are the same in all three Feed sizes.'
                 ' Laptop estimate only; no phone run.')
    return '\n'.join(lines) + '\n'


def table(path, ranking, rows):
    ordered = ranking + [row for row in rows if row not in ranking]
    with open(path, 'w', newline='', encoding='utf-8') as destination:
        writer = csv.writer(destination)
        writer.writerow(['rank', 'name', 'status', 'admissible', 'reference_only', 'control', 'near_miss',
                         'meets_target', 'basis', 'timing_unsteady', 'fixed_s', 'rate', 'fit', 'fit_chunks',
                         'fit_shortest_s', 'fit_longest_s', 'outside_fit',
                         'inside_stops', 'inside_median_s', 'inside_p95_s',
                         'whole_takes', 'whole_median_s', 'whole_p95_s', 'release_lacks'])
        for row in ordered:
            wait = row.get('stop_wait', {})
            figures = [wait.get(name, {}).get(field, '') for name in ('inside', 'whole')
                       for field in ('stops', 'median_s', 'p95_s')]
            writer.writerow([ranking.index(row) + 1 if row in ranking else '', row['name'], row['status'],
                             row.get('admissible', ''), row['reference_only'], row['control'],
                             bool(row.get('near_miss')), row['meets_target'], wait.get('basis', ''),
                             row.get('timing_unsteady', ''),
                             *(wait.get(field, '') for field in (*fit_fields(None), 'outside_fit')),
                             *figures, ' '.join(row.get('release_lacks', []))])


def write(loaded, rows, checks):
    ranking = rank(rows, loaded.options)
    named = [row['name'] for row in ranking if row['meets_target']][:2]
    results = {'overhead_s': loaded.overhead, 'incomplete': any(row['status'] != 'ran' for row in rows),
               'named': named, 'ranking': [row['name'] for row in ranking], 'back_test': checks,
               'configurations': rows}
    (loaded.out / 'results.json').write_text(json.dumps(results, indent=1), encoding='utf-8')
    table(loaded.out / 'ranking.csv', ranking, rows)
    (loaded.out / 'comment.md').write_text(comment(loaded, rows, ranking, named, checks), encoding='utf-8')
    print(f'sweep: results.json, ranking.csv and comment.md are in {loaded.out}', file=sys.stderr)


def time_settings(loaded, entries, extras):
    settings, pool = {}, {}
    for entry in usable(entries, extras).values():
        settings.setdefault(entry.recognizer, entry.variant)
    for entry in usable(entries, {}).values():
        pool.update(chunk_pool(loaded.engine, entry.variant, [(audio, FEEDS[0]) for audio in loaded.takes.values()]))
    started = time.monotonic()
    record = laptop_timing.measure(loaded.engine, settings, laptop_timing.chosen(pool, loaded.options.timing_chunks),
                                   report=lambda done: progress(done, started))
    loaded.out.mkdir(parents=True, exist_ok=True)
    (loaded.out / 'timing.json').write_text(json.dumps(record), encoding='utf-8')
    print(f'sweep: timing.json is in {loaded.out}', file=sys.stderr)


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
    p.add_argument('--threads', nargs='+', type=int, default=list(THREADS))
    p.add_argument('--time', action='store_true', help='timing pass only: writes timing.json')
    p.add_argument('--timing-chunks', type=int, default=6,
                   help='Chunks every decode setting is timed on, each twice in a row per repeat')
    p.add_argument('--overhead-seconds', type=float, help='default: median of the phone results')
    p.add_argument('--median-target', type=float, help='Stop wait, seconds; needed without --time')
    p.add_argument('--p95-target', type=float, help='Stop wait, seconds; needed without --time')
    p.add_argument('--max-take-seconds', type=float, help='longest take the target covers; needed without --time')
    p.add_argument('--max-word-rise', type=score.margin, help='accuracy guard margin, percent; needed without --time')
    return p


def arguments(argv):
    p = parser()
    options = p.parse_args(argv)
    missing = ['--' + name.replace('_', '-') for name in TARGETS if getattr(options, name) is None]
    if missing and not options.time:
        p.error('the following arguments are required: ' + ', '.join(missing))
    return options


def main(argv=None, *, backend=None, manifest=MANIFEST, repository=REPOSITORY):
    try:
        options = arguments(argv)
        if backend is None:
            from stop_wait_sweep.replay import SherpaReplay as backend
        loaded = load(options, backend, manifest, repository)
        if options.time:
            time_settings(loaded, *plan(loaded))
        else:
            write(loaded, *run(loaded, *plan(loaded)))
    except Stopped as stopped:
        raise SystemExit(f'Sweep failed: {stopped}.') from None
    except ImportError:
        raise SystemExit('Sweep failed: run it with models/venv/bin/python, which has sherpa-onnx.') from None
    except Exception as error:
        raise SystemExit(f'Sweep failed ({type(error).__name__}): invalid or inaccessible input.') from None
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
