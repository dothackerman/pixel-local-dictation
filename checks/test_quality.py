from contextlib import redirect_stderr, redirect_stdout
import io
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from quality import gradle, gradle_environment, jvm_environment, main, preparation_problem, staged_errors, test_environment


class IsolatedGitTests(unittest.TestCase):
    def setUp(self):
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith('GIT_')}
        environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        isolation = patch.dict(os.environ, environment, clear=True)
        isolation.start()
        self.addCleanup(isolation.stop)


class StagedQualityTests(IsolatedGitTests):
    def test_checkout_must_match_staged_source_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(['git', 'init', '-q', str(root)], check=True)
            (root / 'tools').mkdir()
            source = root / 'tools/source.py'
            source.write_text('original')
            subprocess.run(['git', 'add', 'tools/source.py'], cwd=root, check=True)
            self.assertEqual(staged_errors(root), [])
            source.write_text('unstaged')
            self.assertTrue(staged_errors(root))
            subprocess.run(['git', 'add', 'tools/source.py'], cwd=root, check=True)
            self.assertEqual(staged_errors(root), [])
            (root / 'notes.md').write_text('unrelated notes')
            self.assertEqual(staged_errors(root), [])
            (root / 'tools/test_new.py').write_text('new test')
            self.assertTrue(staged_errors(root))


