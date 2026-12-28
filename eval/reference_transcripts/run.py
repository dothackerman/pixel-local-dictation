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
DETECTORS = ' or '.join(option for option, local in voters.LOCAL_MODELS.items() if local.detects_language)
FALLBACK = next(option for option, local in voters.LOCAL_MODELS.items() if local.name == voters.HOSTED.fallbacks[0])
DESCRIPTION = ('The reference run cuts every Collected take of corpus/owner/ once into speech segments and '
               'transcribes them with one local Reference model, in the language of its Take record. Takes that model '
               'has already done are skipped. A take whose Take record names no language waits until a model that can '
               f'detect it (--model {DETECTORS}) has heard its longest segment: what it heard is kept beside the take, '
               'the Take record stays as pulled, and every model, the hosted one included, then runs the take in that '
               'language. A take in which neither German nor English is heard is left out (--ask-again asks once '
               'more). The hosted model never detects. '
               'On a take whose Take record names its language, a model that can detect the spoken language also '
               'reports it, heard on the longest segment; a detection that fails or cannot say queues the take in the '
               'vote. '
               'Start it with the Python of the environment of that model (see --model). With --openrouter the same '
               'segments also go to the hosted Reference model: that audio goes to OpenRouter (US address), then '
               'Mistral. If the hosted model cannot be reached (no connection, a read timeout, a 408 or a 5xx answer) '
               'or OpenRouter refuses every call (HTTP 401, 402 or 404, or 400 or 403 twice with no success between), '
               'the run stops calling it and, on this laptop, gives the takes without hosted output to the fallback of '
               f'the hosted Voter slot ({FALLBACK} unless corpus/{voters.CONFIG} names another), or names the command '
               'that does. A take refused alone (HTTP 400 or 403) fails and gets the same fallback while the run goes '
               'on. The hosted model gets the takes it was sent least often first, so a take it refused does not keep '
               'it from the others on a rerun. A fallback model transcribes only the takes it would vote on. A take '
               'without Cohere or Qwen output goes to the Review queue.')
EXIT_STATUS = ('Exit status: 0 no take failed, skipped takes and an unreachable hosted model the fallback filled in '
               'for included; 1 a take failed, a refused call included, or the model or the Owner corpus could not be '
               'read, or the OpenRouter gate refused, or the voters config is refused, or the hosted model was '
               'unreachable and the fallback could not be loaded; 2 wrong usage.')


ASK_AGAIN_HELP = ('forget what was heard in the named takes, or without a name in every take left out because no '
                  f'{" or ".join(store.LANGUAGES)} was heard, so that a detecting model is asked again, in this run if '
                  '--model names one. Use it when a take you spoke in one of those languages was left out; the same '
                  'model on the same audio is likely to answer the same, so it mostly helps after the model changed. '
                  'A language the Take record names and a take already transcribed are not touched.')


@dataclass(frozen=True)
class Summary:
    transcribed: int
    done: int
    skipped: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]
    not_found: tuple[tuple[str, str], ...] = ()
    waiting: tuple[str, ...] = ()
    unwanted: tuple[str, ...] = ()
    unreached: tuple[str, ...] = ()
    stopped: str | None = None
    refused: tuple[str, ...] = ()


class LocalMeter:
    stopped = None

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

    @property
    def detects(self):
        return getattr(self.model, 'detects_language', False)

    def find_language(self, audio):
        started = self.clock()
        try:
            return self.model.detect_language(audio) or UNDETECTED
        finally:
            self.spent += self.clock() - started

    def detected_language(self, audio):
        if not self.detects:
            return None
        try:
            return self.find_language(audio)
        except Exception:
            return UNDETECTED

    def speed(self):
        return {'run_seconds': self.spent, 'audio_seconds': self.heard}

    def save_cost(self, corpus, take_id):
        pass


class HostedMeter:
    detects = False

    def __init__(self, model, clock):
        self.model = model
        self.sent_before = model.usage.mark()

    @property
    def stopped(self):
        return self.model.stopped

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


def run_corpus(corpus, segmenter, model, clock=time.perf_counter, only=None):
    meter = meter_of(model)
    chosen = voters.configured(corpus.root.parent)
    refused = []

    def transcribe(take):
        metered = meter(model, clock)
        if settled := _settled(chosen, model.name, take, detects=metered.detects):
            return settled
        if not metered.stopped:
            try:
                return _run_take(corpus, take, segmenter, metered)
            except openrouter.Unreachable:
                pass
            except openrouter.TakeRefused:
                refused.append(take.id)
                raise
        return 'unreached'

    take_ids = corpus.take_ids() if only is None else only
    if meter is HostedMeter:
        take_ids = sorted(take_ids, key=lambda take_id: _times_sent(corpus, take_id))
    outcomes, counts, failed = batch.each_take(corpus, transcribe, take_ids)

    def ended(as_outcome):
        return tuple(take_id for take_id, outcome in outcomes.items() if outcome == as_outcome)

    not_found = tuple((take_id, corpus.take(take_id).state.heard_language) for take_id in ended('not-found'))
    return Summary(counts['transcribed'], counts['done'], ended('skipped'), failed, not_found, ended('waiting'),
                   ended('unwanted'), ended('unreached'), meter(model, clock).stopped, tuple(refused))


def _times_sent(corpus, take_id):
    try:
        return len(corpus.take(take_id).state.hosted_costs)
    except Exception:
        return 0


