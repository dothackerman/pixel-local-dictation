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
from reference_transcripts import batch, local_model, openrouter, sherpa, voters
from reference_transcripts.segment import Segment, Word

REPOSITORY = Path(__file__).resolve().parents[2]
MODELS = REPOSITORY / 'models'
UNDETECTED = 'undetected'
FALLBACK = next(option for option, local in voters.LOCAL_MODELS.items() if local.name == voters.HOSTED.fallbacks[0])
DESCRIPTION = ('The reference run cuts every Collected take of corpus/owner/ once into speech segments and '
               'transcribes them with one local Reference model, in the language of its Take record. Takes that model '
               'has already done are skipped. A model that can detect the spoken language also reports it, heard on '
               'the longest segment of each take; a detection that fails or cannot say queues the take in the vote. '
               'Start it with the Python of the environment of that model (see --model). With --openrouter the same '
               'segments also go to the hosted Reference model: that audio goes to OpenRouter (US address), then '
               'Mistral. If the hosted model cannot be reached (no connection, a read timeout or a 5xx answer) or '
               'OpenRouter refuses a call (HTTP 400, 401, 402, 403 or 404), the run stops calling it and, on this '
               f'laptop, gives the takes without hosted output to the fallback of the hosted Voter slot ({FALLBACK} '
               f'unless corpus/{voters.CONFIG} names another), or names the command that does. A fallback model '
               'transcribes only the takes it would vote on. A take without Cohere or Qwen output goes to the Review '
               'queue.')
EXIT_STATUS = ('Exit status: 0 no take failed, skipped takes and an unreachable hosted model the fallback filled in '
               'for included; 1 a take failed, a refused call included, or the model or the Owner corpus could not be '
               'read, or the OpenRouter gate refused, or the voters config is refused, or the hosted model was '
               'unreachable and the fallback could not be loaded; 2 wrong usage.')


@dataclass(frozen=True)
class Summary:
    transcribed: int
    done: int
    skipped: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]
    unwanted: tuple[str, ...] = ()
    unreached: tuple[str, ...] = ()
    outage: str | None = None
    refusal: str | None = None


class LocalMeter:
    outage = None
    refusal = None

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
        self.sent_before = model.usage.mark()

    @property
    def outage(self):
        return self.model.outage

    @property
    def refusal(self):
        return self.model.refusal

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


def run_corpus(corpus, segmenter, model, clock=time.perf_counter):
    meter = meter_of(model)
    chosen = voters.configured(corpus.root.parent)

    def transcribe(take):
        if settled := _settled(chosen, model.name, take):
            return settled
        metered = meter(model, clock)
        if not (metered.outage or metered.refusal):
            try:
                _run_take(corpus, take, segmenter, metered, take.language)
                return 'transcribed'
            except Exception:
                if not metered.outage:
                    raise
        return 'unreached'

    outcomes, counts, failed = batch.each_take(corpus, transcribe)

    def ended(as_outcome):
        return tuple(take_id for take_id, outcome in outcomes.items() if outcome == as_outcome)

    return Summary(counts['transcribed'], counts['done'], ended('skipped'), failed, ended('unwanted'),
                   ended('unreached'), meter(model, clock).outage, meter(model, clock).refusal)


def _settled(chosen, name, take):
    outputs = take.state.model_outputs
    if name in outputs:
        return 'done'
    if take.language is None:
        return 'skipped'
    if voters.is_fallback(name) and not voters.would_vote_with(chosen, name, outputs):
        return 'unwanted'
    return None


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
    return score.transcript_words(text, language, drop_fillers=True)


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
    local = voters.LOCAL_MODELS.get(name)
    local_model.require_files(models, (sherpa.VAD_FILE, *(local.files if local else ())))
    return sherpa.load(models), local.load(models) if local else None


def main(argv=None, corpus=store.CORPUS, load=_load, open_hosted=openrouter.open_model):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    environments = ', '.join(f'{name}: {local.environment}' for name, local in voters.LOCAL_MODELS.items())
    parser.add_argument('--model', choices=voters.LOCAL_MODELS, default='cohere',
                        help=f'the local Reference model, with its Python environment ({environments}); '
                             'default: %(default)s')
    parser.add_argument('--models', type=Path, default=MODELS,
                        help='folder with silero_vad.onnx and the model folders (default: models/ of this checkout)')
    parser.add_argument('--openrouter', action='store_true', help=openrouter.HELP)
    parser.add_argument('--mistral', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.mistral:
        parser.error(openrouter.FORMER_FLAG)
    try:
        chosen = voters.configured(corpus)
        hosted = open_hosted(corpus) if args.openrouter else None
        status = 0
        try:
            segmenter, local = load(args.model, args.models)
        except (FileNotFoundError, ImportError) as error:
            if not hosted:
                raise
            print(f'The local model {args.model} cannot be loaded: {error}')
            segmenter, local = load(None, args.models)
            status = 1
        if local:
            status |= _report(local.name, run_corpus(store.OwnerCorpus(corpus), segmenter, local))
        del local
        if hosted:
            summary = run_corpus(store.OwnerCorpus(corpus), segmenter, hosted)
            status |= _report(hosted.name, summary)
            if summary.outage or summary.refusal:
                why = (f'The hosted Reference model is unreachable through OpenRouter ({summary.outage})'
                       if summary.outage else f'OpenRouter refused the call ({summary.refusal})')
                print(f'{why}: no further calls in this run. '
                      f'Takes left without its output: {len(summary.failed) + len(summary.unreached)}.')
                status |= _fill_hosted_voter_slot(store.OwnerCorpus(corpus), chosen, args.models, load)
    except (FileNotFoundError, ImportError, openrouter.Refused, voters.Refused) as error:
        print(f'The reference run failed: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('The reference run failed: unreadable model or Owner corpus.', file=sys.stderr)
        return 1
    if hosted:
        print(hosted.usage.line())
    return status


def _fill_hosted_voter_slot(corpus, chosen, models, load):
    name = chosen.get(voters.HOSTED.key, voters.LOCAL_MODELS[FALLBACK].name)
    option, fallback = next((option, local) for option, local in voters.LOCAL_MODELS.items() if local.name == name)
    outcomes, _, _ = batch.each_take(corpus, lambda take: _settled(chosen, name, take) is None)
    if not any(outcomes.values()):
        print(f'No take is left for {name} to fill in.')
        return 0
    gc.collect()
    try:
        segmenter, model = load(option, models)
    except Exception as error:
        command = [str(REPOSITORY / fallback.environment / 'bin' / 'python'), str(Path(__file__).resolve()),
                   '--model', option, *(['--models', str(models)] if models != MODELS else [])]
        why = error if isinstance(error, (FileNotFoundError, ImportError)) else type(error).__name__
        print(f'The hosted Voter slot is still open, this Python cannot load {name}: {why}\n'
              f'To fill it, run: {shlex.join(command)}')
        return 1
    print(f'Filling the hosted Voter slot with {name} on this laptop: no audio leaves it.')
    return _report(model.name, run_corpus(corpus, segmenter, model))


def _report(name, summary):
    print(f'The reference run with {name}: {summary.transcribed} transcribed, {summary.done} already done, '
          f'{len(summary.skipped)} skipped, {len(summary.failed)} failed.')
    if summary.unwanted:
        print(f'Not transcribed, {name} would not vote on them: {len(summary.unwanted)}.')
    if summary.skipped:
        print(f'Skipped, no Take record with language {" or ".join(store.LANGUAGES)}: {", ".join(summary.skipped)}')
    return batch.report_failures(summary.failed)


if __name__ == '__main__':
    raise SystemExit(main())
