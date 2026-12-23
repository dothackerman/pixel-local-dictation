#!/usr/bin/env python3

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'checks'))
from kotlin_source import app_sources

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = ('App source rule: an exception message is fixed text. It covers exceptions the app constructs or throws, error, '
               'require, check, their not-null forms, assert and TODO, and an exception class of the app that overrides its '
               'message. Device tests and host tests are not app sources.')
EXIT_STATUS = 'Exit status: 0 no problem; 1 problems, one per line on stderr.'
FIXED, TEMPLATE = '""', '"$"'
TOKEN = re.compile(r'''
    (?P<skip>\s+|//[^\n]*)
  | (?P<comment>/\*)
  | (?P<quote>\$*"""|\$*")
  | (?P<char>'(?:\\u[0-9a-fA-F]{4}|\\.|[^\\'\n])')
  | (?P<word>`[^`\n]+`|[^\W\d]\w*)
  | (?P<number>\d\w*(?:\.\d\w*)?)
  | (?P<punct>::|\?\.|->|.)
''', re.VERBOSE | re.DOTALL)
COMMENT_BOUND = re.compile(r'/\*|\*/')
OPEN, CLOSE = ('(', '[', '{'), (')', ']', '}')
EXCEPTION_NAME = re.compile(r'(?=[A-Z])\w*(?:Exception|Error)|Throwable')
TRIMMED = ([], ['.', 'trimIndent', '(', ')'], ['.', 'trimMargin', '(', ')'])
DIRECT = ('error', 'TODO')
MODIFIERS = ('private', 'internal', 'protected', 'public', 'constructor')
OVERRIDDEN = ('message', 'localizedMessage', 'toString', 'getMessage', 'getLocalizedMessage')
LAZY = ('require', 'check', 'requireNotNull', 'checkNotNull', 'assert')


def end_of_comment(text, at):
    depth = 0
    for bound in COMMENT_BOUND.finditer(text, at):
        depth += 1 if bound.group() == '/*' else -1
        if not depth:
            return bound.end()
    return len(text)


def end_of_string(text, quote, streams):
    end = r'(?P<end>"""(?!"))' if quote.group().endswith('"""') else r'(?P<end>")|\\.'
    part = re.compile(end + r'|(?P<open>\$\{)|(?P<name>\$(?=[^\W\d]|`))', re.DOTALL)
    fixed, at = True, quote.end()
    while found := part.search(text, at):
        at = found.end()
        if found['end']:
            return fixed, at
        if found.lastgroup == 'open':
            fixed, at = False, tokenize(text, streams, at, template=True)
        elif found.lastgroup == 'name':
            fixed = False
    return fixed, len(text)


def tokenize(text, streams, at=0, template=False):
    stream, depth = [], 0
    streams.append(stream)
    while at < len(text):
        match = TOKEN.match(text, at)
        value, start, at = match.group(), at, match.end()
        if match.lastgroup == 'comment':
            at = end_of_comment(text, start)
        elif match.lastgroup == 'quote':
            fixed, at = end_of_string(text, match, streams)
            stream.append((FIXED if fixed else TEMPLATE, start))
        elif match.lastgroup != 'skip':
            if template and value == '}' and not depth:
                return at
            depth += {'{': 1, '}': -1}.get(value, 0)
            stream.append((value, start))
    return at


def arguments(values, opening):
    found, current, depth = [], [], 0
    for at in range(opening, len(values)):
        value = values[at]
        depth += 1 if value in OPEN else -1 if value in CLOSE else 0
        if not depth:
            return [argument for argument in [*found, current] if argument], at + 1
        if depth == 1 and value == ',':
            found, current = [*found, current], []
        elif at > opening:
            current.append(value)
    return [*found, current], len(values)


def is_fixed(expression):
    return expression[:1] == [FIXED] and expression[1:] in TRIMMED


def closing(values, opening):
    return arguments(values, opening)[1]


def unnamed(argument):
    return argument[2:] if argument[1:2] == ['='] else argument


def is_fixed_lambda(expression):
    return expression[:1] == ['{'] and expression[-1:] == ['}'] and is_fixed(expression[1:-1])


