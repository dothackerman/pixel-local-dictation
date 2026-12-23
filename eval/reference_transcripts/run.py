import argparse
import sys
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from owner_corpus import store
from reference_transcripts import mistral
from reference_transcripts.segment import Segment, Word

LANGUAGES = ('de', 'en')
MODELS = Path(__file__).resolve().parents[2] / 'models'
DESCRIPTION = ('The reference run cuts every Collected take of corpus/owner/ once into speech segments and '
               'transcribes them with the first Reference model, in the language of its Take record. Takes already '
               'done are skipped. Needs sherpa-onnx: run it with the Python of models/venv. With --mistral each '
               'take also goes, whole, to the hosted Reference model.')
EXIT_STATUS = ('Exit status: 0 no take failed, skipped takes included; 1 a take failed, or the model or the '
               'Owner corpus could not be read, or the Mistral gate refused; 2 wrong usage.')


@dataclass(frozen=True)
class Summary:
    transcribed: int
    done: int
    skipped: tuple[str, ...]
    failed: tuple[tuple[str, str], ...]


def run_corpus(corpus, segmenter, model):
    transcribed, done, skipped, failed = 0, 0, [], []
    for take_id in corpus.take_ids():
        try:
            take = corpus.take(take_id)
            if model.name in take.state.model_outputs:
                done += 1
            elif (language := _language(take.state.take_record)) is None:
                skipped.append(take_id)
            else:
                _run_take(corpus, take, segmenter, model, language)
                transcribed += 1
        except Exception as error:
            failed.append((take_id, type(error).__name__))
    return Summary(transcribed, done, tuple(skipped), tuple(failed))


def _language(record):
    language = (record or {}).get('language')
    return language if language in LANGUAGES else None


def _run_take(corpus, take, segmenter, model, language):
    with wave.open(str(take.audio)) as audio:
        pcm = audio.readframes(audio.getnframes())
    if take.state.segments is None:
        segments = segmenter(pcm)
        corpus.save_segments(take.id, [segment.stored() for segment in segments])
    else:
        segments = [Segment.restore(stored) for stored in take.state.segments]
    whole = getattr(model, 'whole_take', False)
    heard = [(None, Segment(0, len(pcm) // 2))] if whole else enumerate(segments)
    raw, normalised = [], []
    for number, segment in heard:
        words = [segment.place(word) for word in model.transcribe(segment.audio(pcm), language)]
        raw += [{**asdict(word), 'segment': number} for word in words]
        normalised += [{**asdict(word), 'segment': number} for word in _normalised(words, language)]
    corpus.save_model_output(take.id, model.name, {'language': language, 'raw': raw, 'normalised': normalised})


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


def main(argv=None, corpus=store.CORPUS, load=_load, hosted=mistral.open_model):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    parser.add_argument('--models', type=Path, default=MODELS,
                        help='folder with silero_vad.onnx and the model folder (default: models/ of this checkout)')
    parser.add_argument('--mistral', action='store_true', help=mistral.HELP)
    args = parser.parse_args(argv)
    try:
        remote = [hosted(corpus)] if args.mistral else []
        segmenter, local = load(args.models)
        status = 0
        for model in (local, *remote):
            status |= _report(model.name, run_corpus(store.OwnerCorpus(corpus), segmenter, model))
    except (FileNotFoundError, ImportError, mistral.Refused) as error:
        print(f'The reference run failed: {error}', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError):
        print('The reference run failed: unreadable model or Owner corpus.', file=sys.stderr)
        return 1
    for model in remote:
        print(model.sent())
    return status


def _report(name, summary):
    print(f'The reference run with {name}: {summary.transcribed} transcribed, {summary.done} already done, '
          f'{len(summary.skipped)} skipped, {len(summary.failed)} failed.')
    if summary.skipped:
        print(f'Skipped, no Take record with language {" or ".join(LANGUAGES)}: {", ".join(summary.skipped)}')
    if summary.failed:
        print('Failed, rerun to retry: ' + ', '.join(f'{take} ({kind})' for take, kind in summary.failed))
    return 1 if summary.failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
