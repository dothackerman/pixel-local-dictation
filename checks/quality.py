#!/usr/bin/env python3
DESCRIPTION = 'Host-only quality gate: Python regressions (host checks included), Kotlin unit tests for the lab\nbuild and release, Android lint and the build markers of the merged manifests.\n\n--staged requires tracked worktree/index parity and staged source/test inputs.\nIt tests this checkout; stage relevant files first. No instrumentation runs.\nIn an unprepared clone or worktree it stops and names the one command that prepares it,\npython3 checks/prepare_checkout.py.\n'
EXIT_STATUS = ('Exit status: 0 gate passed; 1 unprepared checkout, unstaged inputs or a failed check; 2 wrong usage;\n'
               'otherwise the status of the failed test run or Gradle.')
import argparse
import os
from pathlib import Path
import subprocess
import sys

from prepare_checkout import FILL_CACHES, GATE_TASKS, GRADLE_HOME, ROBOLECTRIC_JARS

ROOT = Path(__file__).resolve().parents[1]


def staged_errors(root=ROOT):
    errors = []
    if subprocess.run(['git', 'diff', '--quiet'], cwd=root).returncode:
        errors.append('tracked working-tree changes differ from the index; stage or stash them')
    untracked = subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard'], cwd=root, text=True).splitlines()
    if any(p.startswith(('tools/', 'checks/', 'eval/', 'app/src/', 'gradle/')) or p.endswith(('.gradle.kts', '.gradle')) for p in untracked):
        errors.append('untracked source/test/build inputs must be staged or removed')
    return errors


def preparation_problem(root=ROOT):
    root = Path(root)
    git = lambda option: subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', option],
                                                 cwd=root, text=True).strip()
    home = os.environ.get('GRADLE_USER_HOME')
    if home and Path(home).resolve() == (Path.home() / '.gradle').resolve():
        return 'GRADLE_USER_HOME is the shared ~/.gradle; the gate builds only in its own home (ADR-028): unset it'
    needed = [] if home else [str(GRADLE_HOME)]
    if git('--git-dir') != git('--git-common-dir'):
        needed += ['local.properties', 'app/libs', 'app/src/main/assets']
    missing = [name for name in needed if not (root / name).exists()]
    if not any(jar.is_file() for jar in (root / ROBOLECTRIC_JARS).glob('android-all-instrumented-*.jar')):
        missing.append(str(ROBOLECTRIC_JARS / 'android-all-instrumented-*.jar'))
    return ('unprepared checkout, missing ' + ', '.join(missing)
            + ': run python3 checks/prepare_checkout.py') if missing else None


def jvm_environment(root, environment):
    options = []
    if environment.get('TMPDIR'):
        options.append('-Djava.io.tmpdir=' + environment['TMPDIR'])
    jars = Path(root) / ROBOLECTRIC_JARS
    if jars.is_dir():
        options += ['-Drobolectric.offline=true', '-Drobolectric.dependency.dir=' + str(jars)]
    if not options:
        return environment
    if environment.get('JAVA_TOOL_OPTIONS'):
        options.append(environment['JAVA_TOOL_OPTIONS'])
    return {**environment, 'JAVA_TOOL_OPTIONS': ' '.join(options)}


def test_environment(root, environment):
    return jvm_environment(root, {k: v for k, v in environment.items() if not k.startswith('GIT_')})


def gradle_environment(root, environment, sdk=Path.home() / 'Android/Sdk'):
    environment = test_environment(root, environment)
    if 'ANDROID_HOME' not in environment and Path(sdk).is_dir():
        environment['ANDROID_HOME'] = str(sdk)
    return environment


def gradle(command, root, environment):
    missing = False
    with subprocess.Popen(command, cwd=root, env=environment, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True) as process:
        for line in process.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            missing = missing or 'No cached version available for offline mode' in line
    code = process.returncode
    if code and missing:
        print(f'quality: a dependency is missing from the read-only copy; {FILL_CACHES}', file=sys.stderr)
    return code


def main():
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--staged', action='store_true', help='require the checkout to equal the index (pre-commit)')
    args = parser.parse_args()
    environment = gradle_environment(ROOT, os.environ.copy())
    if problem := preparation_problem():
        print(problem, file=sys.stderr)
        return 1
    index_before = subprocess.check_output(['git', 'ls-files', '--stage'], cwd=ROOT) if args.staged else None
    if args.staged:
        errors = staged_errors()
        if errors:
            print('\n'.join(errors), file=sys.stderr)
            return 1
    for directory in ('checks', 'tools'):
        tests = [sys.executable, '-W', 'ignore::ResourceWarning', '-m', 'unittest', 'discover', '-s', directory, '-p', 'test_*.py']
        if code := subprocess.run(tests, cwd=ROOT, env=environment).returncode:
            return code
    eval_environment = {**environment, 'PYTHONPATH': str(ROOT / 'eval')}
    tests = [sys.executable, '-m', 'unittest', 'discover', '-s', 'eval', '-p', 'test_*.py']
    if code := subprocess.run(tests, cwd=ROOT, env=eval_environment).returncode:
        return code
    if code := gradle([str(ROOT / 'gradlew'), '--offline', *GATE_TASKS], ROOT, environment):
        return code
    marker = [sys.executable, str(ROOT / 'tools/build_marker.py'), '--check']
    if code := subprocess.run(marker, cwd=ROOT, env=environment).returncode:
        return code
    if args.staged and (staged_errors() or index_before != subprocess.check_output(['git', 'ls-files', '--stage'], cwd=ROOT)):
        print('checkout changed during quality gate', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
