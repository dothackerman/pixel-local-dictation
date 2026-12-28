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
DESCRIPTION = ('Stop-wait sweep on the laptop: a grid of minimum chunk length, beam width, encoder quantisation and\n'
               'threads, with and without the dictionary, each scored by the accuracy guard against Candidate A on\n'
               'the same audio, with an estimated Stop wait. Writes runs/, results.json, ranking.csv and comment.md\n'
               'into the gitignored corpus; no transcript text in the last three. A restart reuses the decodes in\n'
               'cache/; native.log holds what sherpa-onnx prints. Laptop ratios come from timing.json only: --time\n'
               'writes it, decodes no text and ranks nothing; run it on an idle laptop. Needs sherpa-onnx: run it with\n'
               'models/venv/bin/python. Thresholds have no default; @FILE reads arguments, one per line.')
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
    paths = 0 if v['decoding']['method'] == 'greedy_search' else v['decoding']['max_active_paths']
    return Group(v['model'], paths, bool(v['hotwords']['file']), v['threads'])


def encoder_of(artifacts):
    return frozenset(digest for name, digest in artifacts.items() if 'encoder' in name.rsplit('/', 1)[-1])


def nearest(entry, other):
    return (other.group.dictionary != entry.group.dictionary, (other.group.paths == 0) != (entry.group.paths == 0),
            abs(other.group.paths - entry.group.paths), abs(other.group.threads - entry.group.threads),
            other.variant['name'])


def decode_times(entries, phone, timing):
    present = {name: entry for name, entry in entries.items() if not entry.absent}
    measured = {name: stop_wait.fit(phone.chunks(entry.phone_key))
                for name, entry in present.items() if phone.chunks(entry.phone_key)}
    result = {}
    for name, entry in present.items():
        timed = entry.recognizer in timing
        same = [other for other in measured if entry.encoder and entries[other].encoder == entry.encoder]
        if name in measured:
            result[name] = measured[name], PHONE
        elif not same:
            result[name] = stop_wait.fit(timing.pairs(entry.recognizer)) if timed else None, WITHOUT
        else:
            known = [other for other in same if entries[other].recognizer in timing]
            decode = None
            if timed and known:
                reference = min(known, key=lambda other: nearest(entry, entries[other]))
                ratio = timing.total(entry.recognizer) / timing.total(entries[reference].recognizer)
                decode = measured[reference].scaled(ratio)
            result[name] = decode, EXTRAPOLATED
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
                                   None if absent else phone_runs.key(v, artifacts), encoder_of(artifacts),
                                   None if absent else recognizer_key(loaded.engine, v, artifacts))
    check(loaded, entries)
    return entries


