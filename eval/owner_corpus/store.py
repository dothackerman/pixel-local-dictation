import argparse
import contextlib
import fcntl
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import wave
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path

RATE = 16000
CORPUS = Path(__file__).resolve().parents[2] / 'corpus'
LANGUAGES = ('de', 'en')
DESCRIPTION = ('Owner corpus store. add verifies one batch folder (Collected takes as NAME.wav with NAME.json, '
               'Take records as *.jsonl) and copies it into corpus/owner/ of this checkout. A batch with any '
               'problem stores nothing. The batch folder is left as it is, so keep it inside corpus/.')
EXIT_STATUS = 'Exit status: 0 batch verified and indexed; 1 batch refused or a file error; 2 wrong usage.'


class LanguageState(StrEnum):
    NAMED = 'named'
    NAMED_OTHER = 'named-other'
    FOUND = 'found'
    NOT_FOUND = 'not-found'
    UNHEARD = 'unheard'


class DecisionKind(StrEnum):
    REVIEW = 'review'
    SPOT_CHECK = 'spot-check'
    SKIP = 'skip'


@dataclass(frozen=True)
class OwnerDecision:
    kind: DecisionKind
    seconds: float
    at: str
    words_changed: bool | None = None

    def __post_init__(self):
        object.__setattr__(self, 'kind', DecisionKind(self.kind))


@dataclass(frozen=True)
class TakeState:
    model_outputs: dict = field(default_factory=dict)
    reference_transcript: str | None = None
    segments: list | None = None
    review: dict | None = None
    hosted_costs: list = field(default_factory=list)
    owner_reviews: list = field(default_factory=list)
    voters: list | None = None
    heard_language: str | None = None

    def encode(self):
        return _encode(asdict(self))

    @classmethod
    def decode(cls, content):
        fields = json.loads(content)
        fields.pop('take_record', None)
        state = cls(**fields)
        return replace(state, owner_reviews=[OwnerDecision(**stored) for stored in state.owner_reviews])


@dataclass(frozen=True)
class CollectedTake:
    id: str
    audio: Path
    app_transcript: str | None
    take_record: dict | None
    state: TakeState

    @property
    def language(self):
        language = self._named_language or self.state.heard_language
        return language if language in LANGUAGES else None

    @property
    def language_state(self):
        if self._named_language:
            return LanguageState.NAMED if self.language else LanguageState.NAMED_OTHER
        if self.state.heard_language is None:
            return LanguageState.UNHEARD
        return LanguageState.FOUND if self.language else LanguageState.NOT_FOUND

    @property
    def _named_language(self):
        return (self.take_record or {}).get('language')

    def required_language(self):
        if self.language is None:
            raise MissingLanguage(f'its Take record names no language, {" or ".join(LANGUAGES)}')
        return self.language

    @property
    def audio_sha256(self):
        return _digest(self.audio.read_bytes())

    @property
    def settled(self):
        return self.state.reference_transcript is not None

    @property
    def in_review_queue(self):
        return self.state.review is not None and not self.settled


@dataclass(frozen=True)
class BatchSummary:
    takes_added: int
    takes_present: int
    record_lines_added: int
    record_files_skipped: tuple[str, ...]


@dataclass(frozen=True)
class Batch:
    name: str | None
    added: str | None
    take_ids: tuple[str, ...]


class CorpusError(ValueError):
    pass


class MissingLanguage(CorpusError):
    pass


def _read_batch(batch):
    if not batch.is_dir():
        raise CorpusError('the batch is not a folder')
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
            except CorpusError as error:
                problems.append(str(error))
        elif partner is None:
            problems.append(name + ': not part of a Collected take')
        elif partner not in entries:
            problems.append(name + ': ' + partner + ' is missing')
        elif suffix == '.wav':
            try:
                takes[stem] = _read_take(path, entries[partner])
            except CorpusError as error:
                problems.append(str(error))
    if problems:
        raise CorpusError('; '.join(problems))
    if not takes and not records:
        raise CorpusError('no takes or Take records in the batch')
    return takes, records


def _read_records(path):
    content = path.read_bytes()
    try:
        if not content.endswith(b'\n'):
            raise ValueError
        if not all(isinstance(json.loads(line.decode('utf-8')), dict) for line in content.splitlines()):
            raise ValueError
    except ValueError:
        raise CorpusError(path.name + ': not complete Take record lines') from None
    return content


