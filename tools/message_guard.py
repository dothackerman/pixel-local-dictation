#!/usr/bin/env python3

from enum import Enum
import re
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'checks'))
from kotlin_source import app_sources, run_guard

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = """App source rule: an exception message is one string literal without a template (no $, no joining,
no const). Device tests and host tests are not app sources.

Checked: an exception constructed or thrown, also through a typealias or import alias; error and TODO;
require, check, requireNotNull, checkNotNull and assert; Objects.requireNonNull. An exception class of
the app may carry any values: it passes fixed text to its superclass, does not override message,
localizedMessage or toString, and is not a data class.

Not seen: a labelled lambda; override final val message; a second variable argument to a library
exception; a library exception not named *Exception or *Error that is not thrown directly; a message a
library writes itself; Java assert; reflection."""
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
FAILING_FUNCTIONS = ('error', 'TODO')
PRECONDITIONS = ('require', 'check', 'requireNotNull', 'checkNotNull', 'assert')
JDK_PRECONDITION = 'requireNonNull'
MODIFIERS = ('private', 'internal', 'protected', 'public', 'constructor')
OVERRIDDEN = ('message', 'localizedMessage', 'toString', 'getMessage', 'getLocalizedMessage')


class Literal(Enum):
    FIXED = 'string literal'
    TEMPLATE = 'string template'


class Token(NamedTuple):
    value: str | Literal
    offset: int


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
    kind, at = Literal.FIXED, quote.end()
    while found := part.search(text, at):
        at = found.end()
        if found['end']:
            return kind, at
        if found.lastgroup == 'open':
            kind, at = Literal.TEMPLATE, tokenize(text, streams, at, template=True)
        elif found.lastgroup == 'name':
            kind = Literal.TEMPLATE
    return kind, len(text)


def tokenize(text, streams, at=0, template=False):
    stream, depth = [], 0
    streams.append(stream)
    while at < len(text):
        match = TOKEN.match(text, at)
        value, start, at = match.group(), at, match.end()
        if match.lastgroup == 'comment':
            at = end_of_comment(text, start)
        elif match.lastgroup == 'quote':
            kind, at = end_of_string(text, match, streams)
            stream.append(Token(kind, start))
        elif match.lastgroup != 'skip':
            if template and value == '}' and not depth:
                return at
            depth += {'{': 1, '}': -1}.get(value, 0)
            stream.append(Token(value, start))
    return at


def word(values, at):
    value = values[at] if 0 <= at < len(values) else ''
    return value if isinstance(value, str) else ''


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


def past_brackets(values, opening):
    return arguments(values, opening)[1]


def past_generics(values, at):
    depth = 0
    while at < len(values):
        depth += {'<': 1, '>': -1}.get(word(values, at), 0)
        at += 1
        if not depth:
            break
    return at


def is_fixed(expression):
    return expression[:1] == [Literal.FIXED] and expression[1:] in TRIMMED


def is_fixed_lambda(expression):
    return expression[:1] == ['{'] and expression[-1:] == ['}'] and is_fixed(expression[1:-1])


def is_named(argument):
    return argument[1:2] == ['='] and argument[2:3] != ['=']


def unnamed(argument):
    return argument[2:] if is_named(argument) else argument


def message_arguments(given, named):
    if 'message' in named:
        return [named['message']]
    rest = [unnamed(argument) for argument in given if not (is_named(argument) and argument[0] == 'cause')]
    return rest[:1] if len(given) == 2 else rest


def is_kotlin_call(values, at):
    if word(values, at - 1) in ('.', '?.'):
        return word(values, at - 2) == 'kotlin'
    return word(values, at - 1) != 'fun'


def is_exception(name, ours):
    return name in ours or bool(EXCEPTION_NAME.fullmatch(name))


def qualified(values, at):
    while word(values, at + 1) == '.':
        at += 2
    return at


def type_aliases(values):
    for at, value in enumerate(values):
        if value == 'typealias':
            end = at + 2
            if word(values, end) == '<':
                end = past_generics(values, end)
            yield word(values, at + 1), word(values, qualified(values, end + 1))


def import_aliases(values):
    for at, value in enumerate(values):
        if value == 'import':
            end = qualified(values, at + 1)
            if word(values, end + 1) == 'as':
                yield word(values, end + 2), word(values, end)


def resolve(name, aliases):
    for _ in aliases:
        name = aliases.get(name, name)
    return name