class GradleSkipTests(IsolatedGitTests):
    passing = 'import unittest\n\n\nclass Pass(unittest.TestCase):\n    def test_pass(self):\n        pass\n'

    def setUp(self):
        super().setUp()
        os.environ.pop('GRADLE_USER_HOME', None)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.git('init', '-q')
        self.write('.gitignore', '.gradle/\n__pycache__/\n')
        for folder in ('checks', 'tools', 'eval'):
            self.write(f'{folder}/test_{folder}_fixture.py', self.passing)
        self.write('.gradle/robolectric/android-all-instrumented-test.jar', '')
        (self.root / '.gradle/home').mkdir()
        self.git('add', '-A')
        self.commit()
        self.builds = []

    def git(self, *arguments):
        subprocess.run(['git', *arguments], cwd=self.root, check=True)

    def commit(self):
        self.git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 'x')

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def stage(self, *names):
        for name in names:
            self.write(name, self.passing)
        self.git('add', '--', *names)

    def gate(self, *arguments, build_code=0, during_build=lambda: None):
        def run_build(root, environment):
            self.builds.append(root)
            during_build()
            return build_code

        out = io.StringIO()
        saved = os.dup(2)
        self.addCleanup(os.close, saved)
        with open(os.devnull, 'w') as devnull:
            os.dup2(devnull.fileno(), 2)
            try:
                with redirect_stdout(out):
                    code = main(list(arguments), self.root, run_build)
            finally:
                os.dup2(saved, 2)
        return code, out.getvalue()

    def passed(self):
        self.assertEqual(self.gate('--staged')[0], 0)
        self.builds.clear()

    def assert_next_commit_runs_gradle(self):
        self.stage('eval/score.py')
        code, out = self.gate('--staged')
        self.assertEqual((code, self.builds), (0, [self.root]))
        self.assertNotIn('skipped', out)

    def test_a_fresh_checkout_runs_gradle_although_no_build_input_is_staged(self):
        self.assert_next_commit_runs_gradle()

    def test_an_eval_only_change_after_a_passing_run_skips_gradle_and_says_why(self):
        self.passed()
        self.stage('eval/score.py')
        code, out = self.gate('--staged')
        self.assertEqual((code, self.builds), (0, []))
        self.assertIn('skipped Gradle and the build marker check: '
                      'the build inputs equal those of the last passing Gradle run', out)

    def test_markdown_outside_the_build_inputs_skips_gradle(self):
        self.passed()
        self.stage('README.md', 'eval/GLOSSARY.md', 'docs/a.md')
        self.assertEqual((self.gate('--staged')[0], self.builds), (0, []))

    def test_every_build_input_and_every_file_that_defines_the_gradle_run_runs_gradle(self):
        for name in ('app/GLOSSARY.md', 'app/src/main/kotlin/A.kt', 'gradle/libs.toml', 'gradlew', 'build.gradle.kts',
                     'settings.gradle.kts', 'gradle.properties', 'tools/build_marker.py', 'checks/quality.py',
                     'checks/prepare_checkout.py'):
            with self.subTest(name):
                self.passed()
                self.stage('eval/score.py', name)
                self.assertEqual((self.gate('--staged')[0], self.builds), (0, [self.root]))
                self.git('reset', '-q', '--hard')

    def test_a_build_input_moved_out_of_the_app_runs_gradle(self):
        self.stage('app/notes.md')
        self.commit()
        self.passed()
        self.git('mv', 'app/notes.md', 'notes.md')
        self.gate('--staged')
        self.assertEqual(self.builds, [self.root])

    def test_an_app_change_brought_by_an_automatic_merge_runs_gradle(self):
        self.git('switch', '-q', '-c', 'side')
        self.stage('app/Side.kt')
        self.commit()
        self.git('switch', '-q', '-')
        self.passed()
        self.git('-c', 'user.name=t', '-c', 'user.email=t@t', 'merge', '-q', '--no-ff', '--no-edit', 'side')
        self.assert_next_commit_runs_gradle()

    def test_an_app_change_committed_past_the_hook_runs_gradle(self):
        self.passed()
        self.stage('app/Bypass.kt')
        self.commit()
        self.assert_next_commit_runs_gradle()

    def test_a_changed_ignored_library_runs_gradle(self):
        self.write('.gitignore', '.gradle/\n__pycache__/\napp/libs/\n')
        self.write('app/libs/runtime.aar', 'one')
        self.git('add', '.gitignore')
        self.commit()
        self.passed()
        self.write('app/libs/runtime.aar', 'other')
        self.assert_next_commit_runs_gradle()

    def test_an_unreadable_record_runs_gradle(self):
        record = self.root / '.gradle/last-passing-gradle-inputs'
        for damage in (lambda: record.write_bytes(b'\xff garbage'), lambda: (record.unlink(), record.mkdir())):
            self.passed()
            damage()
            self.stage('eval/score.py')
            code, out = self.gate('--staged', build_code=1)
            self.assertEqual((code, self.builds), (1, [self.root]))
            self.git('reset', '-q', '--hard')
            self.builds.clear()

    def test_a_record_that_cannot_be_written_never_fails_a_passing_run(self):
        (self.root / '.gradle/last-passing-gradle-inputs').mkdir()
        for arguments in (['--staged'], []):
            with self.subTest(arguments):
                self.assertEqual((self.gate(*arguments)[0], self.builds), (0, [self.root]))
                self.builds.clear()

    def test_a_wrapper_that_lost_its_executable_bit_runs_gradle(self):
        self.write('gradlew', '#!/bin/sh\n')
        (self.root / 'gradlew').chmod(0o755)
        self.git('add', 'gradlew')
        self.commit()
        self.passed()
        (self.root / 'gradlew').chmod(0o644)
        self.git('add', 'gradlew')
        self.assertEqual((self.gate('--staged', build_code=1)[0], self.builds), (1, [self.root]))

    def test_a_failing_gradle_run_stores_nothing(self):
        self.stage('app/Broken.kt')
        self.assertEqual(self.gate('--staged', build_code=1)[0], 1)
        self.builds.clear()
        self.assertEqual((self.gate('--staged')[0], self.builds), (0, [self.root]))

    def test_an_input_edited_while_gradle_ran_is_not_stored(self):
        self.gate(during_build=lambda: self.write('app/Late.kt', 'late'))
        (self.root / 'app/Late.kt').unlink()
        self.builds.clear()
        self.assert_next_commit_runs_gradle()

    def test_without_staged_the_whole_gate_runs(self):
        self.passed()
        self.stage('eval/score.py')
        self.assertEqual((self.gate()[0], self.builds), (0, [self.root]))

    def test_a_skipping_commit_still_runs_every_python_test_folder(self):
        for folder in ('checks', 'tools', 'eval'):
            with self.subTest(folder):
                self.passed()
                self.stage(f'{folder}/test_broken.py')
                self.write(f'{folder}/test_broken.py', self.passing.replace('        pass\n', '        self.fail()\n'))
                self.git('add', '-A')
                self.assertEqual((self.gate('--staged')[0], self.builds), (1, []))
                self.git('reset', '-q', '--hard')