def _read_take(audio, sidecar):
    audio_bytes, sidecar_bytes = audio.read_bytes(), sidecar.read_bytes()
    try:
        sidecar_fields = json.loads(sidecar_bytes.decode('utf-8'))
        if not isinstance(sidecar_fields['text'], (str, type(None))):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise CorpusError(sidecar.name + ': no readable app transcript') from None
    if not isinstance(sidecar_fields.get('takeRecord', {}), dict):
        raise CorpusError(sidecar.name + ': the Take record is not an object')
    seconds = _verify_audio(audio, audio_bytes)
    stated = sidecar_fields.get('audioSeconds')
    if stated is not None and (not isinstance(stated, (int, float)) or abs(stated - seconds) > 0.01):
        raise CorpusError(audio.name + ': length differs from the one in ' + sidecar.name)
    return {'audio.wav': audio_bytes, 'app.json': sidecar_bytes}


def _verify_audio(path, content):
    try:
        with wave.open(io.BytesIO(content)) as audio:
            shape = audio.getframerate(), audio.getnchannels(), audio.getsampwidth()
            expected = audio.getnframes() * 2
            complete = len(audio.readframes(audio.getnframes())) == expected
    except (wave.Error, EOFError):
        raise CorpusError(path.name + ': not a WAV file') from None
    if shape != (RATE, 1, 2):
        raise CorpusError(path.name + ': not 16 kHz mono 16-bit')
    if not complete or not expected:
        raise CorpusError(path.name + ': empty or truncated')
    return expected / 2 / RATE


