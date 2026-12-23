import argparse
from pathlib import Path
import re
import sys

TEST_SOURCES = ('test', 'androidTest')
EXIT_STATUS = 'Exit status: 0 no problem; 1 problems, one per line on stderr.'


def run_guard(name, description, problems, arguments=None):
    if (sys.argv[1:] if arguments is None else arguments) in (['-h'], ['--help']):
        argparse.ArgumentParser(description=description, epilog=EXIT_STATUS,
                                formatter_class=argparse.RawDescriptionHelpFormatter).print_help()
        return 0
    found = problems()
    if found:
        print('\n'.join(found), file=sys.stderr)
        return 1
    print(f'{name} guard: ok')
    return 0


def app_sources(root):
    for source in sorted((Path(root) / 'app/src').iterdir()):
        if not source.name.startswith(TEST_SOURCES):
            yield from (path for path in sorted(source.rglob('*')) if path.suffix in ('.kt', '.java'))


def code(source):
    blank = lambda match: re.sub(r'[^\n]', ' ', match.group(0))
    return re.sub(r'(?<![:"\w])//[^\n]*', '', re.sub(r'/\*.*?\*/', blank, source, flags=re.S))