class HelpTests(unittest.TestCase):
    def test_help_names_the_comment_ban_and_how_the_eval_tests_run(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            main(['--help'])
        self.assertIn('Comments and docstrings in Python or Kotlin source are refused', out.getvalue())
        self.assertIn('PYTHONPATH=eval', out.getvalue())
        self.assertIn('equal those of the last passing Gradle run', ' '.join(out.getvalue().split()))


class PreparationTests(IsolatedGitTests):
    def repository(self, base):
        main = base / 'main'
        subprocess.run(['git', 'init', '-q', str(main)], check=True)
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'x'],
                       cwd=main, check=True)
        for name in ('local.properties', 'app/libs/a.aar', 'app/src/main/assets/m'):
            (main / name).parent.mkdir(parents=True, exist_ok=True)
            (main / name).write_text('x')
        worktree = base / 'wt'
        subprocess.run(['git', 'worktree', 'add', '-q', '--detach', str(worktree)], cwd=main, check=True)
        return main, worktree

    def test_fresh_worktree_names_the_setup_command(self):
        with tempfile.TemporaryDirectory() as directory:
            main, worktree = self.repository(Path(directory))
            self.assertIn('.gradle/home', preparation_problem(main), 'every checkout has its own Gradle home')
            (main / '.gradle/home').mkdir(parents=True)
            self.assertIn('python3 checks/prepare_checkout.py', preparation_problem(main))
            jar = '.gradle/robolectric/android-all-instrumented-test.jar'
            (main / jar).parent.mkdir()
            (main / jar).touch()
            self.assertIsNone(preparation_problem(main))
            (worktree / '.gradle/home').mkdir(parents=True)
            self.assertIn('python3 checks/prepare_checkout.py', preparation_problem(worktree))
            for name in ('local.properties', 'app/libs', 'app/src/main/assets'):
                (worktree / name).parent.mkdir(parents=True, exist_ok=True)
                (worktree / name).symlink_to(main / name)
            self.assertIn('python3 checks/prepare_checkout.py', preparation_problem(worktree), 'jars still missing')
            (worktree / '.gradle/robolectric').mkdir(parents=True)
            self.assertIn('python3 checks/prepare_checkout.py', preparation_problem(worktree), 'jar directory is empty')
            (worktree / jar).symlink_to(main / jar)
            self.assertIsNone(preparation_problem(worktree))


    def test_the_shared_home_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            main, _ = self.repository(Path(directory))
            (main / '.gradle/home').mkdir(parents=True)
            os.environ['GRADLE_USER_HOME'] = str(Path.home() / '.gradle')
            self.assertIn('shared ~/.gradle', preparation_problem(main))


class OfflineMissTests(unittest.TestCase):
    def run_gradle(self, script):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = gradle(['sh', '-c', script], Path.cwd(), dict(os.environ))
        return code, out.getvalue(), err.getvalue()

    def test_missing_offline_dependency_names_the_fill_command(self):
        code, out, err = self.run_gradle('echo "No cached version available for offline mode"; exit 1')
        self.assertEqual(code, 1)
        self.assertIn('No cached version', out, 'Gradle output still shown')
        self.assertIn('python3 checks/prepare_checkout.py --fill', err)

    def test_other_failures_add_nothing(self):
        self.assertEqual(self.run_gradle('echo compile error; exit 1')[1:], ('compile error\n', ''))
        self.assertEqual(self.run_gradle('echo ok')[0], 0)


class JvmEnvironmentTests(unittest.TestCase):
    def test_sandbox_temp_dir_and_prepared_robolectric_jars_reach_every_jvm(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '.gradle/robolectric').mkdir(parents=True)
            env = jvm_environment(root, {'TMPDIR': '/sandbox/tmp', 'JAVA_TOOL_OPTIONS': '-Down=1'})
            self.assertEqual(env['JAVA_TOOL_OPTIONS'].split(), [
                '-Djava.io.tmpdir=/sandbox/tmp', '-Drobolectric.offline=true',
                '-Drobolectric.dependency.dir=' + str(root / '.gradle/robolectric'), '-Down=1'])

    def test_unprepared_checkout_without_tmpdir_keeps_the_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(jvm_environment(Path(directory), {'HOME': '/h'}), {'HOME': '/h'})

    def test_git_hook_variables_never_reach_the_tests(self):
        with tempfile.TemporaryDirectory() as directory:
            env = test_environment(Path(directory), {'GIT_DIR': '/repo/.git', 'GIT_INDEX_FILE': 'i', 'HOME': '/h'})
            self.assertEqual(env, {'HOME': '/h'})

    def test_gradle_runs_get_no_git_variables_and_the_conventional_sdk(self):
        with tempfile.TemporaryDirectory() as directory:
            root, sdk = Path(directory), Path(directory) / 'sdk'
            self.assertEqual(gradle_environment(root, {'GIT_DIR': '/repo/.git', 'HOME': '/h'}, sdk), {'HOME': '/h'})
            sdk.mkdir()
            self.assertEqual(gradle_environment(root, {'GIT_DIR': '/repo/.git', 'HOME': '/h'}, sdk),
                             {'HOME': '/h', 'ANDROID_HOME': str(sdk)})
            self.assertEqual(gradle_environment(root, {'ANDROID_HOME': '/own'}, sdk), {'ANDROID_HOME': '/own'})
