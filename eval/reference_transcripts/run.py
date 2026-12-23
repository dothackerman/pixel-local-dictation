import argparse
import gc
import shlex
import sys
import time
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from owner_corpus import store
from reference_transcripts import batch, cohere, local_model, mistral, qwen, sherpa, voxtral_mini, whisper
from reference_transcripts.segment import Segment, Word

REPOSITORY = Path(__file__).resolve().parents[2]
MODELS = REPOSITORY / 'models'
UNDETECTED = 'undetected'
FALLBACK = 'voxtral-mini'
LOCAL_MODELS = {'cohere': cohere.LOCAL, 'qwen': qwen.LOCAL, 'whisper': whisper.LOCAL,
                'voxtral-mini': voxtral_mini.LOCAL}
DESCRIPTION = ('The reference run cuts every Collected take of corpus/owner/ once into speech segments and '
               'transcribes them with one local Reference model, in the language of its Take record. Takes that model '
               'has already done are skipped. A model that can detect the spoken language also reports it, heard on '
               'the longest segment of each take; a detection that fails or cannot say queues the take in the vote. '
               'Start it with the Python of the environment of that model (see --model). With --mistral the same '
               'segments also go to the hosted Reference model. If Mistral cannot be reached (no connection, a '
               'timeout or a 5xx answer), the run stops calling it and, on this laptop, gives the takes without hosted '
               f'output to {FALLBACK}, or names the command that does.')
EXIT_STATUS = ('Exit status: 0 no take failed, skipped takes and an unreachable Mistral the fallback filled in for '
               'included; 1 a take failed, or the model or the Owner corpus could not be read, or the Mistral gate '
               'refused, or Mistral was unreachable and the fallback could not be loaded; 2 wrong usage.')


@dataclass(frozen=True)
class Summary:
    transcribed: int
    done: int
    skipped: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]
    unreached: tuple[str, ...] = ()
    outage: str | None = None


class LocalMeter:
    def __init__(self, model, clock):
        self.model = model
        self.clock = clock
        self.spent = 0
        self.heard = 0

    def transcribe(self, audio, language):
        started = self.clock()
        words = self.model.transcribe(audio, language)
        self.spent += self.clock() - started
        self.heard += len(audio) / 2 / store.RATE
        return words

    def detected_language(self, audio):
        if (detect := getattr(self.model, 'detect_language', None)) is None:
            return None
        started = self.clock()
        try:
            language = detect(audio)
        except Exception:
            language = None
        self.spent += self.clock() - started
        return language or UNDETECTED

    def speed(self):
        return {'run_seconds': self.spent, 'audio_seconds': self.heard}

    def save_cost(self, corpus, take_id):
        pass


class HostedMeter:
    def __init__(self, model, clock):
        self.model = model
        self.sent_before = model.usage.seconds

    def transcribe(self, audio, language):
        return self.model.transcribe(audio, language)

    def detected_language(self, audio):
        return None

    def speed(self):
        return {}

    def save_cost(self, corpus, take_id):
        if cost := self.model.usage.since(self.sent_before):
            corpus.add_hosted_take_cost(take_id, cost)


def meter_of(model):
    return HostedMeter if hasattr(model, 'usage') else LocalMeter


def run_corpus(corpus, segmenter, model, clock=time.perf_counter, instead_of=None):
    meter = meter_of(model)
    outages = []

    def transcribe(take):
        if {model.name, instead_of} & take.state.model_outputs.keys():
            return 'done'
        if (language := take.language) is None:
            return 'skipped'
        if not outages:
            try:
                _run_take(corpus, take, segmenter, meter(model, clock), language)
                return 'transcribed'
            except mistral.Unreachable as error:
                outages.append(str(error))
        return 'unreached'

    outcomes, counts, failed = batch.each_take(corpus, transcribe)

    def ended(as_outcome):
        return tuple(take_id for take_id, outcome in outcomes.items() if outcome == as_outcome)

    return Summary(counts['transcribed'], counts['done'], ended('skipped'), failed, ended('unreached'),
                   next(iter(outages), None))


