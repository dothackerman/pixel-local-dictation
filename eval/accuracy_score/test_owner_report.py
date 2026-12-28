import hashlib
import json
import subprocess
import sys
import unittest

from accuracy_score import owner_report
from owner_corpus.test_store import wav_bytes
from reference_transcripts import run
from reference_transcripts.segment import Segment
from reference_transcripts.test_run import CorpusWorkspace, DetectingModel, captured
from stop_wait_sweep.tests.test_pipeline import ReplayWorkspace
from stop_wait_sweep import variant


def replayed(**texts):
    return {'side': 'laptop', 'guard': [],
            'takes': [{'file': name, 'audioSha256': hashlib.sha256(wav_bytes()).hexdigest(), 'text': text,
                       'jitter': [{'feed': feed, 'text': text} for feed in variant.FEEDS[1:]]}
                      for name, text in texts.items()]}


class OwnerWorkspace(CorpusWorkspace):
    def collect(self, name, app, reference=None, language='en'):
        record = {} if language is None else {'takeRecord': {'language': language}}
        self.take(name, app, **record)
        self.corpus.add_batch(self.batch)
        if reference is not None:
            self.corpus.accept_reference_transcript(name, reference)

    def command(self, *arguments):
        return captured(owner_report.main, list(arguments), corpus=self.folder)

    def written(self, name='accuracy.json'):
        return json.loads((self.folder / 'owner' / 'reports' / name).read_text(encoding='utf-8'))

    def report(self):
        status, output = self.command('report', '--no-dictionary')
        self.assertEqual(status, 0, output)
        return {row['language']: row for row in self.written()['languages']}


class ReportTests(OwnerWorkspace):
    def test_the_terminal_gets_counts_and_no_transcript_text_and_only_the_corpus_is_written(self):
        self.collect('secretname', 'quixotic zebra', 'Quixotic zebras.')
        self.collect('untagged', 'quixotic zebra', language=None)
        self.assert_writes_stay_in_the_corpus(lambda: self.assertEqual(
            self.command('report', '--no-dictionary'),
            (0, 'de: 0 Reference transcripts used, 0 takes left out without one, 0 without an app transcript. '
                '0 word errors in 0 words, 0 meaning-changing errors.\n'
                'en: 1 Reference transcript used, 0 takes left out without one, 0 without an app transcript. '
                '1 word error in 2 words, 0 meaning-changing errors.\n'
                'Left out, no language: 1.\n'
                f'Written to {self.folder / "owner" / "reports" / "accuracy.json"}\n')))

    def test_fillers_count_on_neither_side(self):
        self.collect('one', 'um we met twenty uh five people', 'We met twenty five, hm, people.')
        self.collect('two', 'We are done.', 'Uh, we are done. Erm.')
        self.collect('drei', 'ähm wir sind fertig', 'Wir sind, äh, fertig.', 'de')
        rows = self.report()
        self.assertEqual([(rows[language]['errors'], rows[language]['words'],
                           rows[language]['meaning_changing_errors']) for language in ('de', 'en')],
                         [(0, 3, 0), (0, 7, 0)])

    def test_fillers_joined_by_a_hyphen_go_as_in_the_vote_and_the_review_page(self):
        self.collect('one', 'Huh, done.', 'Uh-huh, done.')
        self.collect('drei', 'Ja, fertig.', 'Ähm-ja, fertig.', 'de')
        rows = self.report()
        self.assertEqual([(rows[language]['errors'], rows[language]['words']) for language in ('de', 'en')],
                         [(0, 2), (0, 2)])

    def test_a_dropped_filler_leaves_the_end_of_its_sentence(self):
        self.collect('one', 'Stop. Than go.', 'Stop um. Then go.')
        self.collect('two', 'Stop. Than go.', 'Stop. Um Then go.')
        row = self.report()['en']
        self.assertEqual((row['errors'], row['meaning_changing_errors']), (2, 0))

    def test_a_listed_term_counts_as_a_name_in_both_languages(self):
        self.collect('drei', 'ruf Matthias an', 'Ruf Mathias an.', 'de')
        dictionary = self.root / 'dictionary.txt'
        dictionary.write_text('Mathias\n', encoding='utf-8')
        status, output = self.command('report', '--dictionary', str(dictionary))
        self.assertEqual(status, 0, output)
        row = self.written()['languages'][0]
        self.assertEqual((row['errors'], row['listed_errors'], row['name_errors']), (1, 1, 1))

    def test_the_dictionary_or_its_absence_has_to_be_stated(self):
        with self.assertRaises(SystemExit) as refused:
            self.command('report')
        self.assertEqual(refused.exception.code, 2)

    def test_word_errors_and_meaning_changes_of_the_app_transcripts_are_counted_per_language(self):
        self.collect('one', 'we did go home', 'We did not go home.')
        self.collect('two', 'see you at the door', 'See you at the gate.')
        self.collect('drei', 'ich habe drei Hunde', 'Ich habe zwei Hunde.', 'de')
        rows = self.report()
        self.assertEqual([(rows[language]['errors'], rows[language]['words'],
                           rows[language]['meaning_changing_errors']) for language in ('de', 'en')],
                         [(1, 4, 1), (2, 10, 1)])

    def test_takes_that_cannot_be_scored_are_left_out_and_counted_by_why(self):
        self.collect('scored', 'all clear', 'All clear.')
        self.collect('unsettled', 'wrong words entirely')
        self.collect('silent', None, 'All clear.')
        self.collect('untagged', 'wrong words', 'All clear.', language=None)
        rows = self.report()
        self.assertEqual([(row['language'], row['reference_transcripts'], row['without_reference_transcript'],
                           row['without_app_transcript'], row['errors']) for row in rows.values()],
                         [('de', 0, 0, 0, 0), ('en', 1, 1, 1, 0)])
        self.assertEqual(self.written()['without_language'], 1)


