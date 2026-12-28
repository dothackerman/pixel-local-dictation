import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from repo_checks import repository_files

ROOT = Path(__file__).resolve().parents[1]


def command_line_tools():
    for name in repository_files(ROOT, 'checks', 'tools'):
        path = ROOT / name
        if path.name.startswith('test_') or name.startswith('checks/git-hooks/') or not path.is_file():
            continue
        source = path.read_text(encoding='utf-8', errors='replace')
        if source.startswith('#!') or "__name__ == '__main__'" in source or '__name__ == "__main__"' in source:
            yield name, [sys.executable if path.suffix == '.py' or 'python' in source.split('\n', 1)[0] else 'bash',
                         str(path)]


class ToolHelpTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.environment = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.environment['XDG_DATA_HOME'] = str(self.directory / 'data')
        installed = self.directory / 'data/pixel-phone/phone'
        installed.parent.mkdir(parents=True)
        shutil.copy2(ROOT / 'tools/phone', installed)

    def run_tool(self, command, *arguments):
        return subprocess.run([*command, *arguments], cwd=self.directory, env=self.environment,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def test_the_search_finds_the_tools(self):
        self.assertLessEqual({'checks/quality.py', 'checks/prepare_checkout.py', 'checks/repo_checks.py',
                              'tools/phone', 'tools/gate/apply.sh', 'tools/gate/phone', 'tools/gate/phone-guard.sh',
                              'tools/storage_guard.py', 'tools/evaluation/guided_visit_summary.py'},
                             {name for name, _ in command_line_tools()})

    def test_every_tool_answers_help_with_purpose_usage_and_exit_statuses(self):
        for name, command in command_line_tools():
            for flag in ('--help', '-h'):
                with self.subTest(name, flag=flag):
                    result = self.run_tool(command, flag)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('usage:', result.stdout)
                    self.assertIn('Exit status', result.stdout)
                    self.assertGreater(len(result.stdout.split()), 12)

    def test_the_checks_say_so_when_they_pass(self):
        for name in ('tools/storage_guard.py', 'tools/log_guard.py', 'tools/message_guard.py', 'tools/device_classes.py'):
            with self.subTest(name):
                result = self.run_tool([sys.executable, str(ROOT / name)])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('ok', result.stdout)

    def test_the_shim_answers_help_before_installation(self):
        (self.directory / 'data/pixel-phone/phone').unlink()
        result = self.run_tool(['bash', str(ROOT / 'tools/gate/phone')], '--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('usage:', result.stdout)
        self.assertIn('Exit status', result.stdout)
        self.assertIn('bash tools/gate/apply.sh', result.stdout)


if __name__ == '__main__':
    unittest.main()
