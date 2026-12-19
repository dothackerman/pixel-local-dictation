#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab_receipts import generations

ROTATION_STEPS = {'A2', 'A3'}
DESCRIPTION = 'Summarize a pulled Guided check: each step\'s outcome and the rotation evidence.'
EXIT_STATUS = 'Exit status: 0 prints the summary; 1 unreadable or invalid receipts; 2 wrong usage.'


def load(path):
    with open(path, encoding='utf-8') as handle:
        return [json.loads(line) for line in handle if line.strip()]


def load_trace(path):
    return [row for source in generations(path) for row in load(source)]


def checks(rows):
    final = {}
    for row in rows:
        if row['observation'] == 'retry':
            continue
        final[row['step']] = row
    lines = []
    for step in sorted(final, key=lambda s: (s[0], int(''.join(c for c in s[1:] if c.isdigit())), s)):
        row = final[step]
        if row['observation'] != 'done':
            lines.append(f"{step} {row['observation']} - {row.get('title', '')}")
            continue
        for item in row['answers']:
            lines.append(f"{item['id']} {item['answer']} - {row['title']}: {item['text']}")
    return lines


RETENTION = {'ELIGIBLE', 'PASSWORD', 'NO_LEARNING', 'UNCLASSIFIABLE', 'NO_EDITOR'}


def editors(window):
    seen = [e['retention'] for e in window if e['event'] == 'INPUT_START_DONE' and e.get('retention') in RETENTION]
    return ', editors: ' + ' > '.join(seen) if seen else ''


def rotations(rows, trace):
    final = {r['step']: r for r in rows if r['observation'] != 'retry'}
    out = []
    for step in sorted(final):
        row = final[step]
        if step not in ROTATION_STEPS:
            continue
        events = sorted((e for e in trace if e.get('run') == row['run']), key=lambda e: e['ns'])
        if not events:
            out.append(f"{step}: no trace rows (traceComplete {str(row['traceComplete']).lower()})")
            continue
        moments, last = [], {}
        for i, e in enumerate(events):
            if 'rotations' not in e:
                continue
            who = (e.get('process'), e.get('service'))
            if who not in last:
                last[who] = e['rotations'] if e['event'] == 'SERVICE_ATTACH' else 0
            if e['rotations'] > last[who]:
                moments.append(i)
            last[who] = e['rotations']
        for n, start in enumerate(moments, 1):
            end = moments[n] if n < len(moments) else len(events)
            window = events[start:end]
            t0 = window[0]['ns']
            ms = lambda e: round((e['ns'] - t0) / 1_000_000)
            shown = next((e for e in window if e['event'] == 'WINDOW_SHOWN'), None)
            hidden = next((e for e in window if shown and e['event'] == 'WINDOW_HIDDEN' and e['ns'] > shown['ns']), None)
            silenced = any(e['event'] == 'HOLD_SILENCED' for e in window)
            hold = next(((e, name) for e in window for key, name in (
                ('HOLD_SETTLED', 'settled'), ('HOLD_GAP_EXPIRED', 'gap expired'),
                ('HOLD_SILENCED', 'interrupted (silenced)')) if e['event'] == key), None)
            if hold is None:
                hold_text = 'no outcome'
            elif hold[1].startswith('interrupted'):
                hold_text = hold[1]
            else:
                hold_text = f'{hold[1]} +{ms(hold[0])} ms'
            out.append(f"{step} rotation {n}: panel shown " + (f'+{ms(shown)} ms' if shown else 'never') +
                       ', late hide ' + (f'+{round((hidden["ns"] - shown["ns"]) / 1_000_000)} ms after shown' if hidden else 'none') +
                       f", capture silenced: {'yes' if silenced else 'no'}, hold: {hold_text}" + editors(window))
    return out


def summarize(rows, trace):
    return {'checks': checks(rows), 'rotations': rotations(rows, trace)}


def main(argv):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('visit', help='guided-visit-<id>.jsonl')
    parser.add_argument('trace', nargs='?',
                        help='rotation-probe.jsonl; a pulled rotation-probe.prev.jsonl beside it is read too')
    args = parser.parse_args(argv)
    result = summarize(load(args.visit), load_trace(args.trace) if args.trace else [])
    print('\n'.join(result['checks']))
    if result['rotations']:
        print('\nSignal rotation (settle/gap evidence)')
        print('\n'.join(result['rotations']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
