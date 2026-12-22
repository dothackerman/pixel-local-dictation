import argparse
import hashlib
import io
import json
import os
import sys
import tempfile
import wave
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

RATE = 16000
CORPUS = Path(__file__).resolve().parents[2] / 'corpus'
DESCRIPTION = ('Owner corpus store. add verifies one batch folder (Collected takes as NAME.wav with NAME.json, '
               'Take records as *.jsonl) and copies it into corpus/owner/ of this checkout. A batch with any '
               'problem stores nothing. The batch folder is left as it is.')
EXIT_STATUS = 'Exit status: 0 batch verified and indexed; 1 batch refused or a file error; 2 wrong usage.'


@dataclass(frozen=True)
class CollectedTake:
    id: str
    audio: Path
    app_transcript: str | None
    take_record: dict | None
    model_outputs: dict
    reference_transcript: str | None


@dataclass(frozen=True)
class BatchSummary:
    takes_added: int
    takes_present: int
    record_lines_added: int


class BatchError(ValueError):
    pass


def _read_batch(batch):
    if not batch.is_dir():
        raise BatchError('the batch is not a folder')
    entries = {path.name: path for path in batch.iterdir()}
    takes, records, problems = {}, {}, []
    for name, path in sorted(entries.items()):
        stem, suffix = path.stem, path.suffix
        partner = {'.wav': stem + '.json', '.json': stem + '.wav'}.get(suffix)
        if name.startswith('.'):
            problems.append(name + ': a hidden file')
        elif path.is_symlink() or not path.is_file():
            problems.append(name + ': not a plain file')
        elif suffix == '.jsonl':
            try:
                records[name] = _read_records(path)
            except BatchError as error:
                problems.append(str(error))
        elif partner is None:
            problems.append(name + ': not part of a Collected take')
        elif partner not in entries:
            problems.append(name + ': ' + partner + ' is missing')
        elif suffix == '.wav':
            try:
                takes[stem] = _read_take(path, entries[partner])
            except BatchError as error:
                problems.append(str(error))
    if problems:
        raise BatchError('; '.join(problems))
    if not takes and not records:
        raise BatchError('no takes or Take records in the batch')
    return takes, records


def _read_records(path):
    content = path.read_bytes()
    try:
        if not content.endswith(b'\n'):
            raise ValueError
        if not all(isinstance(json.loads(line.decode('utf-8')), dict) for line in content.splitlines()):
            raise ValueError
    except ValueError:
        raise BatchError(path.name + ': not complete Take record lines') from None
    return content


def _read_take(audio, sidecar):
    content, app = audio.read_bytes(), sidecar.read_bytes()
    try:
        facts = json.loads(app.decode('utf-8'))
        if not isinstance(facts['text'], (str, type(None))):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise BatchError(sidecar.name + ': no readable app transcript') from None
    seconds = _verify_audio(audio, content)
    stated = facts.get('audioSeconds')
    if stated is not None and (not isinstance(stated, (int, float)) or abs(stated - seconds) > 0.01):
        raise BatchError(audio.name + ': length differs from the one in ' + sidecar.name)
    return {'audio.wav': content, 'app.json': app}


def _verify_audio(path, content):
    try:
        with wave.open(io.BytesIO(content)) as audio:
            shape = audio.getframerate(), audio.getnchannels(), audio.getsampwidth()
            expected = audio.getnframes() * 2
            complete = len(audio.readframes(audio.getnframes())) == expected
    except (wave.Error, EOFError):
        raise BatchError(path.name + ': not a WAV file') from None
    if shape != (RATE, 1, 2):
        raise BatchError(path.name + ': not 16 kHz mono 16-bit')
    if not complete or not expected:
        raise BatchError(path.name + ': empty or truncated')
    return expected / 2 / RATE


class OwnerCorpus:
    def __init__(self, corpus):
        self.root = Path(corpus) / 'owner'

    def add_batch(self, batch):
        takes, records = _read_batch(Path(batch))
        index = self._index()
        new = {name: files for name, files in takes.items() if name not in index['takes']}
        for name in takes.keys() - new.keys():
            self._check_known(name, takes[name], index['takes'][name])
        merged, lines_added = self._merge_records(records, index['take_records'])
        for name, files in new.items():
            folder = self.root / 'takes' / name
            for filename, content in files.items():
                self._store(folder / filename, content)
            self._store(folder / 'take.json', _encode(
                {'take_record': None, 'model_outputs': {}, 'reference_transcript': None}))
            index['takes'][name] = {filename: _digest(content) for filename, content in files.items()}
        for name, content in merged.items():
            self._store(self.root / 'records' / name, content)
            index['take_records'][name] = {'bytes': len(content), 'sha256': _digest(content)}
        self._store(self.root / 'index.json', _encode(index))
        return BatchSummary(len(new), len(takes) - len(new), lines_added)

    def take_records(self):
        return [json.loads(line) for name in sorted(self._index()['take_records'])
                for line in (self.root / 'records' / name).read_bytes().splitlines()]

    def _merge_records(self, records, digests):
        merged, added = {}, 0
        for name, content in records.items():
            stored = b''
            if name in digests:
                path = self.root / 'records' / name
                stored = path.read_bytes() if path.is_file() else b''
                known = digests[name]
                if _digest(stored[:known['bytes']]) != known['sha256']:
                    raise BatchError(name + ': the stored copy is damaged')
            old = stored.splitlines()
            unseen = Counter(old)
            extra = []
            for line in content.splitlines():
                if unseen[line]:
                    unseen[line] -= 1
                else:
                    extra.append(line)
            merged[name] = b''.join(line + b'\n' for line in old + extra)
            added += len(extra)
        return merged, added

    def _store(self, path, content):
        if not path.resolve().is_relative_to(self.root.parent.resolve()):
            raise BatchError('the Owner corpus has a link leading out of the corpus folder')
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
            target.write(content)
        os.replace(target.name, path)
        if path.read_bytes() != content:
            raise BatchError(path.parent.name + '/' + path.name + ': the copy does not read back')

    def _check_known(self, name, files, digests):
        if {filename: _digest(content) for filename, content in files.items()} != digests:
            raise BatchError(name + ': differs from the take already in the Owner corpus')
        for filename, digest in digests.items():
            stored = self.root / 'takes' / name / filename
            if not stored.is_file() or _digest(stored.read_bytes()) != digest:
                raise BatchError(name + ': the stored copy is damaged')

    def takes(self):
        result = []
        for name in sorted(self._index()['takes']):
            folder = self.root / 'takes' / name
            app = json.loads((folder / 'app.json').read_text(encoding='utf-8'))
            state = json.loads((folder / 'take.json').read_text(encoding='utf-8'))
            result.append(CollectedTake(name, folder / 'audio.wav', app['text'], **state))
        return result

    def _index(self):
        path = self.root / 'index.json'
        if not path.exists():
            return {'takes': {}, 'take_records': {}}
        return json.loads(path.read_text(encoding='utf-8'))


def _encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def main(argv=None, corpus=CORPUS):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add', help='Verify, copy and index one batch folder', epilog=EXIT_STATUS)
    add.add_argument('batch', help='folder holding the batch, pulled or copied by hand')
    args = parser.parse_args(argv)
    try:
        summary = OwnerCorpus(corpus).add_batch(args.batch)
    except BatchError as error:
        print(f'Batch refused: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('Batch failed: inaccessible input or unreadable Owner corpus.', file=sys.stderr)
        return 1
    print(f'Batch verified: {summary.takes_added} new Collected takes, {summary.takes_present} already there, '
          f'{summary.record_lines_added} new Take record lines.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
