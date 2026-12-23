from pathlib import Path
import re

TEST_SOURCES = ('test', 'androidTest')


def app_sources(root):
    for source in sorted((Path(root) / 'app/src').iterdir()):
        if not source.name.startswith(TEST_SOURCES):
            yield from (path for path in sorted(source.rglob('*')) if path.suffix in ('.kt', '.java'))


def code(source):
    blank = lambda match: re.sub(r'[^\n]', ' ', match.group(0))
    return re.sub(r'(?<![:"\w])//[^\n]*', '', re.sub(r'/\*.*?\*/', blank, source, flags=re.S))
