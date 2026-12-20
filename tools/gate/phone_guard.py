#!/usr/bin/env python3

import json
import re
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROTECTED = ('.claude/hooks', '.claude/settings.json', '.codex', '.git', 'checks/git-hooks',
             'AGENTS.md', 'CLAUDE.md')
TOOLS = {'adb', 'fastboot'}
SHELLS = {'sh', 'bash', 'zsh', 'dash', 'ksh'}
SKIP = {'env', 'command', 'exec', 'nohup', 'time', 'builtin', 'sudo', 'doas'}
SKIP_ONE = {'timeout', 'stdbuf', 'nice', 'ionice', 'chrt'}
SEPARATORS = {';', '&&', '||', '|', '|&', '&', '(', ')', ';;', '\n'}
GRADLE_TASK = re.compile(r'(?i)(install|connected|uninstall|device)')
GIT_VALUE = ('--attr-source', '--super-prefix')
GIT_SMUGGLE = re.compile(r'^(?:-c|-C|--config-env(?:=.*)?|--exec-path(?:=.*)?|--git-dir(?:=.*)?|--work-tree(?:=.*)?|--namespace(?:=.*)?)$')
READ_ONLY = 'harness files are read-only; edit their sources in tools/gate, the owner installs them'
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?\n)?\2[ \t]*(?=\n|$)", re.S)


HELP = '''usage: phone-guard.sh < HOOK_EVENT.json

Claude and Codex pre-tool hook: blocks direct adb or fastboot, Gradle device tasks, git options that run
programs outside the sandbox, and edits of installed harness files.

Exit status: 0 the call may run; 2 blocked, the reason on stderr.'''


def deny(reason):
    print('phone-guard: ' + reason, file=sys.stderr)
    return 2


def simple_commands(command):

    command = HEREDOC.sub('', command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|()')
    lexer.whitespace = ' \t\r'
    lexer.whitespace_split = True
    lexer.commenters = ''
    try:
        tokens = list(lexer)
    except ValueError:

        tokens = re.split(r'[\s;&|()]+', command)
    current = []
    for token in tokens:
        if token in SEPARATORS:
            if current:
                yield current
            current = []
            continue
        for index, part in enumerate(token.split('\n')):
            if index and current:
                yield current
                current = []
            if part:
                current.append(part)
    if current:
        yield current


def head(words):

    words = list(words)
    while words:
        first = words[0].lstrip('`$').strip()
        base = first.rsplit('/', 1)[-1]
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=.*', first) or base in SKIP:
            words.pop(0)
        elif base in SKIP_ONE:
            words.pop(0)
            if words and words[0].startswith('-') and len(words) > 1:
                words.pop(0)
            if words:
                words.pop(0)
        elif base == 'xargs':
            words.pop(0)
            while words and words[0].startswith('-'):
                words.pop(0)
        else:
            words[0] = first
            return words
    return words


def git_globals(words):

    options = []
    while words and words[0].startswith('-'):
        options.append(words[0])
        words = words[2:] if words[0] in GIT_VALUE else words[1:]
    return options


def gradle_tasks(words):
    filter_next = False
    for word in words:
        if filter_next:
            filter_next = False
        elif word == '--tests':
            filter_next = True
        elif not word.startswith('-'):
            yield word


def invokes_tool(command):
    for raw in simple_commands(command):
        words = head(raw)
        if not words:
            continue
        base = words[0].rsplit('/', 1)[-1]
        if base == 'git':
            env = [w for w in raw[:len(raw) - len(words)] if re.match(r'GIT_\w*=', w)]
            if env or any(GIT_SMUGGLE.match(w) for w in git_globals(words[1:])):
                return 'git with -c/-C/--exec-path/--git-dir or GIT_* environment is not allowed; plain git only'
        if base in TOOLS:
            return 'direct adb/fastboot is not allowed; use the phone command named in AGENTS.md'
        if base in SHELLS and '-c' in words:
            inner = words[words.index('-c') + 1:]
            if inner and (reason := invokes_tool(inner[0])):
                return reason
        if base in ('gradlew', 'gradle') and any(GRADLE_TASK.search(w) for w in gradle_tasks(words[1:])):
            return 'Gradle device tasks talk to adb; build on the host, then install with the phone command named in AGENTS.md'
    return None


def protected(path, cwd):
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = cwd / candidate
    for target in (candidate.absolute(), candidate.resolve()):
        for relative in PROTECTED:
            gate = ROOT / relative
            if target == gate or gate in target.parents:
                return True
    return False


def check(event):
    tool = event.get('tool_name')
    args = event.get('tool_input')
    if not isinstance(args, dict):
        return deny('invalid hook input')
    cwd = Path(event.get('cwd') or ROOT).resolve()
    if tool in ('Bash', 'exec_command'):
        command = args.get('command', args.get('cmd'))
        if isinstance(command, list):
            command = ' '.join(shlex.quote(str(c)) for c in command)
        if not isinstance(command, str) or not command.strip():
            return deny('missing shell command')
        reason = invokes_tool(command)
        return deny(reason) if reason else 0
    if tool in ('Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
        path = args.get('file_path', args.get('notebook_path'))
        if not isinstance(path, str) or not path:
            return deny('missing edit path')
        return deny(READ_ONLY) if protected(path, cwd) else 0
    if tool == 'apply_patch':
        patch = args.get('command', args.get('patch'))
        if not isinstance(patch, str):
            return deny('missing patch')
        paths = re.findall(r'^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$', patch, re.M)
        if any(protected(p, cwd) for p in paths):
            return deny(READ_ONLY)
        return 0
    return 0


def main():
    if sys.argv[1:] in (['-h'], ['--help']):
        print(HELP)
        return 0
    try:
        event = json.load(sys.stdin)
        return check(event) if isinstance(event, dict) else deny('invalid hook input')
    except (ValueError, OSError, TypeError) as error:
        return deny('cannot validate hook input: ' + str(error))


if __name__ == '__main__':
    sys.exit(main())
