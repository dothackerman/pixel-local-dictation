#!/usr/bin/env python3

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'checks'))
from kotlin_source import code

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = ('App source rules: clipboard only in the storage package, no process execution, no test-automation\n'
               'shell.')
EXIT_STATUS = 'Exit status: 0 no problem; 1 problems, one per line on stderr.'
SOURCES = ('app/src/main', 'app/src/release', 'app/src/benchmark', 'app/src/androidTest')
STORAGE = tuple(f'{source}/kotlin/ch/og/dictation/storage/' for source in SOURCES[:3])

RULES = {name: re.compile(pattern) for name, pattern in {
    'clipboard service': r'\bCLIPBOARD_SERVICE\b|\bClipboardManager\b',
    'process execution': r'\bProcessBuilder\b|\.\s*exec\s*\(',
    'test-automation shell': (r'\bexecuteShellCommand(Rw|Rwe)?\b|\bUiDevice\b|\badoptShellPermissionIdentity\b|'
                              r'\bgrantRuntimePermission\b|\brevokeRuntimePermission\b'),
}.items()}


EXCEPTIONS = {}


def problems(root=ROOT, exceptions=None):
    root = Path(root)
    exceptions = EXCEPTIONS if exceptions is None else exceptions
    found, used = [], set()
    for source in SOURCES:
        for path in sorted((root / source).rglob('*')):
            name = path.relative_to(root).as_posix()
            if path.suffix not in ('.kt', '.java'):
                continue
            in_storage = name.startswith(STORAGE)
            text = path.read_text(encoding='utf-8')
            for number, (line, original) in enumerate(zip(code(text).splitlines(), text.splitlines()), 1):
                for rule, pattern in RULES.items():
                    if rule == 'clipboard service' and in_storage:
                        continue
                    if not pattern.search(line):
                        continue
                    if rule in exceptions.get(name, {}):
                        used.add((name, rule))
                    else:
                        found.append(f'{name}:{number}: {rule}: {original.strip()}')
    for name in sorted(exceptions):
        for rule, reason in exceptions[name].items():
            if (name, rule) not in used:
                found.append(f'{name}: exception no longer needed: {rule} ({reason})')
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
    print('storage guard: ok')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
