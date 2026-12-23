#!/usr/bin/env python3

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'checks'))
from kotlin_source import code

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = 'App source rule: only the diagnostics module logs. Device tests and host tests are not app sources.'
EXIT_STATUS = 'Exit status: 0 no problem; 1 problems, one per line on stderr.'
DIAGNOSTICS = 'app/src/main/kotlin/ch/og/dictation/diagnostics/Diagnostics.kt'
TEST_SOURCES = ('test', 'androidTest')

RULES = {name: re.compile(pattern) for name, pattern in {
    'Android log': (r'\bandroid\.util\.(?:Log|Slog|EventLog)\b|(?<![\w.])(?:Log|Slog|EventLog)\s*(?:\.|::)|'
                    r'\bjava\.util\.logging\b'),
    'console output': r'(?<!\bLog\.)\bprintln\b|\bprint\s*\(|\bSystem\s*\.\s*(?:out|err)\b',
    'printStackTrace': r'\bprintStackTrace\b',
}.items()}


def problems(root=ROOT):
    root = Path(root)
    found = []
    for source in sorted((root / 'app/src').iterdir()):
        if source.name.startswith(TEST_SOURCES):
            continue
        for path in sorted(source.rglob('*')):
            name = path.relative_to(root).as_posix()
            if path.suffix not in ('.kt', '.java') or name == DIAGNOSTICS:
                continue
            text = path.read_text(encoding='utf-8')
            for number, (line, original) in enumerate(zip(code(text).splitlines(), text.splitlines()), 1):
                found += [f'{name}:{number}: {rule}: {original.strip()}'
                          for rule, pattern in RULES.items() if pattern.search(line)]
    return found


def main():
    if sys.argv[1:] in (['-h'], ['--help']):
        argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                                formatter_class=argparse.RawDescriptionHelpFormatter).print_help()
        return 0
    found = problems()
    if found:
        print('\n'.join(found), file=sys.stderr)
        return 1
    print('log guard: ok')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
