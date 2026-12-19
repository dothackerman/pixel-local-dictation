import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = '{{MAIN_CHECKOUT}}'
ABSOLUTE = re.compile(r'(?<![\w}.\]/<-])(?:~|/)[\w.-]+(?:/[\w.-]*)*')


def checkout(directory, name='checkout "quoted"'):
    root = Path(directory) / name
    shutil.copytree(ROOT / 'tools/gate', root / 'tools/gate', ignore=shutil.ignore_patterns('__pycache__'))
    for source in ('phone', 'test_phone.py', 'test_agent_guard.py'):
        shutil.copy2(ROOT / 'tools' / source, root / 'tools' / source)
    environment = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    environment['XDG_DATA_HOME'] = str(Path(directory) / 'installed')
    subprocess.run(['git', 'init', '-q', str(root)], env=environment, check=True)
    return root, environment


def apply(root, environment):
    return subprocess.run(['bash', 'tools/gate/apply.sh'], cwd=root, env=environment, text=True, capture_output=True)


class InstallGuardTests(unittest.TestCase):
    def assert_nothing_installed(self, directory, root):
        self.assertFalse((Path(directory) / 'installed').exists())
        self.assertFalse((root / '.claude').exists())
        self.assertFalse((root / '.codex').exists())

    def test_apply_refuses_in_a_worktree_on_any_branch(self):
        with tempfile.TemporaryDirectory() as directory:
            root, environment = checkout(directory, 'main-checkout')
            git = lambda *arguments: subprocess.run(
                ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *arguments], cwd=root,
                env=environment, check=True, capture_output=True)
            git('add', '-A')
            git('commit', '-q', '-m', 'gate sources')
            worktree = Path(directory) / 'worktree'
            git('worktree', 'add', '-q', '-b', 'other', str(worktree))
            result = apply(worktree, environment)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn('main checkout', result.stderr)
            self.assert_nothing_installed(directory, worktree)
            git('checkout', '-q', '-b', 'wrapper-change')
            self.assertEqual(apply(root, environment).returncode, 0)

    def test_apply_refuses_a_wrapper_without_the_marker_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            root, environment = checkout(directory)
            wrapper = root / 'tools/phone'
            lines = wrapper.read_text().splitlines(keepends=True)
            kept = [line for line in lines if not line.startswith('MARKER_GUARD = ')]
            self.assertEqual(len(lines) - len(kept), 1)
            wrapper.write_text(''.join(kept))
            result = apply(root, environment)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn('marker guard', result.stderr)
            self.assert_nothing_installed(directory, root)

    def test_apply_runs_the_wrapper_tests_before_installing_anything(self):
        with tempfile.TemporaryDirectory() as directory:
            root, environment = checkout(directory)
            with (root / 'tools/test_phone.py').open('a') as tests:
                tests.write('\nraise SystemExit("planted failure")\n')
            result = apply(root, environment)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assert_nothing_installed(directory, root)

    def test_the_shim_names_its_own_main_checkout_whatever_the_caller_stands_in(self):
        with tempfile.TemporaryDirectory() as directory:
            root, environment = checkout(directory, 'main-checkout')
            git = lambda cwd, *arguments: subprocess.run(
                ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *arguments], cwd=cwd,
                env=environment, check=True, capture_output=True)
            git(root, 'add', '-A')
            git(root, 'commit', '-q', '-m', 'gate sources')
            worktree = Path(directory) / 'worktree'
            git(root, 'worktree', 'add', '-q', '-b', 'other', str(worktree))
            other = Path(directory) / 'other-repo'
            git(directory, 'init', '-q', str(other))
            installed = Path(directory) / 'installed/pixel-phone/phone'
            installed.parent.mkdir(parents=True)
            installed.write_text('import json, os, sys\nprint(json.dumps([os.getcwd(), sys.argv[1:]]))\n')
            for checkout_root in (root, worktree):
                (checkout_root / '.claude/hooks').mkdir(parents=True)
                shutil.copy2(ROOT / 'tools/gate/phone', checkout_root / '.claude/hooks/phone')
                (checkout_root / '.claude/hooks/phone').chmod(0o755)
            cases = {'main shim from the worktree': (root, worktree / 'tools', {}),
                     'worktree shim from the worktree': (worktree, worktree, {}),
                     'main shim from another repository': (root, other, {}),
                     'main shim with GIT_DIR of another repository': (root, worktree, {'GIT_DIR': str(other / '.git'),
                                                                                       'GIT_WORK_TREE': str(other)})}
            for case, (shim_root, caller, extra) in cases.items():
                with self.subTest(case):
                    result = subprocess.run([str(shim_root / '.claude/hooks/phone'), 'push', 'relative/dir'], cwd=caller,
                                            env={**environment, **extra}, text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout),
                                     [str(caller.resolve()), ['--home', str(root.resolve()), 'push', 'relative/dir']])

    def test_the_claude_allow_list_leaves_out_every_verb_that_asks(self):
        settings = json.loads((ROOT / 'tools/gate/settings.json').read_text())
        main = Path(subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                            cwd=ROOT, text=True).strip()).parent
        shim = PLACEHOLDER + '/.claude/hooks/phone '
        self.assertNotIn(str(main), (ROOT / 'tools/gate/settings.json').read_text())
        self.assertIn('Bash(' + shim + 'help:*)', settings['permissions']['allow'], 'the help topics ask nothing')
        allowed = {rule[len('Bash(' + shim):].rstrip(')').split(':')[0]
                   for rule in settings['permissions']['allow'] if rule.startswith('Bash(' + shim)}
        self.assertEqual(allowed, {'help', 'check', 'status', 'device', 'app', 'crash', 'logs', 'pull', 'push', 'run',
                                   'measure'})
        self.assertIn('Bash(' + shim + 'measure:*)', settings['permissions']['allow'], 'like run: any class, any extras')
        self.assertEqual(allowed & {'install', 'stop', 'uninstall'}, set())
        self.assertEqual([rule for rule in settings['permissions']['allow'] if '.claude/hooks/phone' not in rule], [],
                         'nothing but named shim verbs is allowed')


