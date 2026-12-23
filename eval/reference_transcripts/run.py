import argparse
import sys
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import normalization, score
from owner_corpus import store

LANGUAGES = ('de', 'en')
MODELS = Path(__file__).resolve().parents[2] / 'models'
DESCRIPTION = ('Reference run. Cuts every Collected take of corpus/owner/ once into speech segments and transcribes '
               'them with the first Reference model, in the language of its Take record. Takes already done are '
               'skipped. Needs sherpa-onnx: run it with the Python of models/venv.')
EXIT_STATUS = ('Exit status: 0 no take failed, skipped takes included; 1 a take failed, or the model or the '
               'Owner corpus could not be read; 2 wrong usage.')


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    pcm: bytes


@dataclass(frozen=True)
class Word:
    text: str
    start: float | None
    end: float | None


@dataclass(frozen=True)
class Summary:
    transcribed: int
    done: int
    skipped: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]


def run_batch(corpus, segmenter, model):
    transcribed, done, skipped, failed = 0, 0, [], []
    for take in corpus.takes():
        if model.name in take.state.model_outputs:
            done += 1
        elif (language := _language(take.state.take_record)) is None:
            skipped.append(take.id)
        else:
            try:
                _run_take(corpus, take, segmenter, model, language)
            except Exception as error:
                failed.append((take.id, type(error).__name__))
            else:
                transcribed += 1
    return Summary(transcribed, done, tuple(skipped), tuple(failed))


def _language(record):
    language = (record or {}).get('language')
    return language if language in LANGUAGES else None


def _run_take(corpus, take, segmenter, model, language):
    with wave.open(str(take.audio)) as audio:
        pcm = audio.readframes(audio.getnframes())
    spans = take.state.segments
    if spans is None:
        spans = [{'start': start / store.RATE, 'end': end / store.RATE} for start, end in segmenter(pcm)]
        corpus.save_segments(take.id, spans)
    segments = [Segment(span['start'], span['end'], pcm[_byte(span['start']):_byte(span['end'])]) for span in spans]
    raw, normalised = [], []
    for number, words in enumerate(model.transcribe(segments, language)):
        raw += [{**asdict(word), 'segment': number} for word in words]
        normalised += [{**asdict(word), 'segment': number} for word in _normalised(words, language)]
    corpus.save_model_output(take.id, model.name, {'language': language, 'raw': raw, 'normalised': normalised})


def _byte(seconds):
    return round(seconds * store.RATE) * 2


def _scored_words(words, language):
    text = ' '.join(word.text for word in words)
    return normalization.without_fillers(score.normalise(text, language), language)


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


def main(argv=None, corpus=store.CORPUS, load=_load):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    parser.add_argument('--models', type=Path, default=MODELS,
                        help='folder with silero_vad.onnx and the model folder (default: models/ of this checkout)')
    args = parser.parse_args(argv)
    try:
        segmenter, model = load(args.models)
        summary = run_batch(store.OwnerCorpus(corpus), segmenter, model)
    except (FileNotFoundError, ImportError) as error:
        print(f'Reference run failed: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('Reference run failed: unreadable model or Owner corpus.', file=sys.stderr)
        return 1
    print(f'Reference run with {model.name}: {summary.transcribed} transcribed, {summary.done} already done, '
          f'{len(summary.skipped)} skipped, {len(summary.failed)} failed.')
    if summary.skipped:
        print(f'Skipped, no Take record with language {" or ".join(LANGUAGES)}: {", ".join(summary.skipped)}')
    if summary.failed:
        print('Failed, rerun to retry: ' + ', '.join(f'{name} ({kind})' for name, kind in summary.failed))
    return 1 if summary.failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
