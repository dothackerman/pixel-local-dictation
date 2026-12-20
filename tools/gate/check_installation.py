#!/usr/bin/env python3

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

PLACEHOLDER = '{{MAIN_CHECKOUT}}'
RENDERED = ('AGENTS.md', 'settings.json')
DESCRIPTION = 'Check that the installed harness files (ADR-024) match tools/gate in this checkout.'
EXIT_STATUS = 'Exit status: 0 they match; 1 they differ, one reason per line on stderr; 2 wrong usage.'


def codex_config(root):

    root = Path(root).resolve()
    template = (root / 'tools/gate/config.toml').read_text()
    table = '[permissions.dictation.filesystem.":workspace_roots"]'
    if template.count(table) != 1:
        raise ValueError('expected one checkout-protection table in tools/gate/config.toml')
    return template.replace(table, '[permissions.dictation.filesystem.' + json.dumps(str(root)) + ']')


def main_checkout(root):
    root = Path(root).resolve()
    if not (root / '.git').exists():
        return root
    environment = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    common = subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                     cwd=root, env=environment, text=True).strip()
    return Path(common).parent


def render(root, source):
    path = str(main_checkout(root))
    if source.endswith('.json'):
        path = json.dumps(path)[1:-1]
    return (Path(root) / 'tools/gate' / source).read_text(encoding='utf-8').replace(PLACEHOLDER, path)


def errors(root):
    root = Path(root)
    gate = root / 'tools/gate'
    problems = []
    for source, installed in (('AGENTS.md', 'AGENTS.md'), ('AGENTS.md', 'CLAUDE.md'),
                              ('settings.json', '.claude/settings.json')):
        path = root / installed
        if path.is_symlink() or not path.is_file():
            problems.append(installed + ' must be an installed regular file, not a symlink')
        elif path.read_bytes() != render(root, source).encode():
            problems.append(installed + ' differs from tools/gate/' + source)
    installed_config = root / '.codex/config.toml'
    if installed_config.is_symlink() or not installed_config.is_file():
        problems.append('.codex/config.toml must be an installed regular file, not a symlink')
    elif installed_config.read_text() != codex_config(root):
        problems.append('.codex/config.toml is not rendered for this checkout; owner must apply the gate here')
    config = tomllib.loads((gate / 'config.toml').read_text())
    protected = set(config['permissions']['dictation']['filesystem'][':workspace_roots'])
    settings = json.loads((gate / 'settings.json').read_text())
    protected.update(settings['sandbox']['filesystem']['denyWrite'])
    for name in sorted(protected):
        path = root
        for part in Path(name).parts:
            path /= part
            if path.is_symlink():
                problems.append('protected path crosses symlink: ' + str(path.relative_to(root)))
                break
    return sorted(set(problems))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--render-codex', action='store_true', help='print the Codex config for this checkout')
    mode.add_argument('--render', choices=RENDERED, help='print tools/gate/NAME with the main checkout path filled in')
    args = parser.parse_args()
    try:
        root = Path(__file__).resolve().parents[2]
        if args.render_codex:
            print(codex_config(root), end='')
            raise SystemExit(0)
        if args.render:
            print(render(root, args.render), end='')
            raise SystemExit(0)
        problems = errors(root)
    except (OSError, ValueError, KeyError) as error:
        problems = [str(error)]
    if problems:
        print('\n'.join(problems), file=sys.stderr)
        raise SystemExit(1)
    print('Installation files match; sandbox launch and host checks must be verified separately.')
