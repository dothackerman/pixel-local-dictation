#!/usr/bin/env python3

from enum import Enum
import re
import sys
from itertools import chain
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

Refused though they may be harmless:
- a class named *Exception or *Error counts as an exception even when it is none
- override val message = "fixed" in an exception class
- a data object exception

Not seen:
- a labelled lambda
- a second variable argument to a library exception
- a library exception not named *Exception or *Error that is not thrown directly
- a message a library writes itself
- a Java getMessage() override (the app has no Java)
- Java assert
- reflection"""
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
MODIFIERS = ('public', 'private', 'internal', 'protected', 'open', 'final', 'abstract', 'sealed', 'data', 'inner', 'expect',
             'actual', 'external', 'override', 'lateinit', 'const')
ENDS_HEADER = ('class', 'object', 'interface', 'fun', 'val', 'var', 'typealias', 'import', ';', '{', *CLOSE)
MEMBER_KEYWORDS = ('val', 'var', 'fun')
OVERRIDDEN = ('message', 'localizedMessage', 'toString', 'getMessage', 'getLocalizedMessage')


class Literal(Enum):
    FIXED = 'string literal'
    TEMPLATE = 'string template'


class Token(NamedTuple):
    value: str | Literal
    offset: int


class Facts(NamedTuple):
    aliases: dict
    own_exceptions: set
    own_packages: set
    own_two_parameter_preconditions: set


class Call(NamedTuple):
    at: int
    name: str
    given: list
    after: int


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
    name = word(values, at) if word(values, at) not in (':', '(', '{') else ''
    parents, brackets, angles, listing = [], 0, 0, False
    while at < len(values):
        value = word(values, at)
        if not brackets and not angles:
            if value in ENDS_HEADER:
                break
            listing = value == ':' or listing and value != 'where'
            if listing and value.isidentifier():
                parents.append(value)
        brackets += 1 if value in ('(', '[') else -1 if value in (')', ']') else 0
        if not brackets:
            angles += {'<': 1, '>': -1}.get(value, 0)
        at += 1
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


def packages(values):
    for at, value in enumerate(values):
        if value == 'package':
            yield '.'.join(word(values, part) for part in range(at + 1, qualified(values, at + 1) + 1, 2))


def qualifier(values, at):
    parts = []
    while word(values, at - 1) == '.':
        at -= 2
        parts.insert(0, word(values, at))
    return '.'.join(parts)


def is_thrown(values, at):
    while word(values, at - 1) == '.':
        at -= 2
    return word(values, at - 1) == 'throw' or (word(values, at - 1), word(values, at - 2)) == ('new', 'throw')


def is_of_another_package(values, at, facts):
    path = qualifier(values, at)
    return path[:1].islower() and not any(path == own or path.startswith(own + '.') for own in facts.own_packages)


def is_own_exception(values, at, name, facts):
    return name in facts.own_exceptions and not is_of_another_package(values, at, facts)


def exception_classes(values, facts):
    return [(start, end) for _, parents, start, end in declarations(values)
            if any(is_exception(resolve(parent, facts.aliases), facts.own_exceptions) for parent in parents)]


def modifiers_before(values, at):
    while at > 0:
        if word(values, at - 1) in MODIFIERS:
            at -= 1
            yield word(values, at)
        elif word(values, at - 2) == '@':
            at -= 2
        else:
            return


def calls(values, facts):
    for at in range(len(values)):
        opening = past_generics(values, at + 1) if word(values, at + 1) == '<' else at + 1
        if word(values, opening) == '(' and word(values, at - 1) not in ('class', 'fun'):
            yield Call(at, resolve(word(values, at), facts.aliases), *arguments(values, opening))


def data_exception_classes(values, spans):
    return [start for start, _ in spans if 'data' in modifiers_before(values, start)]


def overridden_exception_messages(values, spans):
    for start, end in spans:
        for at in range(start, min(end, len(values))):
            if values[at] != 'override':
                continue
            member = at + 1
            while word(values, member) in MODIFIERS:
                member += 1
            if word(values, member) in MEMBER_KEYWORDS and word(values, member + 1).strip('`') in OVERRIDDEN:
                yield at


def references_that_pass_a_message(values, facts):
    for at in range(len(values)):
        name = resolve(word(values, at), facts.aliases)
        if word(values, at - 1) == '::' and (name in FAILING_FUNCTIONS or name not in facts.own_exceptions
                                             and is_exception(name, facts.own_exceptions)):
            yield at


def computed_failing_function_messages(values, found_calls):
    for call in found_calls:
        if call.name in FAILING_FUNCTIONS and is_kotlin_call(values, call.at):
            if not all(map(is_fixed, map(unnamed, call.given))):
                yield call.at


def computed_precondition_messages(values, found_calls, facts):
    for call in found_calls:
        jdk = call.name == JDK_PRECONDITION
        if not (jdk or call.name in PRECONDITIONS and is_kotlin_call(values, call.at)):
            continue
        named = {argument[0]: argument[2:] for argument in call.given if is_named(argument)}
        if word(values, call.after) == '{':
            message = values[call.after:past_brackets(values, call.after)]
        elif 'lazyMessage' in named:
            message = named['lazyMessage']
        elif len(call.given) == 2:
            message = unnamed(call.given[1])
            if call.name in facts.own_two_parameter_preconditions and message[:1] != ['{'] and '::' not in message:
                continue
        else:
            continue
        if not (is_fixed_lambda(message) or jdk and is_fixed(message)):
            yield call.at


def computed_exception_messages(values, found_calls, spans, facts):
    for call in found_calls:
        constructs = not is_own_exception(values, call.at, call.name, facts) and (
            is_exception(call.name, facts.own_exceptions) or call.name[:1].isupper() and is_thrown(values, call.at))
        delegates = call.name == 'super' and any(start <= call.at < end for start, end in spans)
        if constructs or delegates:
            named = {argument[0]: argument[2:] for argument in call.given if is_named(argument)}
            if not all(map(is_fixed, message_arguments(call.given, named))):
                yield call.at


def refused_positions(values, facts):
    spans = exception_classes(values, facts)
    found_calls = list(calls(values, facts))
    return chain(data_exception_classes(values, spans),
                 overridden_exception_messages(values, spans),
                 references_that_pass_a_message(values, facts),
                 computed_failing_function_messages(values, found_calls),
                 computed_precondition_messages(values, found_calls, facts),
                 computed_exception_messages(values, found_calls, spans, facts))


def problems(root=ROOT):
    root = Path(root)
    sources = []
    for path in app_sources(root):
        text = path.read_text(encoding='utf-8')
        streams = []
        tokenize(text, streams)
        values = [[token.value for token in stream] for stream in streams]
        sources.append((path.relative_to(root).as_posix(), text, streams, values))
    every_stream = [stream for *_, values in sources for stream in values]
    typealiases = dict(pair for stream in every_stream for pair in type_aliases(stream))
    aliases = [{**typealiases, **dict(pair for stream in values for pair in import_aliases(stream))}
               for *_, values in sources]
    own_exceptions = our_exceptions([(name, [resolve(parent, names) for parent in parents])
                                     for (*_, values), names in zip(sources, aliases)
                                     for stream in values for name, parents, _, _ in declarations(stream)])
    own_packages = {name for stream in every_stream for name in packages(stream)}
    preconditions = {name for stream in every_stream for name in two_parameter_preconditions(stream)}
    found = []
    for (name, text, streams, values), names in zip(sources, aliases):
        facts = Facts(names, own_exceptions, own_packages, preconditions)
        offsets = [stream[at].offset for stream, plain in zip(streams, values)
                   for at in refused_positions(plain, facts)]
        lines = text.split('\n')
        for number in sorted({text.count('\n', 0, offset) + 1 for offset in offsets}):
            found.append(f'{name}:{number}: message not fixed text: {lines[number - 1].strip()}')
    return found


def main():
    return run_guard('message', DESCRIPTION, problems)


if __name__ == '__main__':
    raise SystemExit(main())
