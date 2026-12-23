import argparse
import sys
import time
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from owner_corpus import store
from reference_transcripts import batch, cohere, mistral, sherpa
from reference_transcripts.segment import Segment, Word

LANGUAGES = ('de', 'en')
MODELS = Path(__file__).resolve().parents[2] / 'models'
LOCAL_MODELS = {'cohere': cohere}
DESCRIPTION = ('The reference run cuts every Collected take of corpus/owner/ once into speech segments and '
               'transcribes them with one local Reference model, in the language of its Take record. Takes that model '
               'has already done are skipped. Start it with the Python of the environment of that model (see --model). '
               'With --mistral the same segments also go to the hosted Reference model.')
EXIT_STATUS = ('Exit status: 0 no take failed, skipped takes included; 1 a take failed, or the model or the '
               'Owner corpus could not be read, or the Mistral gate refused; 2 wrong usage.')


@dataclass(frozen=True)
class Summary:
    transcribed: int
    done: int
    skipped: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]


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

    def speed(self):
        return {}

    def save_cost(self, corpus, take_id):
        if cost := self.model.usage.since(self.sent_before):
            corpus.add_hosted_take_cost(take_id, cost)


def meter_of(model):
    return HostedMeter if hasattr(model, 'usage') else LocalMeter


def run_corpus(corpus, segmenter, model, clock=time.perf_counter):
    meter = meter_of(model)

    def transcribe(take):
        if model.name in take.state.model_outputs:
            return 'done'
        if (language := _language(take.state.take_record)) is None:
            return 'skipped'
        _run_take(corpus, take, segmenter, meter(model, clock), language)
        return 'transcribed'

    outcomes, counts, failed = batch.each_take(corpus, transcribe)
    skipped = tuple(take_id for take_id, outcome in outcomes.items() if outcome == 'skipped')
    return Summary(counts['transcribed'], counts['done'], skipped, failed)


def _language(record):
    language = (record or {}).get('language')
    return language if language in LANGUAGES else None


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
    finally:
        meter.save_cost(corpus, take.id)
    corpus.save_model_output(take.id, meter.model.name,
                             {'language': language, 'raw': raw, 'normalised': normalised, **meter.speed()})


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
    return sherpa.load(models), LOCAL_MODELS[name].load(models)


def main(argv=None, corpus=store.CORPUS, load=_load, open_hosted=mistral.open_model):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    environments = ', '.join(f'{name}: {model.ENVIRONMENT}' for name, model in LOCAL_MODELS.items())
    parser.add_argument('--model', choices=LOCAL_MODELS, default='cohere',
                        help=f'the local Reference model, with its Python environment ({environments}); '
                             'default: %(default)s')
    parser.add_argument('--models', type=Path, default=MODELS,
                        help='folder with silero_vad.onnx and the model folder (default: models/ of this checkout)')
    parser.add_argument('--mistral', action='store_true', help=mistral.HELP)
    args = parser.parse_args(argv)
    try:
        hosted = open_hosted(corpus) if args.mistral else None
        segmenter, local = load(args.model, args.models)
        status = 0
        for model in filter(None, (local, hosted)):
            status |= _report(model.name, run_corpus(store.OwnerCorpus(corpus), segmenter, model))
    except (FileNotFoundError, ImportError, mistral.Refused) as error:
        print(f'The reference run failed: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('The reference run failed: unreadable model or Owner corpus.', file=sys.stderr)
        return 1
    if hosted:
        print(hosted.usage.line())
    return status


def _report(name, summary):
    print(f'The reference run with {name}: {summary.transcribed} transcribed, {summary.done} already done, '
          f'{len(summary.skipped)} skipped, {len(summary.failed)} failed.')
    if summary.skipped:
        print(f'Skipped, no Take record with language {" or ".join(LANGUAGES)}: {", ".join(summary.skipped)}')
    return batch.report_failures(summary.failed)


if __name__ == '__main__':
    raise SystemExit(main())
