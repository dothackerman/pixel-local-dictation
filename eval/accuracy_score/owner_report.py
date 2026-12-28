import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from accuracy_score import score
from owner_corpus import store

APP_REPORT = 'accuracy.json'
GUARD_VERDICT = 'accuracy_guard-RUN-VERDICT.json'
IDENTITY = ('revision', 'max_word_rise', 'run_sha256', 'control_sha256', 'references_sha256', 'dictionary_sha256')
DESCRIPTION = ('Accuracy on the Owner corpus of this checkout, per language. Fillers count on neither side. A take '
               'without a settled Reference transcript, or with no language (none named by its Take record and '
               'none found by the reference run), is left out and counted. The terminal gets counts, never '
               'transcript text.')
REPORT_HELP = (f'Word errors and Meaning-changing errors of the app transcripts, written to '
               f'corpus/owner/reports/{APP_REPORT}. A take without an app transcript is left out and counted.')
VERDICT_HELP = (f'Accuracy guard: a replay report against its control, written to corpus/owner/reports/{GUARD_VERDICT}. '
                'Both are reports of eval/stop_wait_sweep/pipeline.py --owner-corpus, and each covers every take with '
                'a Reference transcript at every Feed size, decoded from the audio the Owner corpus holds. RUN and '
                'VERDICT are digests, of the run report and of all the verdict depends on: only the same verdict is '
                'written over.')
EXIT_STATUS = 'Exit status: 0 written; 1 refused or unreadable input, nothing written; 2 wrong usage.'
LEFT_OUT = ('without_reference_transcript', 'without_app_transcript')


class Refused(ValueError):
    pass


def _sorted_takes(corpus):
    settled, unsettled, without_language = [], [], []
    for take in corpus.takes():
        language = take.language
        if language is None:
            without_language.append(take)
        else:
            (settled if take.settled else unsettled).append((language, take))
    return settled, unsettled, without_language


def app_report(corpus, dictionary=()):
    rows = {language: dict(language=language, reference_transcripts=0, **dict.fromkeys((*LEFT_OUT, *score.COUNTS), 0))
            for language in store.LANGUAGES}
    settled, unsettled, without_language = _sorted_takes(corpus)
    for language, _ in unsettled:
        rows[language]['without_reference_transcript'] += 1
    for language, take in settled:
        row = rows[language]
        if take.app_transcript is None:
            row['without_app_transcript'] += 1
        else:
            row['reference_transcripts'] += 1
            score.add_counts(row, score.score_text(take.state.reference_transcript, take.app_transcript, language,
                                                   dictionary, drop_fillers=True))
    return dict(languages=list(rows.values()), without_language=len(without_language))


def replay_verdict(corpus, run, control, dictionary=(), *, max_word_rise):
    dictionary = tuple(dictionary)
    settled, unsettled, without_language = _sorted_takes(corpus)
    rows = {language: dict(language=language, admissible=None, reason='no Reference transcript',
                           reference_transcripts=0, without_reference_transcript=0) for language in store.LANGUAGES}
    for language, _ in unsettled:
        rows[language]['without_reference_transcript'] += 1
    unscored = {take.id for take in (*without_language, *(take for _, take in unsettled))}
    references, audio = {}, {}
    for language, take in settled:
        rows[language]['reference_transcripts'] += 1
        references[take.id] = language, take.state.reference_transcript
        audio[take.id] = take.audio_sha256
    if not references:
        raise Refused('no Collected take has a Reference transcript and a language')
    reports = [_only_takes_to_score(report, unscored) for report in (run, control)]
    if any(take['file'] in audio and take.get('audioSha256') != audio[take['file']]
           for report in reports for take in report['takes']):
        raise Refused('a take of the run or the control was not decoded from the audio the Owner corpus holds; '
                      'replay with pipeline.py --owner-corpus')
    try:
        verdicts = score.accuracy_guard_verdict(*reports, references, dictionary, max_word_rise=max_word_rise,
                                                drop_fillers=True)
    except ValueError:
        raise Refused('the run and the control must each cover every Collected take that has a Reference transcript '
                      'at every Feed size, name no take outside the Owner corpus and hold no public clips') from None
    for verdict in verdicts:
        rows[verdict['language']].update(verdict)
    return dict(revision=score.REVISION, max_word_rise=max_word_rise, run_sha256=score.digest(run),
                control_sha256=score.digest(control), references_sha256=score.digest(references),
                dictionary_sha256=score.digest(dictionary), languages=list(rows.values()),
                without_language=len(without_language))


def _guard_verdict_name(result):
    identity = score.digest([result[key] for key in IDENTITY])
    return f"accuracy_guard-{result['run_sha256'][:12]}-{identity[:12]}.json"


def _only_takes_to_score(report, unscored):
    return dict(report, takes=[take for take in report['takes'] if take['file'] not in unscored])


def _counted(number, noun):
    return f'{number} {noun}' if number == 1 else f'{number} {noun}s'


def _verdict_lines(result):
    for row in result['languages']:
        verdict = f"admissible {row['admissible']}" if row['admissible'] else 'no verdict'
        yield (f"{row['language']}: {verdict}, {_counted(row['reference_transcripts'], 'Reference transcript')} used, "
               f"{_counted(row['without_reference_transcript'], 'take')} left out without one. {row['reason']}")
    yield f"Left out, no language: {result['without_language']}."


def _report_lines(report):
    for row in report['languages']:
        yield (f"{row['language']}: {_counted(row['reference_transcripts'], 'Reference transcript')} used, "
               f"{_counted(row['without_reference_transcript'], 'take')} left out without one, "
               f"{row['without_app_transcript']} without an app transcript. "
               f"{_counted(row['errors'], 'word error')} in {_counted(row['words'], 'word')}, "
               f"{_counted(row['meaning_changing_errors'], 'meaning-changing error')}.")
    yield f"Left out, no language: {report['without_language']}."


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
            name, lines = APP_REPORT, _report_lines(result)
        else:
            run, control = (json.loads(path.read_text(encoding='utf-8')) for path in (args.run, args.control))
            result = replay_verdict(owner, run, control, dictionary, max_word_rise=args.max_word_rise)
            name, lines = _guard_verdict_name(result), _verdict_lines(result)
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