class FoundLanguageReportTests(OwnerWorkspace):
    def test_a_take_with_a_found_language_counts_under_it_and_one_without_any_language_is_left_out(self):
        self.collect('found', 'ich habe drei Hunde', language=None)
        run.run_corpus(self.corpus, lambda pcm: [Segment(0, 8000)], DetectingModel('de', []))
        self.collect('unheard', 'all clear', language=None)
        self.corpus.accept_reference_transcript('found', 'Ich habe zwei Hunde.')
        status, output = self.command('report', '--no-dictionary')
        self.assertEqual(status, 0, output)
        written = self.written()
        rows = written['languages']
        self.assertEqual([(row['language'], row['reference_transcripts'], row['errors']) for row in rows],
                         [('de', 1, 1), ('en', 0, 0)])
        self.assertIn('Left out, no language: 1.', output)


class EmptyTranscriptTests(OwnerWorkspace):
    def test_an_empty_reference_transcript_is_a_settled_one(self):
        self.collect('one', 'hello', '')
        row = self.report()['en']
        self.assertEqual((row['reference_transcripts'], row['without_reference_transcript'], row['errors']), (1, 0, 1))

    def test_an_empty_app_transcript_is_scored_and_not_missing(self):
        self.collect('one', '', 'All clear.')
        row = self.report()['en']
        self.assertEqual((row['reference_transcripts'], row['without_app_transcript'], row['errors']), (1, 0, 2))