class OwnerCorpus:
    def __init__(self, corpus):
        self.root = Path(corpus) / 'owner'
        self._held = threading.local()

    @contextlib.contextmanager
    def locked(self):
        if getattr(self._held, 'locked', False):
            yield
            return
        path = self.root / 'lock'
        self._refuse_outside(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'ab') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self._held.locked = True
            try:
                yield
            finally:
                self._held.locked = False

    def add_batch(self, batch):
        takes, records = _read_batch(Path(batch))
        with self.locked():
            return self._add(Path(batch), takes, records)

    def _add(self, batch, takes, records):
        index = self._index()
        new = {name: files for name, files in takes.items() if name not in index['takes']}
        for name in takes.keys() - new.keys():
            self._check_known(name, takes[name], index['takes'][name])
        merged, lines_added, skipped = self._merge_records(records, index['take_records'])
        for name, files in new.items():
            folder = self.root / 'takes' / name
            for filename, content in files.items():
                self._store(folder / filename, content)
            self._store(folder / 'take.json', TakeState().encode())
            index['takes'][name] = {filename: _digest(content) for filename, content in files.items()}
        if new:
            index.setdefault('batches', []).append(
                {'name': batch.resolve().name, 'added': _now(), 'takes': sorted(new)})
        for name, (content, added) in merged.items():
            self._store(self.root / 'records' / name, content)
            index['take_records'][name] = {'bytes': len(content), 'sha256': _digest(content), 'added': added}
        self._store(self.root / 'index.json', _encode(index))
        return BatchSummary(len(new), len(takes) - len(new), lines_added, tuple(skipped))

    def batches(self):
        index = self._index()
        recorded = [Batch(batch['name'], batch['added'], tuple(batch['takes'])) for batch in index.get('batches', [])]
        unrecorded = sorted(index['takes'].keys() - {take_id for batch in recorded for take_id in batch.take_ids})
        return ([Batch(None, None, tuple(unrecorded))] if unrecorded else []) + recorded

    def take_records(self):
        return [json.loads(line) for name, known in sorted(self._index()['take_records'].items())
                for line in (self.root / 'records' / name).read_bytes()[:known['bytes']].splitlines()]

    def save_report(self, name, report):
        path = self.root / 'reports' / name
        self._store(path, _encode(report))
        return path

    def save_hosted_run_cost(self, run_id, cost):
        self._store(self.root / 'hosted_runs' / f'{run_id}.json', _encode(cost))

    def add_hosted_take_cost(self, take_id, cost):
        self._change(take_id, lambda state: replace(state, hosted_costs=[*state.hosted_costs, cost]))

    def save_segments(self, take_id, segments):
        def change(state):
            if state.segments is not None:
                raise CorpusError(take_id + ': segments are already stored')
            return replace(state, segments=segments)

        self._change(take_id, change)

    def save_model_output(self, take_id, model, output, reported_language=None):
        if reported_language is not None:
            output = {**output, 'reported_language': reported_language}
        self._change(take_id, lambda state: replace(state, model_outputs={**state.model_outputs, model: output}))

    def save_heard_language(self, take_id, heard):
        with self.locked():
            if self.take(take_id).language_state != LanguageState.UNHEARD:
                raise CorpusError(take_id + ': has a named language or was heard already')
            self._change(take_id, lambda state: replace(state, heard_language=heard))

    def forget_heard_language(self, take_id):
        with self.locked():
            _, state = self._state(take_id)
            if state.heard_language is None or state.model_outputs:
                return False
            self._change(take_id, lambda state: replace(state, heard_language=None))
            return True

    def accept_reference_transcript(self, take_id, text, voters=None):
        if not isinstance(text, str):
            raise CorpusError(take_id + ': no Reference transcript to accept')
        self._change(take_id, lambda state: replace(_settled(take_id, state, text, None), voters=voters))

    def queue_for_review(self, take_id, review, voters=None):
        def change(state):
            if state.reference_transcript is not None:
                raise CorpusError(take_id + ': already has a Reference transcript')
            return replace(state, review=review, voters=voters)

        self._change(take_id, change)

    def save_owner_decision(self, take_id, decision, text=None, replaces=None):
        def change(state):
            if text is not None:
                state = _settled(take_id, state, text, replaces)
            return replace(state, owner_reviews=[*state.owner_reviews, decision])

        self._change(take_id, change)

    def _change(self, take_id, change):
        with self.locked():
            path, state = self._state(take_id)
            self._store(path, change(state).encode())

    def review_queue(self):
        return [take for take in self.takes() if take.in_review_queue]

    def _state(self, take_id):
        if take_id not in self._index()['takes']:
            raise CorpusError(take_id + ': not a take of the Owner corpus')
        path = self.root / 'takes' / take_id / 'take.json'
        return path, TakeState.decode(path.read_bytes())

    def _merge_records(self, records, index):
        merged, lines_added, skipped = {}, 0, []
        for name, content in records.items():
            stored, added = b'', []
            if name in index:
                path = self.root / 'records' / name
                known = index[name]
                stored = path.read_bytes()[:known['bytes']] if path.is_file() else b''
                if _digest(stored) != known['sha256']:
                    raise CorpusError(name + ': the stored copy is damaged')
                added = known['added']
            file = {'bytes': len(content), 'sha256': _digest(content)}
            if file in added:
                skipped.append(name)
                rest = b''
            else:
                start = max((earlier['bytes'] for earlier in added
                             if _digest(content[:earlier['bytes']]) == earlier['sha256']), default=0)
                rest = content[start:]
                added = [*added, file]
            merged[name] = stored + rest, added
            lines_added += rest.count(b'\n')
        return merged, lines_added, skipped

    def _refuse_outside(self, path):
        if not path.resolve().is_relative_to(self.root.parent.resolve()):
            raise CorpusError('the Owner corpus has a link leading out of the corpus folder')

    def _store(self, path, content):
        self._refuse_outside(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        os.replace(target.name, path)
        if path.read_bytes() != content:
            raise CorpusError(path.parent.name + '/' + path.name + ': the copy does not read back')
        self._sync_folders(path)

    def _sync_folders(self, path):
        for folder in path.parents:
            _sync(folder)
            if folder == self.root.parent.parent:
                return

    def _check_known(self, name, files, digests):
        if {filename: _digest(content) for filename, content in files.items()} != digests:
            raise CorpusError(name + ': differs from the take already in the Owner corpus')
        for filename, digest in digests.items():
            stored = self.root / 'takes' / name / filename
            if not stored.is_file() or _digest(stored.read_bytes()) != digest:
                raise CorpusError(name + ': the stored copy is damaged')
            _sync(stored)
            self._sync_folders(stored)

    def takes(self):
        return [self.take(name) for name in self.take_ids()]

    def take_ids(self):
        return sorted(self._index()['takes'])

    def take(self, take_id):
        folder = self.root / 'takes' / take_id
        sidecar = json.loads((folder / 'app.json').read_text(encoding='utf-8'))
        state = TakeState.decode((folder / 'take.json').read_bytes())
        return CollectedTake(take_id, folder / 'audio.wav', sidecar['text'], sidecar.get('takeRecord'), state)

    def _index(self):
        path = self.root / 'index.json'
        if not path.exists():
            return {'takes': {}, 'take_records': {}}
        return json.loads(path.read_text(encoding='utf-8'))


def _settled(take_id, state, text, replaces):
    if state.reference_transcript != replaces:
        raise CorpusError(take_id + ': already has a Reference transcript other than the one named')
    return replace(state, reference_transcript=text, review=None)


def _now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def _sync(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def main(argv=None, corpus=CORPUS):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add', help='Verify, copy and index one batch folder', epilog=EXIT_STATUS)
    add.add_argument('batch', help='folder holding the batch, pulled or copied by hand; put it inside corpus/, '
                                   'where recordings belong, because its files are left in place')
    args = parser.parse_args(argv)
    try:
        summary = OwnerCorpus(corpus).add_batch(args.batch)
    except CorpusError as error:
        print(f'Batch refused: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('Batch failed: inaccessible input or unreadable Owner corpus.', file=sys.stderr)
        return 1
    print(f'Batch verified: {summary.takes_added} new Collected takes, {summary.takes_present} already there, '
          f'{summary.record_lines_added} new Take record lines.')
    if skipped := summary.record_files_skipped:
        files = 'file' if len(skipped) == 1 else 'files'
        print(f'Skipped {len(skipped)} record {files} already added: {", ".join(skipped)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