def _settled(chosen, name, take, *, detects):
    outputs = take.state.model_outputs
    if name in outputs:
        return 'done'
    language_state = take.language_state
    if language_state == store.LanguageState.NOT_FOUND:
        return 'not-found'
    if language_state == store.LanguageState.NAMED_OTHER:
        return 'skipped'
    if language_state == store.LanguageState.UNHEARD and not detects:
        return 'waiting'
    if voters.is_fallback(name) and not voters.would_vote_with(chosen, name, outputs):
        return 'unwanted'
    return None


def _longest(segments, pcm):
    return max(segments, key=lambda segment: segment.end - segment.start).audio(pcm)


def _run_take(corpus, take, segmenter, meter):
    with wave.open(str(take.audio)) as audio:
        pcm = audio.readframes(audio.getnframes())
    if take.state.segments is None:
        segments = segmenter(pcm)
        corpus.save_segments(take.id, [segment.stored() for segment in segments])
    else:
        segments = [Segment.restore(stored) for stored in take.state.segments]
    if take.language_state == store.LanguageState.UNHEARD:
        heard = meter.find_language(_longest(segments, pcm)) if segments else UNDETECTED
        corpus.save_heard_language(take.id, heard)
        take = corpus.take(take.id)
        if take.language is None:
            return 'not-found'
    language = take.language
    raw, normalised = [], []
    try:
        for number, segment in enumerate(segments):
            words = [segment.place(word) for word in meter.transcribe(segment.audio(pcm), language)]
            raw += [{**asdict(word), 'segment': number} for word in words]
            normalised += [{**asdict(word), 'segment': number} for word in _normalised(words, language)]
        reported = None
        if segments and take.language_state == store.LanguageState.NAMED:
            reported = meter.detected_language(_longest(segments, pcm))
    finally:
        meter.save_cost(corpus, take.id)
    corpus.save_model_output(take.id, meter.model.name,
                             {'language': language, 'raw': raw, 'normalised': normalised, **meter.speed()},
                             reported_language=reported)
    return 'transcribed'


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
    parser.add_argument('--ask-again', nargs='*', metavar='TAKE', help=ASK_AGAIN_HELP)
    args = parser.parse_args(argv)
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
        if args.ask_again is not None:
            _forget_heard(store.OwnerCorpus(corpus), args.ask_again)
        if local:
            status |= _report(local.name, run_corpus(store.OwnerCorpus(corpus), segmenter, local))
        del local
        if hosted:
            summary = run_corpus(store.OwnerCorpus(corpus), segmenter, hosted)
            status |= _report(hosted.name, summary)
            if summary.stopped:
                print(f'{summary.stopped}: no further calls in this run. '
                      f'Takes left without its output: {len(summary.failed) + len(summary.unreached)}.')
            if summary.stopped or summary.refused:
                only = None if summary.stopped else summary.refused
                status |= _fill_hosted_voter_slot(store.OwnerCorpus(corpus), chosen, args.models, load, only)
    except (FileNotFoundError, ImportError, openrouter.Refused, voters.Refused, store.CorpusError) as error:
        print(f'The reference run failed: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('The reference run failed: unreadable model or Owner corpus.', file=sys.stderr)
        return 1
    if hosted:
        print(hosted.usage.line())
    return status


def _forget_heard(corpus, named):
    if unknown := sorted(set(named) - set(corpus.take_ids())):
        raise store.CorpusError(', '.join(unknown) + ': not a take of the Owner corpus')
    asked = sorted(set(named)) or [take.id for take in corpus.takes()
                                   if take.language_state == store.LanguageState.NOT_FOUND]
    forgotten = [take_id for take_id in asked if corpus.forget_heard_language(take_id)]
    print(f'Forgot what was heard in {_listed(forgotten)}.' if forgotten else 'No take has anything heard to forget.')
    if kept := [take_id for take_id in asked if take_id not in forgotten]:
        print(f'Left as they are, nothing heard to forget or already transcribed: {_listed(kept)}.')


def _fill_hosted_voter_slot(corpus, chosen, models, load, only):
    name = chosen.get(voters.HOSTED.key, voters.LOCAL_MODELS[FALLBACK].name)
    option, fallback = next((option, local) for option, local in voters.LOCAL_MODELS.items() if local.name == name)
    outcomes, _, _ = batch.each_take(corpus, lambda take: _settled(chosen, name, take, detects=False) is None, only)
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
    return _report(model.name, run_corpus(corpus, segmenter, model, only=only))


def _listed(items):
    return f'{len(items)} ({", ".join(items)})'


def _report(name, summary):
    print(f'The reference run with {name}: {summary.transcribed} transcribed, {summary.done} already done, '
          f'{len(summary.skipped) + len(summary.not_found) + len(summary.waiting)} skipped, '
          f'{len(summary.failed)} failed.')
    if summary.unwanted:
        print(f'Not transcribed, {name} would not vote on them: {len(summary.unwanted)}.')
    languages = ' or '.join(store.LANGUAGES)
    if summary.skipped:
        print(f'Skipped, its Take record names another language than {languages}: {_listed(summary.skipped)}')
    if summary.not_found:
        heard = [f'{take_id}: {answer}' for take_id, answer in summary.not_found]
        print(f'Skipped, heard no {languages}: {_listed(heard)}')
    if summary.waiting:
        print(f'Skipped, waiting for a model that can tell the language: {_listed(summary.waiting)}. '
              f'Run with --model {DETECTORS} first, then this command again.')
    return batch.report_failures(summary.failed)


if __name__ == '__main__':
    raise SystemExit(main())
