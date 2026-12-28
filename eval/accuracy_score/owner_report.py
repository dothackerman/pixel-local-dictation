import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from accuracy_score.normalization import without_fillers
from owner_corpus import store

APP_REPORT = 'accuracy.json'
GUARD_VERDICT = 'accuracy_guard.json'
DESCRIPTION = ('Accuracy on the Owner corpus of this checkout, per language. Fillers count on neither side. A take '
               'without a settled Reference transcript, or whose Take record names no language, is left out and '
               'counted. The terminal gets counts, never transcript text.')
REPORT_HELP = (f'Word errors and Meaning-changing errors of the app transcripts, written to '
               f'corpus/owner/reports/{APP_REPORT}. A take without an app transcript is left out and counted.')
VERDICT_HELP = (f'Accuracy guard: a replay report against its control, written to corpus/owner/reports/{GUARD_VERDICT}. '
                'Both are laptop pipeline reports whose take files are named TAKE-ID.wav, the names the takes had in '
                'their Batch folder, and each covers every take with a Reference transcript at every Feed size.')
EXIT_STATUS = 'Exit status: 0 written; 1 refused or unreadable input, nothing written; 2 wrong usage.'
LEFT_OUT = ('without_reference_transcript', 'without_app_transcript')


class Refused(ValueError):
    pass


def app_report(corpus, dictionary=()):
    rows = {language: dict(language=language, reference_transcripts=0, **dict.fromkeys((*LEFT_OUT, *score.COUNTS), 0))
            for language in store.LANGUAGES}
    without_language = 0
    for take in corpus.takes():
        if take.language is None:
            without_language += 1
            continue
        row = rows[take.language]
        if not take.settled:
            row['without_reference_transcript'] += 1
        elif take.app_transcript is None:
            row['without_app_transcript'] += 1
        else:
            row['reference_transcripts'] += 1
            score.add_counts(row, score.score_text(*(without_fillers(text, take.language) for text in (
                take.state.reference_transcript, take.app_transcript)), take.language, dictionary))
    return dict(languages=list(rows.values()), without_language=without_language)


def replay_verdict(corpus, run, control, dictionary=(), *, max_word_rise):
    references, unscored = {}, set()
    rows = {language: dict(language=language, admissible=None, reason='no Reference transcript',
                           reference_transcripts=0, without_reference_transcript=0) for language in store.LANGUAGES}
    without_language = 0
    for take in corpus.takes():
        name = take.id + '.wav'
        if take.language is None:
            without_language += 1
            unscored.add(name)
        elif not take.settled:
            rows[take.language]['without_reference_transcript'] += 1
            unscored.add(name)
        else:
            rows[take.language]['reference_transcripts'] += 1
            references[name] = take.language, without_fillers(take.state.reference_transcript, take.language)
    if not references:
        raise Refused('no Collected take has a Reference transcript and a language')
    reports = [_replay(report, references, unscored) for report in (run, control)]
    try:
        verdicts = score.accuracy_guard_verdict(*reports, references, dictionary, max_word_rise=max_word_rise)
    except ValueError:
        raise Refused('the run and the control must each cover every Collected take that has a Reference transcript '
                      'at every Feed size, name no take outside the Owner corpus and hold no public clips') from None
    for verdict in verdicts:
        rows[verdict['language']].update(verdict)
    return dict(languages=list(rows.values()), without_language=without_language)


def _replay(report, references, unscored):
    takes = []
    for take in report['takes']:
        name = take['file']
        if name in references:
            language = references[name][0]
            take = dict(take, text=without_fillers(take['text'], language),
                        jitter=[dict(run, text=without_fillers(run['text'], language))
                                for run in take.get('jitter', [])])
        if name not in unscored:
            takes.append(take)
    return dict(report, takes=takes)


def _counted(number, noun):
    return f'{number} {noun}' if number == 1 else f'{number} {noun}s'


def _verdict_lines(result):
    for row in result['languages']:
        verdict = f"admissible {row['admissible']}" if row['admissible'] else 'no verdict'
        yield (f"{row['language']}: {verdict}, {_counted(row['reference_transcripts'], 'Reference transcript')} used, "
               f"{_counted(row['without_reference_transcript'], 'take')} left out without one. {row['reason']}")
    yield f"Left out, their Take record names no language: {result['without_language']}."


def _lines(report):
    for row in report['languages']:
        yield (f"{row['language']}: {_counted(row['reference_transcripts'], 'Reference transcript')} used, "
               f"{_counted(row['without_reference_transcript'], 'take')} left out without one, "
               f"{row['without_app_transcript']} without an app transcript. "
               f"{_counted(row['errors'], 'word error')} in {_counted(row['words'], 'word')}, "
               f"{_counted(row['meaning_changing_errors'], 'meaning-changing error')}.")
    yield f"Left out, their Take record names no language: {report['without_language']}."


def main(argv=None, corpus=store.CORPUS):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    commands = parser.add_subparsers(dest='command', required=True)
    report = commands.add_parser('report', help=REPORT_HELP, description=REPORT_HELP, epilog=EXIT_STATUS)
    verdict = commands.add_parser('verdict', help=VERDICT_HELP, description=VERDICT_HELP, epilog=EXIT_STATUS)
    verdict.add_argument('run', type=Path, help='replay report of the run')
    verdict.add_argument('control', type=Path, help='replay report of the control, on the same audio')
    verdict.add_argument('--max-word-rise', type=score.margin, required=True,
                         help='allowed relative rise in word errors, percent, zero or more')
    for command in (report, verdict):
        told = command.add_mutually_exclusive_group(required=True)
        told.add_argument('--dictionary', type=Path, metavar='FILE',
                          help='the Dictionary, one entry per line; a wrong Listed term is a Meaning-changing error')
        told.add_argument('--no-dictionary', action='store_true', help='there is no Dictionary')
    args = parser.parse_args(argv)
    try:
        dictionary = args.dictionary.read_text(encoding='utf-8').splitlines() if args.dictionary else ()
        owner = store.OwnerCorpus(corpus)
        if args.command == 'report':
            result = app_report(owner, dictionary)
            name, lines = APP_REPORT, _lines(result)
        else:
            run, control = (json.loads(path.read_text(encoding='utf-8')) for path in (args.run, args.control))
            result = replay_verdict(owner, run, control, dictionary, max_word_rise=args.max_word_rise)
            name, lines = GUARD_VERDICT, _verdict_lines(result)
        path = owner.save_report(name, result)
    except Refused as error:
        print(f'No {args.command}: {error}.', file=sys.stderr)
        return 1
    except Exception as error:
        print(f'No {args.command}: invalid or inaccessible input ({type(error).__name__}).', file=sys.stderr)
        return 1
    print(*lines, f'Written to {path}', sep='\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
