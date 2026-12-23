#!/usr/bin/env python3
DESCRIPTION = "Build marker (ADR-0003): which storage layout an APK has and which build it comes from.\n\nManifest entry `ch.og.dictation.build` in app and test APK, value\n`layout=<owner|test>;commit=<40 hex>;hash=<64 hex>`. Gradle adds the layout per build type and\ntakes the rest from this tool; the hash covers the build's inputs, so a dirty tree differs from\nthe clean build of its commit.\n\npython3 tools/build_marker.py            prints commit=…;hash=… for this checkout\npython3 tools/build_marker.py --runtime-aar PATH    includes the selected runtime override\npython3 tools/build_marker.py --native-abis ABIS    includes the effective comma-separated ABI filters\npython3 tools/build_marker.py --check    checks the source manifests' entry and compares the merged manifests\n                                         the gate built\n"
EXIT_STATUS = 'Exit status: 0 ok; 1 --check found a problem; 2 wrong usage.'
import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path
import xml.etree.ElementTree as ElementTree

ROOT = Path(__file__).resolve().parents[1]
NAME = 'ch.og.dictation.build'
FORMAT = re.compile(r'layout=(owner|test);(commit=[0-9a-f]{40};hash=[0-9a-f]{64})')
INPUTS = ('app', 'gradle', 'gradlew', 'build.gradle.kts', 'settings.gradle.kts', 'gradle.properties',
          'tools/build_marker.py')
BINARIES = ('app/libs', 'app/src/main/assets')
SOURCE_MANIFESTS = ('app/src/main/AndroidManifest.xml', 'app/src/androidTest/AndroidManifest.xml')
SOURCE_ENTRY = re.compile(r'android:name="ch\.og\.dictation\.build"\s+android:value="\$\{buildMarker\}"')
MANIFESTS = 'app/build/intermediates/{kind}/{variant}/process{task}Manifest/AndroidManifest.xml'


def _git(root, *arguments):
    return subprocess.check_output(['git', *arguments], cwd=root)


def _digest(path):
    if path.is_symlink() and not path.exists():
        return b'dangling'
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.digest()


def input_digest(root=ROOT, extra=(), seed=b''):
    root = Path(root)
    names = set(_git(root, 'ls-files', '-z', '--cached', '--others', '--exclude-standard', '--', *INPUTS, *extra)
                .decode().split('\0')) - {''}
    for folder in BINARIES:
        names |= {path.relative_to(root).as_posix() for path in (root / folder).rglob('*') if path.is_file()}
    digest = hashlib.sha256(seed)
    for name in sorted(names):
        path = root / name
        if path.is_dir():
            continue
        digest.update(name.encode() + b'\0' + (_digest(path) if path.is_file() or path.is_symlink() else b'missing'))
    return digest


def identity(root=ROOT, runtime_aar=None, native_abis=None):
    root = Path(root)
    commit = _git(root, 'rev-parse', 'HEAD').decode().strip()
    digest = input_digest(root, seed=commit.encode())
    if runtime_aar is not None:
        digest.update(b'\0nativeRoleProfilerAar\0' + _digest(Path(runtime_aar)))
    if native_abis is not None:
        digest.update(b'\0nativeAbiFilters\0' + b'\0'.join(abi.encode() for abi in sorted(set(native_abis))))
    return f'commit={commit};hash={digest.hexdigest()}'


def source_problems(root=ROOT):
    return [f'{name}: no build marker entry' for name in SOURCE_MANIFESTS
            if not SOURCE_ENTRY.search((Path(root) / name).read_text(encoding='utf-8'))]


def manifest_marker(path):
    for entry in ElementTree.parse(path).getroot().iter('meta-data'):
        if entry.get('{http://schemas.android.com/apk/res/android}name') == NAME:
            return entry.get('{http://schemas.android.com/apk/res/android}value')
    return None


def manifest_problems(release, lab, test):
    problems, parsed = [], {}
    for label, path, layout in (('release', release, 'owner'), ('lab build', lab, 'test'), ('test APK', test, None)):
        value = manifest_marker(path)
        match = FORMAT.fullmatch(value or '')
        if value is None:
            problems.append(f'{label}: no build marker')
        elif not match:
            problems.append(f'{label}: malformed build marker {value}')
        elif layout and match.group(1) != layout:
            problems.append(f'{label}: layout is {match.group(1)}, expected {layout}')
        parsed[label] = (value, match)
    lab_value, lab_match = parsed['lab build']
    if parsed['test APK'][1] and lab_match and parsed['test APK'][0] != lab_value:
        problems.append('test APK: marker differs from the lab build')
    if parsed['release'][1] and lab_match and parsed['release'][1].group(2) != lab_match.group(2):
        problems.append('release: build differs from the lab build')
    return problems


def built_manifests(root=ROOT):
    return [Path(root) / MANIFESTS.format(kind=kind, variant=variant, task=task) for kind, variant, task in (
        ('merged_manifests', 'release', 'Release'), ('merged_manifests', 'benchmark', 'Benchmark'),
        ('packaged_manifests', 'benchmarkAndroidTest', 'BenchmarkAndroidTest'))]


def main(arguments):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--runtime-aar', type=Path)
    parser.add_argument('--native-abis', type=lambda value: value.split(',') if value else [])
    args = parser.parse_args(arguments)
    if args.check:
        problems = source_problems() + manifest_problems(*built_manifests())
        if problems:
            print('\n'.join(problems), file=sys.stderr)
            return 1
        print('build marker: ok')
        return 0
    if args.runtime_aar is not None and not args.runtime_aar.is_file():
        parser.error(f'runtime AAR is not a file: {args.runtime_aar}')
    print(identity(runtime_aar=args.runtime_aar, native_abis=args.native_abis))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
