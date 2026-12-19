#!/usr/bin/env python3
import argparse
import ast
import io
import json
import tokenize
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTION = ('Repository checks: broken relative Markdown links, skill layout, research report folders, and\n'
               'comments in Kotlin or Python.')
EXIT_STATUS = 'Exit status: 0 no problem; 1 problems, one per line on stderr.'
INSTRUCTION_SOURCE = 'tools/gate/AGENTS.md'
VENDORED = ('.agents/skills/', '.claude/skills/', '.claude/agents/', 'app/licenses/')
LINK = re.compile(r'!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)')
FENCE = re.compile(r'^\s*(```|~~~)')
CODE_SPAN = re.compile(r'`[^`\n]*`')
MODEL_INVOCABLE = {'domain-modeling', 'writing-for-agents'}
YAML_LINE_VALUE = r"""(?:"(?:[^"\\\n]|\\.)*"|'(?:[^'\n]|'')*'|[\w][^\n]*)"""
CLAUDE_NAMED_ONLY = re.compile(
    rf'^name: [\w-]+\n(?:description: {YAML_LINE_VALUE}\n)?'
    r'disable-model-invocation: true(?:[ \t]+#.*)?[ \t]*$', re.M)
CODEX_NAMED_ONLY = re.compile(
    rf'\A(?:interface:\n(?:  [\w-]+: {YAML_LINE_VALUE}\n)+\n*)?'
    r'policy:\n\n* +allow_implicit_invocation: false(?:[ \t]+#.*)?[ \t]*$', re.M)


def named_only_problems(claude, codex, root):
    skill = claude / 'SKILL.md'
    frontmatter = re.match(r'\A---\n(.*?)^---$', skill.read_text(encoding='utf-8'), re.M | re.S)
    if not frontmatter or not CLAUDE_NAMED_ONLY.match(frontmatter[1]):
        yield f'{skill.relative_to(root)}: set disable-model-invocation: true'
    metadata = codex / 'agents/openai.yaml'
    if not metadata.is_file() or not CODEX_NAMED_ONLY.match(metadata.read_text(encoding='utf-8')):
        yield f'{metadata.relative_to(root)}: set policy.allow_implicit_invocation: false'


def repository_files(root, *pathspecs):
    return subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard',
                                    '-z', '--', *pathspecs], cwd=root, text=True).split('\0')[:-1]


def tracked_markdown(root):
    names = repository_files(root, '*.md')
    return sorted({n for n in names if not n.startswith(VENDORED) and (Path(root) / n).is_file()})


def link_targets(text):
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        for match in LINK.finditer(CODE_SPAN.sub('', line)):
            target = match.group(1)
            if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:|^#|^/', target):
                continue
            yield number, target


def broken_links(root=ROOT, files=None):
    root = Path(root)
    problems = []
    for name in files if files is not None else tracked_markdown(root):
        source = root / name
        base = root if name == INSTRUCTION_SOURCE else source.parent
        for number, target in link_targets(source.read_text(encoding='utf-8')):
            path = unquote(target.split('#', 1)[0].split('?', 1)[0])
            if not path:
                continue
            resolved = (base / path).resolve()
            if not resolved.exists():
                problems.append(f'{name}:{number}: broken link {target}')
    return problems


def impeccable_version(skill_file):
    match = re.search(r'^\s*version:\s*([0-9][^\s]*)\s*$', skill_file.read_text(encoding='utf-8'), flags=re.M)
    return match.group(1) if match else None


def impeccable_problems(claude, codex, root):
    for source in (claude, codex):
        if source.is_symlink() or not (source / 'SKILL.md').is_file():
            yield f'{source.relative_to(root)}: missing separate installer copy'
            return
    versions = {impeccable_version(source / 'SKILL.md') for source in (claude, codex)}
    if len(versions) != 1 or None in versions:
        yield f'Impeccable copies report different versions: {sorted(map(str, versions))}'
    yield from named_only_problems(claude, codex, root)


