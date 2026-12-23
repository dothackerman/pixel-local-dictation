import argparse
import sys
import time
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from owner_corpus import store
from reference_transcripts import batch, mistral
from reference_transcripts.segment import Segment, Word

LANGUAGES = ('de', 'en')
MODELS = Path(__file__).resolve().parents[2] / 'models'
DESCRIPTION = ('The reference run cuts every Collected take of corpus/owner/ once into speech segments and '
               'transcribes them with the first Reference model, in the language of its Take record. Takes already '
               'done are skipped. Needs sherpa-onnx: run it with the Python of models/venv. With --mistral the '
               'same segments also go to the hosted Reference model.')
EXIT_STATUS = ('Exit status: 0 no take failed, skipped takes included; 1 a take failed, or the model or the '
               'Owner corpus could not be read, or the Mistral gate refused; 2 wrong usage.')


@dataclass(frozen=True)
class Summary:
    transcribed: int
    done: int
    skipped: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]


def run_corpus(corpus, segmenter, model, clock=time.perf_counter):
    def transcribe(take):
        if model.name in take.state.model_outputs:
            return 'done'
        if (language := _language(take.state.take_record)) is None:
            return 'skipped'
        _run_take(corpus, take, segmenter, model, language, clock)
        return 'transcribed'

    outcomes, counts, failed = batch.each_take(corpus, transcribe)
    skipped = tuple(take_id for take_id, outcome in outcomes.items() if outcome == 'skipped')
    return Summary(counts['transcribed'], counts['done'], skipped, failed)


def _language(record):
    language = (record or {}).get('language')
    return language if language in LANGUAGES else None


def _run_take(corpus, take, segmenter, model, language, clock):
    with wave.open(str(take.audio)) as audio:
        pcm = audio.readframes(audio.getnframes())
    if take.state.segments is None:
        segments = segmenter(pcm)
        corpus.save_segments(take.id, [segment.stored() for segment in segments])
    else:
        segments = [Segment.restore(stored) for stored in take.state.segments]
    usage = getattr(model, 'usage', None)
    sent_before = usage.seconds if usage else 0
    raw, normalised, spent, heard = [], [], 0, 0
    try:
        for number, segment in enumerate(segments):
            audio = segment.audio(pcm)
            heard += len(audio) / 2 / store.RATE
            started = 0 if usage else clock()
            answer = model.transcribe(audio, language)
            spent += 0 if usage else clock() - started
            words = [segment.place(word) for word in answer]
            raw += [{**asdict(word), 'segment': number} for word in words]
            normalised += [{**asdict(word), 'segment': number} for word in _normalised(words, language)]
    finally:
        if usage and (sent := usage.seconds - sent_before):
            corpus.add_hosted_take_cost(take.id, {'audio_minutes': sent / 60,
                                                  'cost': sent / 60 * usage.price_per_minute,
                                                  'currency': usage.currency})
    speed = {} if usage else {'run_seconds': spent, 'audio_seconds': heard}
    corpus.save_model_output(take.id, model.name,
                             {'language': language, 'raw': raw, 'normalised': normalised, **speed})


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


def _load(models):
    from reference_transcripts import sherpa
    return sherpa.load(models)


def main(argv=None, corpus=store.CORPUS, load=_load, open_hosted=mistral.open_model):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    parser.add_argument('--models', type=Path, default=MODELS,
                        help='folder with silero_vad.onnx and the model folder (default: models/ of this checkout)')
    parser.add_argument('--mistral', action='store_true', help=mistral.HELP)
    args = parser.parse_args(argv)
    try:
        hosted = open_hosted(corpus) if args.mistral else None
        segmenter, local = load(args.models)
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
