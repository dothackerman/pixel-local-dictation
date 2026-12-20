#!/usr/bin/env python3
DESCRIPTION = "BEFORE/AFTER images of the recording panel, Settings and History, in one checkout.\n\n  before   render the gallery and store it as BEFORE; at a ticket's start\n  compare  render it again and compare with BEFORE byte for byte\n\nThe render is the host tests PanelGalleryTest (every panel state in every look, to GALLERY/after/states),\nSettingsHistoryScreenshotTest (Settings and History screens, to GALLERY/after/screens) and\nPanelFrameSequenceTest (golden frame sequences; a scenario that differs leaves every frame of its\ngolden and of its new sequence in GALLERY/before|after/sequences). compare fails on any changed, added\nor removed image and on any differing sequence, puts the pairs into GALLERY/pairs as\n<image>.BEFORE.png and <image>.AFTER.png with list.txt. --no-render compares\nwhat GALLERY/after holds, for example right after the quality gate. A failed render leaves the\nstored BEFORE intact and compare still pairs the images it can use.\n\nGALLERY is app/build/panel-gallery, a gitignored build folder: a Gradle clean deletes BEFORE with it.\n"
EXIT_STATUS = ('Exit status: 0 stored, or nothing differs; 1 a difference or a failed render; 2 wrong usage; otherwise\n'
               'the status of the failed Gradle render.')
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'checks'))
from quality import gradle_environment

ROOT = Path(__file__).resolve().parents[1]
GALLERY = ROOT / 'app/build/panel-gallery'
RENDERERS = ('ch.og.dictation.panel.PanelGalleryTest', 'ch.og.dictation.SettingsHistoryScreenshotTest',
             'ch.og.dictation.PanelFrameSequenceTest')


def gradle_render(gallery):
    shutil.rmtree(gallery / 'after', ignore_errors=True)
    shutil.rmtree(gallery / 'before' / 'sequences', ignore_errors=True)
    environment = gradle_environment(ROOT, os.environ.copy())
    command = [str(ROOT / 'gradlew'), '--offline', '-q', 'testBenchmarkUnitTest', '--rerun']
    for renderer in RENDERERS:
        command += ['--tests', renderer]
    return subprocess.run(command, cwd=ROOT, env=environment, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode


def images(folder):
    return {path.relative_to(folder).as_posix(): path for path in sorted(folder.rglob('*.png'))} if folder.is_dir() else {}


def count(number):
    return f'{number} image' + ('' if number == 1 else 's')


def differing_sequences(gallery):
    names = {name.split('/')[1] for side in ('before', 'after') for name in images(gallery / side) if name.startswith('sequences/')}
    return sorted(names)


def store_before(gallery, out, partial):
    if scenarios := differing_sequences(gallery):
        print(f'golden frame sequence differs: {", ".join(scenarios)}\nBEFORE is stored only while every sequence '
              'equals its golden file', file=out)
        return 1
    if partial:
        return 1
    before = gallery / 'before'
    shutil.rmtree(before, ignore_errors=True)
    shutil.copytree(gallery / 'after', before)
    print(f'BEFORE: {count(len(images(before)))} stored in {before}', file=out)
    return 0


def compare(gallery, out, after, partial):
    before, pairs = images(gallery / 'before'), gallery / 'pairs'
    shutil.rmtree(pairs, ignore_errors=True)
    if not any(name.startswith('states/') for name in before):
        print(f'no BEFORE images in {gallery / "before"}: store them at the ticket\'s start with: '
              'python3 tools/visible_change.py before', file=out)
        partial = True
        after = {name: path for name, path in after.items() if name.startswith('sequences/')}
    if partial:
        before = {name: path for name, path in before.items() if name in after or name.startswith('sequences/')}
    listed, differing = [], 0
    for name in sorted(before.keys() | after.keys()):
        sides = {'BEFORE': before.get(name), 'AFTER': after.get(name)}
        same = bool(sides['BEFORE'] and sides['AFTER']) and sides['BEFORE'].read_bytes() == sides['AFTER'].read_bytes()
        if same and not name.startswith('sequences/'):
            continue
        differing += not same
        listed.append(('same' if same else 'changed' if sides['BEFORE'] and sides['AFTER'] else
                       'removed' if sides['BEFORE'] else 'added') + ' ' + name)
        for side, source in sides.items():
            if source:
                target = pairs / (name[:-len('.png')] + f'.{side}.png')
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
    if not listed:
        if partial:
            return 1
        print(f'{count(len(after))}, none differs from BEFORE', file=out)
        return 0
    listing = '\n'.join(listed) + '\n'
    (pairs / 'list.txt').write_text(listing)
    scenarios = differing_sequences(gallery)
    print(listing + (f'golden frame sequence differs: {", ".join(scenarios)}\n' if scenarios else '')
          + f'{differing} of {count(len(before.keys() | after.keys()))} differ{"s" if differing == 1 else ""} from BEFORE; '
          f'pairs and list.txt in {pairs}', file=out)
    return 1


def run(verb, gallery=GALLERY, out=sys.stdout, render=gradle_render):
    gallery = Path(gallery).resolve()
    status = render(gallery) if render else 0
    after = images(gallery / 'after')
    has_states = any(name.startswith('states/') for name in after)
    if status:
        print(f'gallery render failed (Gradle exit {status})', file=out)
    elif not has_states:
        print(f'no images in {gallery / "after" / "states"}: the gallery render failed', file=out)
    partial = bool(status) or not has_states
    if verb == 'compare':
        result = compare(gallery, out, after, partial)
    else:
        result = store_before(gallery, out, partial)
    return status or result


def main():
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('verb', choices=('before', 'compare'))
    parser.add_argument('--no-render', action='store_true', help='use the images GALLERY/after holds')
    args = parser.parse_args()
    return run(args.verb, render=None if args.no_render else gradle_render)


if __name__ == '__main__':
    raise SystemExit(main())