class GateInstallationTests(unittest.TestCase):
    def test_install_migrates_instruction_symlink_without_writing_through_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root, environment = checkout(directory)
            target = root / 'former-target.md'
            target.write_text('must not be overwritten')
            (root / 'CLAUDE.md').symlink_to(target.name)
            template = (root / 'tools/gate/AGENTS.md').read_text()
            self.assertEqual(ABSOLUTE.findall(template), [])
            self.assertEqual(template.count(PLACEHOLDER), 1)
            shim = str(root.resolve()) + '/.claude/hooks/phone'
            source = template.replace(PLACEHOLDER, str(root.resolve())).encode()
            for _ in range(2):
                result = apply(root, environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for name in ('AGENTS.md', 'CLAUDE.md'):
                    self.assertFalse((root / name).is_symlink(), name)
                    self.assertEqual((root / name).read_bytes(), source)
                self.assertEqual(target.read_text(), 'must not be overwritten')
                codex = tomllib.loads((root / '.codex/config.toml').read_text())
                filesystem = codex['permissions']['dictation']['filesystem']
                self.assertNotIn(':workspace_roots', filesystem)
                self.assertEqual(set(filesystem), {str(root.resolve()), "~/.gradle"})
                self.assertEqual(filesystem["~/.gradle"], "write")
                self.assertEqual(codex['permissions']['dictation']['extends'], ':workspace')
                paths = filesystem[str(root.resolve())]
                for name in ('.claude/hooks', '.claude/settings.json', '.codex',
                             'checks/git-hooks', 'AGENTS.md', 'CLAUDE.md'):
                    self.assertEqual(paths[name], 'read', name)
                claude = json.loads((root / '.claude/settings.json').read_text())
                self.assertIn(shim + ' *', claude['sandbox']['excludedCommands'])
                self.assertIn('Bash(' + shim + ' help:*)', claude['permissions']['allow'])
                self.assertNotIn(PLACEHOLDER, (root / '.claude/settings.json').read_text())
                check = subprocess.run([sys.executable, 'tools/gate/check_installation.py'],
                                       cwd=root, env=environment, capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertEqual(claude['sandbox']['filesystem']['allowWrite'], ['~/.gradle'])
                self.assertEqual(claude['worktree']['baseRef'], 'head')
                for name in ('./AGENTS.md', './CLAUDE.md'):
                    self.assertIn(name, claude['sandbox']['filesystem']['denyWrite'])
                worktrees = Path('.claude/worktrees')
                for entry in claude['sandbox']['filesystem']['denyWrite']:
                    denied = Path(entry)
                    self.assertFalse(denied == worktrees or denied in worktrees.parents, entry)
            git = lambda *arguments: subprocess.run(
                ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *arguments], cwd=root,
                env=environment, check=True, capture_output=True)
            git('add', '-A', '--', 'tools')
            git('commit', '-q', '-m', 'gate sources')
            worktree = Path(directory) / 'worktree'
            git('worktree', 'add', '-q', '-b', 'other', str(worktree))
            rendered = subprocess.check_output([sys.executable, 'tools/gate/check_installation.py', '--render',
                                                'settings.json'], cwd=worktree, env=environment, text=True)
            self.assertIn(shim + ' *', json.loads(rendered)['sandbox']['excludedCommands'],
                          'a worktree calls the shim of the main checkout')
            other = Path(directory) / 'other-checkout'
            shutil.copytree(root, other, ignore=shutil.ignore_patterns('.git', '__pycache__'))
            check = subprocess.run([sys.executable, 'tools/gate/check_installation.py'],
                                   cwd=other, env=environment, text=True, capture_output=True)
            self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
            self.assertIn('not rendered for this checkout', check.stderr)
            self.assertIn('.claude/settings.json differs from tools/gate/settings.json', check.stderr)
            rendered = subprocess.check_output([sys.executable, 'tools/gate/check_installation.py', '--render-codex'],
                                               cwd=other, env=environment, text=True)
            other_config = tomllib.loads(rendered)['permissions']['dictation']['filesystem']
            self.assertEqual(set(other_config), {str(other.resolve()), "~/.gradle"})
            self.assertEqual(other_config["~/.gradle"], "write")
            self.assertEqual(other_config[str(other.resolve())], paths)
            for broken in ('different instructions', None):
                (root / 'CLAUDE.md').unlink()
                if broken is None:
                    (root / 'CLAUDE.md').symlink_to('AGENTS.md')
                else:
                    (root / 'CLAUDE.md').write_text(broken)
                check = subprocess.run([sys.executable, 'tools/gate/check_installation.py'],
                                       cwd=root, env=environment, text=True, capture_output=True)
                self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
                self.assertIn('CLAUDE.md', check.stderr)


if __name__ == '__main__':
    unittest.main()