class VerdictTests(OwnerWorkspace):
    def verdict(self, run, control, margin='5'):
        paths = []
        for name, report in (('run', run), ('control', control)):
            paths.append(self.root / (name + '.json'))
            paths[-1].write_text(json.dumps(report), encoding='utf-8')
        return self.command('verdict', *map(str, paths), '--max-word-rise', margin, '--no-dictionary')

    def verdicts(self):
        return [self.written(path.name) for path in (self.folder / 'owner' / 'reports').glob('accuracy_guard*.json')]

    def rows(self):
        [written] = self.verdicts()
        return written['languages']

    def test_a_replay_of_the_owner_corpus_gets_a_verdict_per_language_against_its_control(self):
        self.collect('one', None, 'We did not go home.')
        self.collect('drei', 'x', 'Ähm, ich habe zwei Hunde.', 'de')
        control = replayed(one='we did not go home', drei='ich habe zwei Hunde')
        status, output = self.verdict(replayed(one='we did go home', drei='ich habe äh zwei Hunde'), control)
        self.assertEqual(status, 0, output)
        self.assertEqual([(row['language'], row['admissible'], row['reference_transcripts']) for row in self.rows()],
                         [('de', 'yes', 1), ('en', 'no', 1)])
        self.assertIn('feed 512: meaning-changing errors 1 vs 0 (worse)', self.rows()[1]['reason'])
        self.assertIn('de: admissible yes, 1 Reference transcript used', output)
        self.assertIn('en: admissible no, 1 Reference transcript used', output)

    def test_takes_without_a_reference_transcript_or_language_are_left_out_of_the_replay_and_counted(self):
        self.collect('one', 'x', 'All clear.')
        self.collect('unsettled', 'x')
        self.collect('untagged', 'x', 'All clear.', language=None)
        status, output = self.verdict(replayed(one='all clear', unsettled='not this', untagged='not this'),
                                      replayed(one='all clear', unsettled='nor this', untagged='nor this'))
        self.assertEqual(status, 0, output)
        self.assertEqual([(row['language'], row['admissible'], row['reference_transcripts'],
                           row['without_reference_transcript']) for row in self.rows()],
                         [('de', None, 0, 0), ('en', 'yes', 1, 1)])
        self.assertEqual(self.verdicts()[0]['without_language'], 1)
        self.assertIn('de: no verdict, 0 Reference transcripts used', output)

    def test_a_replay_that_does_not_cover_the_owner_corpus_gets_no_verdict(self):
        self.collect('one', 'x', 'All clear.')
        self.collect('two', 'x', 'Quixotic zebra.')
        whole = replayed(one='all clear', two='quixotic zebra')
        one_feed_short = replayed(one='all clear', two='quixotic zebra')
        for take in one_feed_short['takes']:
            take['jitter'].pop()
        cases = {'a take missing': replayed(one='all clear'),
                 'a take unknown to the corpus': replayed(one='all clear', two='quixotic zebra', three='quixotic'),
                 'a Feed size missing': one_feed_short}
        for label, broken in cases.items():
            for run, control in ((broken, whole), (whole, broken), (broken, broken)):
                with self.subTest(label):
                    status, output = self.verdict(run, control)
                    self.assertEqual(status, 1)
                    self.assertTrue(output.startswith('No verdict: '), output)
                    self.assertNotIn('quixotic', output.lower())
                    self.assertFalse((self.folder / 'owner' / 'reports').exists())

    def test_the_margin_is_required_and_only_the_corpus_is_written(self):
        self.collect('one', 'x', 'All clear.')
        replay = replayed(one='all clear')
        with self.assertRaises(SystemExit) as refused:
            self.command('verdict', 'run', 'control', '--no-dictionary')
        self.assertEqual(refused.exception.code, 2)
        path = self.root / 'replay.json'
        path.write_text(json.dumps(replay), encoding='utf-8')
        self.assert_writes_stay_in_the_corpus(lambda: self.assertEqual(self.command(
            'verdict', str(path), str(path), '--max-word-rise', '5', '--no-dictionary')[0], 0))

    def test_the_stated_margin_decides_how_many_more_word_errors_pass(self):
        self.collect('one', 'x', 'All clear now.')
        control, run = replayed(one='all clear cow'), replayed(one='all deer cow')
        for margin, expected in (('0', 'no'), ('100', 'yes')):
            with self.subTest(margin):
                self.assertEqual(self.verdict(run, control, margin)[0], 0)
                [written] = [report for report in self.verdicts() if report['max_word_rise'] == float(margin)]
                self.assertEqual(written['languages'][1]['admissible'], expected)

    def test_a_verdict_names_its_run_and_control_and_leaves_that_of_another_run_alone(self):
        self.collect('one', 'x', 'All clear.')
        control, run = replayed(one='all clear'), replayed(one='all deer')
        self.assertEqual(self.verdict(control, control)[0], 0)
        [first] = self.verdicts()
        status, output = self.verdict(run, control)
        self.assertEqual(status, 0, output)
        [second] = [report for report in self.verdicts() if report != first]
        self.assertEqual((second['control_sha256'], second['max_word_rise']), (first['control_sha256'], 5.0))
        self.assertEqual(first['run_sha256'], first['control_sha256'])
        self.assertNotEqual(second['run_sha256'], first['run_sha256'])
        self.assertIn(f"accuracy_guard-{second['run_sha256'][:12]}", output)
        self.assertEqual(self.verdict(run, control)[0], 0)
        self.assertEqual(len(self.verdicts()), 2)

    def test_a_replay_with_public_clips_is_refused(self):
        self.collect('one', 'x', 'All clear.')
        clips = dict(replayed(one='all clear'), guard=[{'id': 'c', 'lang': 'en', 'text': 'public words'}])
        for run, control in ((clips, replayed(one='all clear')), (replayed(one='all clear'), clips)):
            status, output = self.verdict(run, control)
            self.assertEqual(status, 1, output)
            self.assertIn('public clips', output)


class OwnerCorpusReplayVerdictTests(OwnerWorkspace, ReplayWorkspace):
    verdict = VerdictTests.verdict
    verdicts = VerdictTests.verdicts
    rows = VerdictTests.rows

    def replay(self, name):
        out = self.folder / name
        status, output = self.decode(out, '--owner-corpus')
        self.assertEqual(status, None, output)
        return json.loads(out.read_text(encoding='utf-8'))

    def test_a_replay_of_the_owner_corpus_gets_its_verdict(self):
        self.collect('one', 'x', 'All clear.')
        status, output = self.verdict(self.replay('run.json'), self.replay('control.json'))
        self.assertEqual(status, 0, output)
        self.assertEqual(self.rows()[1]['admissible'], 'yes')

    def test_a_replay_of_other_audio_under_the_same_name_is_refused(self):
        self.collect('one', 'x', 'All clear.')
        whole = self.replay('control.json')
        other = dict(whole, takes=[dict(whole['takes'][0], audioSha256=hashlib.sha256(wav_bytes(1.0)).hexdigest())])
        unnamed = dict(whole, takes=[{key: value for key, value in whole['takes'][0].items() if key != 'audioSha256'}])
        for run, control in ((other, whole), (whole, other), (unnamed, whole)):
            status, output = self.verdict(run, control)
            self.assertEqual(status, 1, output)
            self.assertIn('audio', output)
            self.assertFalse((self.folder / 'owner' / 'reports').exists())


class HelpTests(unittest.TestCase):
    def test_the_command_says_what_it_does_and_how_it_ends(self):
        for arguments in (['--help'], ['report', '--help'], ['verdict', '--help']):
            with self.subTest(arguments):
                result = subprocess.run([sys.executable, owner_report.__file__, *arguments],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Exit status', result.stdout)
                self.assertIn('corpus/owner/reports/', result.stdout)
