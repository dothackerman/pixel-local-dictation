#!/usr/bin/env python3

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'checks'))
from kotlin_source import app_sources, code, run_guard

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = 'App source rule: only the diagnostics module logs. Device tests and host tests are not app sources.'
DIAGNOSTICS = 'app/src/main/kotlin/ch/og/dictation/diagnostics/Diagnostics.kt'

RULES = {name: re.compile(pattern) for name, pattern in {
    'Android log': (r'\bandroid\.util\.(?:Log|Slog|EventLog)\b|(?<![\w.])(?:Log|Slog|EventLog)\s*(?:\.|::)|'
                    r'\bjava\.util\.logging\b'),
    'console output': r'(?<!\bLog\.)\bprintln\b|\bprint\s*\(|\bSystem\s*\.\s*(?:out|err)\b',
    'printStackTrace': r'\bprintStackTrace\b',
}.items()}


def problems(root=ROOT):
    root = Path(root)
    found = []
    for path in app_sources(root):
        name = path.relative_to(root).as_posix()
        if name == DIAGNOSTICS:
            continue
        text = path.read_text(encoding='utf-8')
        for number, (line, original) in enumerate(zip(code(text).splitlines(), text.splitlines()), 1):
            found += [f'{name}:{number}: {rule}: {original.strip()}'
                      for rule, pattern in RULES.items() if pattern.search(line)]
    return found


def main():
    return run_guard('log', DESCRIPTION, problems)


if __name__ == '__main__':
    raise SystemExit(main())