def is_kotlin_call(values, at):
    before = values[max(at - 2, 0):at]
    if before[-1:] in (['.'], ['?.']):
        return before[:1] == ['kotlin']
    return before[-1:] != ['fun']


def is_exception(name, ours):
    return name in ours or bool(EXCEPTION_NAME.fullmatch(name))


def past_generics(values, at):
    depth = 0
    while at < len(values):
        depth += {'<': 1, '>': -1}.get(values[at], 0)
        at += 1
        if not depth:
            break
    return at


def class_header(values, at):
    def next_is(*options):
        return at < len(values) and values[at] in options

    name, parents = '', []
    if not next_is(':', '(', '{'):
        name, at = ''.join(values[at:at + 1]), at + 1
    if next_is('<'):
        at = past_generics(values, at)
    while next_is('@', *MODIFIERS):
        at += 2 if values[at] == '@' else 1
    if next_is('('):
        at = closing(values, at)
    while next_is(':', 'extends', ',', '.'):
        at += 1
        parents.append(''.join(values[at:at + 1]))
        at += 1
        if next_is('<'):
            at = past_generics(values, at)
        if next_is('('):
            at = closing(values, at)
    return name, parents, at


def declarations(values):
    for at, value in enumerate(values):
        if value in ('class', 'object') and values[max(at - 1, 0):at] != ['::']:
            name, parents, end = class_header(values, at + 1)
            if values[end:end + 1] == ['{']:
                end = closing(values, end)
            yield name, parents, at, end


def our_exceptions(streams):
    classes = [(name, parents) for values in streams for name, parents, _, _ in declarations(values)]
    ours = set()
    while more := {name for name, parents in classes
                   if name and name not in ours and any(is_exception(parent, ours) for parent in parents)}:
        ours |= more
    return ours


def is_thrown(values, at):
    while at > 1 and values[at - 1] == '.':
        at -= 2
    before = values[max(at - 2, 0):at]
    return before[-1:] == ['throw'] or before == ['throw', 'new']


def refused(values, ours):
    spans = [(start, end) for _, parents, start, end in declarations(values)
             if any(is_exception(parent, ours) for parent in parents)]
    for at, value in enumerate(values):
        inside = any(start <= at < end for start, end in spans)
        before = values[max(at - 1, 0):at]
        if inside and value == 'override' and ''.join(values[at + 2:at + 3]) in OVERRIDDEN:
            yield at
        if before == ['::'] and (value in DIRECT or is_exception(value, ours)):
            yield at
        if values[at + 1:at + 2] != ['('] or before in (['class'], ['fun']):
            continue
        given, after = arguments(values, at + 1)
        if value in DIRECT and is_kotlin_call(values, at):
            if not all(map(is_fixed, map(unnamed, given))):
                yield at
        elif value in LAZY and is_kotlin_call(values, at):
            if values[after:after + 1] == ['{']:
                message = values[after:closing(values, after)]
            elif len(given) == 2:
                message = unnamed(given[1])
            else:
                continue
            if not is_fixed_lambda(message):
                yield at
        elif (is_exception(value, ours) or value[:1].isupper() and is_thrown(values, at)
              or inside and value == 'super'):
            if len(given) == 2:
                given = given[:1]
            if not all(map(is_fixed, given)):
                yield at


def problems(root=ROOT):
    root = Path(root)
    sources = []
    for path in app_sources(root):
        text = path.read_text(encoding='utf-8')
        streams = []
        tokenize(text, streams)
        sources.append((path.relative_to(root).as_posix(), text, streams))
    ours = our_exceptions([[value for value, _ in stream] for _, _, streams in sources for stream in streams])
    found = []
    for name, text, streams in sources:
        offsets = [stream[at][1] for stream in streams for at in refused([value for value, _ in stream], ours)]
        lines = text.split('\n')
        for number in sorted({text.count('\n', 0, offset) + 1 for offset in offsets}):
            found.append(f'{name}:{number}: message not fixed text: {lines[number - 1].strip()}')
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
    print('message guard: ok')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