def check(loaded, entries):
    for language, reference in [*loaded.references.values(), *loaded.clip_references.values()]:
        score.score_text(reference, reference, language, loaded.terms)
    if not any(loaded.phone.chunks(entry.phone_key) for entry in entries.values() if not entry.absent):
        raise Stopped('no phone-measured decode cost for any configuration in this run')
    v, takes = loaded.control, loaded.takes.values()
    longest = loaded.options.max_take_seconds
    cuts = [loaded.engine.cuts(v, audio, FEEDS[0]) for audio in takes]
    if not any(stop_wait.inside_stops(found, v['cutting']['pad_s'], longest)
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
    times = decode_times(entries, loaded.phone, loaded.timing)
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
        decode_time, basis = times[name]
        model = decode_time and stop_wait.WaitModel(decode_time, loaded.overhead, v['post']['skip_silent_chunks'])
        recorded = [engine.cuts(v, audio, FEEDS[0]) for audio in loaded.takes.values()]
        row['stop_wait'] = dict(stop_wait.estimate(recorded, v['cutting']['pad_s'], options.max_take_seconds, model),
                                basis=basis, fixed_s=decode_time and decode_time.fixed,
                                rate=decode_time and decode_time.rate)
        row['timing_unsteady'] = entry.recognizer in loaded.timing and loaded.timing.unsteady(entry.recognizer)
    dictionary_effects(entries, rows, totals)
    return rows, back_tests(loaded, entries, times)


def back_tests(loaded, entries, times):
    found = {}
    for name, entry in entries.items():
        if entry.absent or entry.phone_key in found or times[name][1] != PHONE:
            continue
        takes, not_replayed = loaded.phone.takes(entry.phone_key)
        model = stop_wait.WaitModel(times[name][0], loaded.overhead, True)
        found[entry.phone_key] = dict(stop_wait.back_test(takes, model, loaded.options.max_take_seconds),
                                      configuration=label(entry.group), not_replayed=not_replayed)
    return list(found.values())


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
    if wait['rate'] is not None:
        lines.append(f"- decode time per Chunk: {wait['fixed_s']:.3f} s + {wait['rate']:.4f} s per audio second")
    if row['timing_unsteady']:
        lines.append(f'- timing repeats of this setting differ by more than {laptop_timing.SPREAD_LIMIT:.0%}')
    lines += [f"- accuracy guard {g['language']}: {g['admissible']} ({g['reason']})" for g in row['guard']]
    effect = row.get('dictionary_effect', {})
    for language in effect.get('languages', []):
        changes = ', '.join(f"{field.replace('_', ' ')} {language['without'][field]} -> {language['with'][field]}"
                            for field in score.GUARD_COUNTS)
        lines.append(f"- dictionary off -> on at Feed size {effect['feed']}, {language['language']}: {changes}")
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


def back_test_lines(found, options):
    lines = ['Back-test, estimate minus measured Stop wait (the phone takes replayed through the wait model, decode'
             ' time fitted on the same runs):']
    for test in found:
        parts = []
        for name, title in (('all', 'all takes'), ('within_limit', f'takes up to {options.max_take_seconds:g} s')):
            part = test[name]
            figures = (f"median {part['median_s']:+.2f} s, smallest {part['smallest_s']:+.2f} s,"
                       f" largest {part['largest_s']:+.2f} s" if part['count'] else 'nothing to compare')
            parts.append(f"{title} ({part['count']}): {figures}")
        left = f"; {test['not_replayed']} takes without a replayable timeline" if test['not_replayed'] else ''
        lines.append(f"- {test['configuration']}: {'; '.join(parts)}{left}")
    return lines + ([] if found else ['- no phone-measured configuration in this run']) + ['']


def timing_lines(rows, timing):
    if not timing.settings:
        return ['No timing pass yet (--time): a configuration the phone did not measure has no estimate.']
    loads = timing.loads()
    lines = [f'Laptop ratios: timing pass over {len(timing.chunks)} Chunks, {laptop_timing.REPEATS} repeats, smallest'
             f' time per Chunk, load average {min(loads):.1f} to {max(loads):.1f}.']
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


def comment(loaded, rows, ranking, named, back_test):
    options = loaded.options
    target = (f'median <= {options.median_target:g} s, p95 <= {options.p95_target:g} s,'
              f' takes up to {options.max_take_seconds:g} s')
    by_name = {row['name']: row for row in rows}
    skipped = [row for row in rows if row['status'] != 'ran']
    lines = ['## Stop-wait sweep (#155)', '']
    found = f"{', '.join(named)} ({target})" if named else f'No configuration meets the target ({target})'
    lines.append(f'Verdict: {found}. {threads_line(rows)}')
    lines.append(f'{len(rows)} configurations, {len(rows) - len(skipped)} ran. Accuracy guard: against Candidate A'
                 f' on the same audio, word errors at most {options.max_word_rise:g}% worse.')
    if skipped:
        reasons = sorted({row['status'] for row in skipped})
        lines.append(f'The grid was incomplete, {len(skipped)} configurations: ' + '; '.join(reasons) + '.')
    lines += [*timing_lines(rows, loaded.timing), '']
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
    lines += back_test_lines(back_test, options)
    speech_limit = loaded.control['cutting']['vad_max_speech_s']
    lines.append(f'Stop wait: {loaded.overhead:.2f} s fixed overhead (phone) + decode time of the audio not decoded at'
                 ' Stop; decode time is a fixed part per Chunk + a part per audio second, fitted on the phone Chunks.'
                 ' Extrapolated: both parts scaled by the laptop ratio from a phone-measured configuration with the'
                 ' same encoder. The target must hold on both sets, reported apart: the whole takes within the limit,'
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
                         'meets_target', 'basis', 'timing_unsteady', 'fixed_s', 'rate',
                         'inside_stops', 'inside_median_s', 'inside_p95_s',
                         'whole_takes', 'whole_median_s', 'whole_p95_s', 'release_lacks'])
        for row in ordered:
            wait = row.get('stop_wait', {})
            figures = [wait.get(name, {}).get(field, '') for name in ('inside', 'whole')
                       for field in ('stops', 'median_s', 'p95_s')]
            writer.writerow([ranking.index(row) + 1 if row in ranking else '', row['name'], row['status'],
                             row.get('admissible', ''), row['reference_only'], row['control'],
                             bool(row.get('near_miss')), row['meets_target'], wait.get('basis', ''),
                             row.get('timing_unsteady', ''), wait.get('fixed_s', ''), wait.get('rate', ''),
                             *figures, ' '.join(row.get('release_lacks', []))])


def write(loaded, rows, back_test):
    ranking = rank(rows, loaded.options)
    named = [row['name'] for row in ranking if row['meets_target']][:2]
    results = {'overhead_s': loaded.overhead, 'incomplete': any(row['status'] != 'ran' for row in rows),
               'named': named, 'ranking': [row['name'] for row in ranking], 'back_test': back_test,
               'configurations': rows}
    (loaded.out / 'results.json').write_text(json.dumps(results, indent=1), encoding='utf-8')
    table(loaded.out / 'ranking.csv', ranking, rows)
    (loaded.out / 'comment.md').write_text(comment(loaded, rows, ranking, named, back_test), encoding='utf-8')
    print(f'sweep: results.json, ranking.csv and comment.md are in {loaded.out}', file=sys.stderr)


def time_settings(loaded, entries):
    settings, pool = {}, {}
    for entry in entries.values():
        if entry.absent:
            continue
        settings.setdefault(entry.recognizer, entry.variant)
        for audio in loaded.takes.values():
            for chunk in spoken(loaded.engine, entry.variant, audio, FEEDS[0]):
                pool[loaded.engine.key(chunk.audio).hex()] = chunk.audio, chunk.end - chunk.start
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
    p.add_argument('--timing-chunks', type=int, default=12, help='Chunks every decode setting is timed on')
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
        if options.time:
            time_settings(loaded, plan(loaded))
        else:
            write(loaded, *run(loaded, plan(loaded)))
    except Stopped as stopped:
        raise SystemExit(f'Sweep failed: {stopped}.') from None
    except ImportError:
        raise SystemExit('Sweep failed: run it with models/venv/bin/python, which has sherpa-onnx.') from None
    except Exception as error:
        raise SystemExit(f'Sweep failed ({type(error).__name__}): invalid or inaccessible input.') from None
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