def _run_take(corpus, take, segmenter, meter, language):
    with wave.open(str(take.audio)) as audio:
        pcm = audio.readframes(audio.getnframes())
    if take.state.segments is None:
        segments = segmenter(pcm)
        corpus.save_segments(take.id, [segment.stored() for segment in segments])
    else:
        segments = [Segment.restore(stored) for stored in take.state.segments]
    raw, normalised = [], []
    try:
        for number, segment in enumerate(segments):
            words = [segment.place(word) for word in meter.transcribe(segment.audio(pcm), language)]
            raw += [{**asdict(word), 'segment': number} for word in words]
            normalised += [{**asdict(word), 'segment': number} for word in _normalised(words, language)]
        reported = None
        if segments:
            longest = max(segments, key=lambda segment: segment.end - segment.start)
            reported = meter.detected_language(longest.audio(pcm))
    finally:
        meter.save_cost(corpus, take.id)
    corpus.save_model_output(take.id, meter.model.name,
                             {'language': language, 'raw': raw, 'normalised': normalised, **meter.speed()},
                             reported_language=reported)


def _scored_words(words, language):
    text = ' '.join(word.text for word in words)
    return score.normalise(text, language, drop_fillers=True)


def _normalised(words, language):
    result = []
    while words:
        whole = _scored_words(words, language)
        for size in range(1, len(words) + 1):
            head = _scored_words(words[:size], language)
            if head + _scored_words(words[size:], language) == whole:
                break
        result += [Word(text, words[0].start, words[size - 1].end) for text in head]
        words = words[size:]
    return result


def _load(name, models):
    local = LOCAL_MODELS[name]
    local_model.require_files(models, (sherpa.VAD_FILE, *local.files))
    return sherpa.load(models), local.load(models)


def main(argv=None, corpus=store.CORPUS, load=_load, open_hosted=mistral.open_model):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    environments = ', '.join(f'{name}: {local.environment}' for name, local in LOCAL_MODELS.items())
    parser.add_argument('--model', choices=LOCAL_MODELS, default='cohere',
                        help=f'the local Reference model, with its Python environment ({environments}); '
                             'default: %(default)s')
    parser.add_argument('--models', type=Path, default=MODELS,
                        help='folder with silero_vad.onnx and the model folders (default: models/ of this checkout)')
    parser.add_argument('--mistral', action='store_true', help=mistral.HELP)
    args = parser.parse_args(argv)
    try:
        hosted = open_hosted(corpus) if args.mistral else None
        segmenter, local = load(args.model, args.models)
        status = _report(local.name, run_corpus(store.OwnerCorpus(corpus), segmenter, local))
        del local
        if hosted:
            summary = run_corpus(store.OwnerCorpus(corpus), segmenter, hosted)
            status |= _report(hosted.name, summary)
            if summary.outage:
                status |= _fill_hosted_slot(store.OwnerCorpus(corpus), args.models, load)
    except (FileNotFoundError, ImportError, mistral.Refused) as error:
        print(f'The reference run failed: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('The reference run failed: unreadable model or Owner corpus.', file=sys.stderr)
        return 1
    if hosted:
        print(hosted.usage.line())
    return status


def _fill_hosted_slot(corpus, models, load):
    fallback = LOCAL_MODELS[FALLBACK]

    def lacking(take):
        return take.language is not None and not {mistral.MODEL, fallback.name} & take.state.model_outputs.keys()

    outcomes, _, _ = batch.each_take(corpus, lacking)
    if not any(outcomes.values()):
        print(f'No take is left for {fallback.name} to fill in.')
        return 0
    gc.collect()
    try:
        segmenter, model = load(FALLBACK, models)
    except Exception as error:
        command = [str(REPOSITORY / fallback.environment / 'bin' / 'python'), str(Path(__file__).resolve()),
                   '--model', FALLBACK, *(['--models', str(models)] if models != MODELS else [])]
        why = error if isinstance(error, (FileNotFoundError, ImportError)) else type(error).__name__
        print(f'The hosted slot is still open, this Python cannot load {fallback.name}: {why}\n'
              f'To fill it, run: {shlex.join(command)}')
        return 1
    print(f'Filling the hosted slot with {fallback.name} on this laptop: no audio leaves it.')
    return _report(model.name, run_corpus(corpus, segmenter, model, instead_of=mistral.MODEL))


def _report(name, summary):
    print(f'The reference run with {name}: {summary.transcribed} transcribed, {summary.done} already done, '
          f'{len(summary.skipped)} skipped, {len(summary.failed)} failed.')
    if summary.outage:
        print(f'Mistral is unreachable ({summary.outage}): no further calls in this run. '
              f'Takes left without its output: {len(summary.unreached)}.')
    if summary.skipped:
        print(f'Skipped, no Take record with language {" or ".join(store.LANGUAGES)}: {", ".join(summary.skipped)}')
    return batch.report_failures(summary.failed)


if __name__ == '__main__':
    raise SystemExit(main())