def skill_problems(root=ROOT):
    root = Path(root)
    problems = []
    locked = json.loads((root / 'skills-lock.json').read_text())['skills']
    shared = root / '.agents/skills'
    claude = root / '.claude/skills'
    if 'impeccable' in locked:
        problems.append('impeccable: managed by its installer instead of skills-lock.json')
    for entry in sorted(shared.iterdir()) if shared.is_dir() else []:
        if entry.is_dir() and entry.name not in locked and entry.name != 'impeccable':
            problems.append(f'.agents/skills/{entry.name}: missing skills-lock.json entry')
    for name in sorted(locked.keys() - {'impeccable'}):
        source = shared / name
        link = claude / name
        if not (source / 'SKILL.md').is_file():
            problems.append(f'.agents/skills/{name}: locked skill missing')
        elif name not in MODEL_INVOCABLE:
            problems.extend(named_only_problems(source, source, root))
        if not link.is_symlink():
            problems.append(f'.claude/skills/{name}: must be a symlink to .agents/skills/{name}')
        elif not link.exists() or link.resolve() != source.resolve():
            problems.append(f'.claude/skills/{name}: symlink does not resolve to .agents/skills/{name}')
    for entry in sorted(claude.iterdir()) if claude.is_dir() else []:
        if entry.name not in locked and entry.name != 'impeccable':
            problems.append(f'.claude/skills/{entry.name}: missing skills-lock.json entry')
    problems.extend(impeccable_problems(claude / 'impeccable', shared / 'impeccable', root))
    return problems


def research_problems(root=ROOT, files=None):
    root = Path(root)
    folders = {Path('docs/research')}
    for name in repository_files(root) if files is None else files:
        if not name.startswith(VENDORED):
            folders.update(parent for parent in Path(name).parents
                           if parent.name in {'research', 'research-reports', 'research_reports'})
    return [f'{folder}: research report folder' for folder in sorted(folders)
            if (root / folder).is_dir()]


def kotlin_comments(source):
    positions = []
    length = len(source)

    def string(i, delimiter):
        i += len(delimiter)
        while i < length:
            if source.startswith(delimiter, i):
                if delimiter == '"""':
                    while i + 3 < length and source[i + 3] == '"':
                        i += 1
                return i + len(delimiter)
            if delimiter == '"' and source[i] == "\\":
                i += 2
            elif source.startswith('${', i):
                i = code(i + 2, True)
            else:
                i += 1
        return i

    def code(i, interpolation=False):
        depth = 0
        while i < length:
            if source.startswith('//', i):
                positions.append(i)
                end = source.find('\n', i)
                i = length if end < 0 else end
            elif source.startswith('/*', i):
                positions.append(i)
                i += 2
                blocks = 1
                while i < length and blocks:
                    if source.startswith('/*', i):
                        blocks += 1
                        i += 2
                    elif source.startswith('*/', i):
                        blocks -= 1
                        i += 2
                    else:
                        i += 1
            elif source.startswith('"""', i):
                i = string(i, '"""')
            elif source[i] == '"':
                i = string(i, '"')
            elif source[i] == "'":
                i += 1
                while i < length and source[i] != "'":
                    i += 2 if source[i] == "\\" else 1
                i += 1
            elif source[i] == '`':
                end = source.find('`', i + 1)
                i = length if end < 0 else end + 1
            elif interpolation and source[i] == '}':
                if depth == 0:
                    return i + 1
                depth -= 1
                i += 1
            elif interpolation and source[i] == '{':
                depth += 1
                i += 1
            else:
                i += 1
        return i

    start = source.find('\n') if source.startswith('#!') else 0
    code(length if start < 0 else start)
    return positions


def kotlin_comment_problems(root=ROOT, files=None):
    root = Path(root)
    names = repository_files(root, '*.kt', '*.kts') if files is None else files
    problems = []
    for name in sorted(set(names)):
        path = root / name
        if not path.is_file():
            continue
        source = path.read_text(encoding='utf-8')
        for position in kotlin_comments(source):
            line = source.count('\n', 0, position) + 1
            problems.append(f'{name}:{line}: Kotlin comment')
    return problems


def python_comment_problems(root=ROOT, files=None):
    root = Path(root)
    names = repository_files(root) if files is None else files
    problems = []
    for name in sorted(set(names)):
        path = root / name
        if name.startswith((*VENDORED, '.claude/hooks/')) or not path.is_file():
            continue
        if path.suffix != '.py':
            if path.suffix:
                continue
            with path.open('rb') as stream:
                if not re.match(rb'#![^\n]*\bpython[0-9.]*\b', stream.read(256)):
                    continue
        with tokenize.open(path) as stream:
            source = stream.read()
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and not (token.start == (1, 0) and token.string.startswith('#!')):
                problems.append((name, token.start[0], 'comment'))
        tree = ast.parse(source, filename=name)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node, clean=False) is not None:
                problems.append((name, node.body[0].lineno, 'docstring'))
    return [f'{name}:{line}: Python {kind}' for name, line, kind in sorted(problems)]


def main():
    if sys.argv[1:] in (['-h'], ['--help']):
        argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                                formatter_class=argparse.RawDescriptionHelpFormatter).print_help()
        return 0
    problems = broken_links() + skill_problems() + research_problems() + kotlin_comment_problems() + python_comment_problems()
    if problems:
        print('\n'.join(problems), file=sys.stderr)
        return 1
    print('repo checks: ok')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
