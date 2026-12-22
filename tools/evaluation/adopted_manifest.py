#!/usr/bin/env python3
DESCRIPTION = 'Print the manifest of an Adopted configuration: one variant and one model folder, hashed with the\nvoice activity model, the tested Dictionary and the native libraries of the APK. Refuses what release refuses.'
EXIT_STATUS = 'Exit status: 0 manifest on stdout; 1 refused variant or unreadable input; 2 wrong usage.'
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'eval'))
from evaluation import measurement_identity as identity
from stop_wait_sweep import variant as variants

ROOT = Path(__file__).resolve().parents[2]
RANGES = {('cutting', 'min_chunk_s'): (3, 20), ('decoding', 'max_active_paths'): (1, 16), (None, 'threads'): (1, 8)}
FIXED = dict(runtime=variants.DEFAULT['runtime'],
             decoding=dict(blank_penalty=0.0),
             cutting={k: v for k, v in variants.DEFAULT['cutting'].items() if k != 'min_chunk_s'},
             post=dict(variants.DEFAULT['post'], skip_silent_chunks=True))


def admit(variant):
    for (section, key), (low, high) in RANGES.items():
        if not low <= (variant[section] if section else variant)[key] <= high:
            raise ValueError(f'{section + "." if section else ""}{key} outside {low}..{high}')
    for section, values in FIXED.items():
        for key, value in values.items():
            if variant[section][key] != value:
                raise ValueError(f'{section}.{key} cannot be adopted; it stays {value}')
    if variant['name'].startswith('candidate-a'):
        raise ValueError('only Candidate A may carry its name')


def runtime_digest(apk):
    with zipfile.ZipFile(apk) as archive:
        return identity.digest({name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist()
                                if name.startswith('lib/') and name.endswith('.so')})


def manifest(variant_path, models, apk, issue, vad=None, dictionary=None):
    variant = variants.load(variant_path)
    admit(variant)
    models = Path(models).resolve()
    directory = 'models/' + models.name
    artifacts = {f'{directory}/{path.relative_to(models).as_posix()}': identity.sha(path)
                 for path in sorted(models.rglob('*')) if path.is_file()}
    if not artifacts:
        raise ValueError(f'no model files in {models}')
    result = dict(schema=1, decision=f'#{issue}', modelDirectory=directory, model_sha256=identity.digest(artifacts),
                  configuration_sha256=hashlib.sha256(
                      (json.dumps(variant, indent=2, sort_keys=True) + '\n').encode()).hexdigest(),
                  runtime_sha256=runtime_digest(apk), variant=variant, artifacts=artifacts)
    artifacts['silero_vad.onnx'] = identity.sha(vad or models.parent / 'silero_vad.onnx')
    name = variant['hotwords']['file']
    if name:
        result['dictionary_sha256'] = artifacts[name] = identity.sha(dictionary or ROOT / 'corpus/lab' / name)
    return result


def main(arguments=None):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('variant', type=Path, help='variant JSON, as the sweep takes it')
    parser.add_argument('models', type=Path, help='model folder; its name is the folder under models/ on the phone')
    parser.add_argument('apk', type=Path, help='APK whose native libraries release will run')
    parser.add_argument('issue', type=int, help='number of the issue that adopted this configuration')
    parser.add_argument('--vad', type=Path, help='silero_vad.onnx; default: beside the model folder')
    parser.add_argument('--dictionary', type=Path, help='tested Dictionary; default: corpus/lab/<hotwords.file>')
    args = parser.parse_args(arguments)
    if args.issue < 1:
        parser.error('issue must be a positive number')
    try:
        result = manifest(args.variant, args.models, args.apk, args.issue, args.vad, args.dictionary)
    except (OSError, ValueError, zipfile.BadZipFile) as failure:
        print(f'adopted_manifest: {failure}', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