def class_header(values, at):
    def next_is(*options):
        return word(values, at) in options

    name, parents = '', []
    if not next_is(':', '(', '{'):
        name, at = word(values, at), at + 1
    if next_is('<'):
        at = past_generics(values, at)
    while next_is('@', *MODIFIERS):
        at += 2 if next_is('@') else 1
    if next_is('('):
        at = past_brackets(values, at)
    while next_is(':', 'extends', ',', '.'):
        parents.append(word(values, at + 1))
        at += 2
        if next_is('<'):
            at = past_generics(values, at)
        if next_is('('):
            at = past_brackets(values, at)
    return name, parents, at


def declarations(values):
    for at, value in enumerate(values):
        if value in ('class', 'object') and word(values, at - 1) != '::':
            name, parents, end = class_header(values, at + 1)
            if word(values, end) == '{':
                end = past_brackets(values, end)
            yield name, parents, at, end


def our_exceptions(classes):
    ours = set()
    while more := {name for name, parents in classes
                   if name and name not in ours and any(is_exception(parent, ours) for parent in parents)}:
        ours |= more
    return ours


def two_parameter_preconditions(values):
    for at, value in enumerate(values):
        name = word(values, at + 1)
        if value == 'fun' and name in PRECONDITIONS and word(values, at + 2) == '(':
            if sum(':' in argument for argument in arguments(values, at + 2)[0]) == 2:
                yield name


def is_thrown(values, at):
    while word(values, at - 1) == '.':
        at -= 2
    return word(values, at - 1) == 'throw' or (word(values, at - 1), word(values, at - 2)) == ('new', 'throw')


def refused_positions(values, aliases, ours, paired):
    spans = [(start, end) for _, parents, start, end in declarations(values)
             if any(is_exception(resolve(parent, aliases), ours) for parent in parents)]
    yield from (start for start, _ in spans if word(values, start - 1) == 'data')
    for at in range(len(values)):
        name = resolve(word(values, at), aliases)
        inside = any(start <= at < end for start, end in spans)
        before = word(values, at - 1)
        if inside and name == 'override' and word(values, at + 2) in OVERRIDDEN:
            yield at
        if before == '::' and (name in FAILING_FUNCTIONS or name not in ours and is_exception(name, ours)):
            yield at
        opening = past_generics(values, at + 1) if word(values, at + 1) == '<' else at + 1
        if word(values, opening) != '(' or before in ('class', 'fun'):
            continue
        given, after = arguments(values, opening)
        named = {argument[0]: argument[2:] for argument in given if is_named(argument)}
        if name in FAILING_FUNCTIONS and is_kotlin_call(values, at):
            if not all(map(is_fixed, map(unnamed, given))):
                yield at
        elif name in PRECONDITIONS and is_kotlin_call(values, at) or name == JDK_PRECONDITION:
            if word(values, after) == '{':
                message = values[after:past_brackets(values, after)]
            elif 'lazyMessage' in named:
                message = named['lazyMessage']
            elif len(given) == 2:
                message = unnamed(given[1])
                if name in paired and message[:1] != ['{'] and '::' not in message:
                    continue
            else:
                continue
            if not (is_fixed_lambda(message) or name == JDK_PRECONDITION and is_fixed(message)):
                yield at
        elif (name not in ours and (is_exception(name, ours) or name[:1].isupper() and is_thrown(values, at))
              or inside and name == 'super'):
            if not all(map(is_fixed, message_arguments(given, named))):
                yield at


def problems(root=ROOT):
    root = Path(root)
    sources = []
    for path in app_sources(root):
        text = path.read_text(encoding='utf-8')
        streams = []
        tokenize(text, streams)
        values = [[token.value for token in stream] for stream in streams]
        sources.append((path.relative_to(root).as_posix(), text, streams, values))
    typealiases = dict(pair for *_, values in sources for stream in values for pair in type_aliases(stream))
    aliases = [{**typealiases, **dict(pair for stream in values for pair in import_aliases(stream))}
               for *_, values in sources]
    ours = our_exceptions([(name, [resolve(parent, names) for parent in parents])
                           for (*_, values), names in zip(sources, aliases)
                           for stream in values for name, parents, _, _ in declarations(stream)])
    paired = {name for *_, values in sources for stream in values for name in two_parameter_preconditions(stream)}
    found = []
    for (name, text, streams, values), names in zip(sources, aliases):
        offsets = [stream[at].offset for stream, plain in zip(streams, values)
                   for at in refused_positions(plain, names, ours, paired)]
        lines = text.split('\n')
        for number in sorted({text.count('\n', 0, offset) + 1 for offset in offsets}):
            found.append(f'{name}:{number}: message not fixed text: {lines[number - 1].strip()}')
    return found


def main():
    return run_guard('message', DESCRIPTION, problems)


if __name__ == '__main__':
    raise SystemExit(main())
