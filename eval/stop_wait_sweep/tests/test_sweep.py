import contextlib
import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stop_wait_sweep import sweep, variant
from stop_wait_sweep.tests.fixtures import TAKES, Fixture


def repository_files(root):
    return subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'],
                                   cwd=root, text=True).split('\0')[:-1]


class SweepTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.fixture = Fixture(Path(directory.name))

    def run_sweep(self, *arguments, **fake):
        return self.fixture.run(sweep, *arguments, **fake)

    def test_each_configuration_gets_a_guard_verdict_per_language_against_candidate_a(self):
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'parakeet-v3-matmul8')
        rows = {row['name']: row for row in results['configurations']}
        same = rows['parakeet-v3-fp32-beam8-dict-chunk20-t4']
        worse = rows['parakeet-v3-matmul8-beam8-dict-chunk20-t4']
        self.assertEqual({'de': 'yes', 'en': 'yes'}, {g['language']: g['admissible'] for g in same['guard']})
        self.assertEqual({'de': 'yes', 'en': 'no'}, {g['language']: g['admissible'] for g in worse['guard']})
        self.assertTrue(same['admissible'])
        self.assertFalse(worse['admissible'])

    def new_fixture(self, **options):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return Fixture(Path(directory.name), **options)

    def row(self, results, name):
        return next(row for row in results['configurations'] if row['name'] == name)

    def stop_wait(self, results, name, stops='phrase'):
        wait = self.row(results, name)['stop_wait']
        found = wait[stops]
        return (found['stops'], found['median_s'] and round(found['median_s'], 6),
                found['p95_s'] and round(found['p95_s'], 6), wait['basis'])

    def test_stop_wait_is_overhead_plus_cost_of_the_audio_not_decoded_at_stop(self):
        results = self.run_sweep('--min-chunk', '8', '20')
        self.assertEqual((5, 5.3, 12.8, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4'))
        self.assertEqual((2, 10.1, 12.6, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4', 'whole'))
        self.assertEqual((5, 3.7, 12.8, 'extrapolated'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk8-t4'))
        self.assertEqual((2, 8.0, 12.6, 'extrapolated'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk8-t4', 'whole'))

    def test_a_take_longer_than_the_limit_is_stopped_only_within_it(self):
        results = self.run_sweep('--max-take-seconds', '11')
        name = 'parakeet-v3-fp32-beam8-dict-chunk20-t4'
        self.assertEqual((3, 3.3, 5.3, 'phone-measured'), self.stop_wait(results, name))
        self.assertEqual((0, None, None, 'phone-measured'), self.stop_wait(results, name, 'whole'))

    def test_short_chunks_carry_their_per_chunk_overhead_into_the_cost(self):
        results = self.run_sweep('--min-chunk', '8', '20', per_chunk=1.0)
        cost = self.row(results, 'parakeet-v3-fp32-beam8-dict-chunk8-t4')['stop_wait']['cost']
        self.assertAlmostEqual(0.5 * 9.3 / 8.3, cost)

    def test_a_model_without_a_phone_measurement_is_scaled_by_its_laptop_ratio(self):
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'parakeet-v3-matmul8')
        row = self.row(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4')
        self.assertEqual('extrapolated', row['stop_wait']['basis'])
        self.assertAlmostEqual(0.25, row['stop_wait']['cost'])

    def basis(self, results, name):
        return self.row(results, name)['stop_wait']['basis']

    def test_a_phone_result_that_differs_in_anything_is_not_a_measurement_of_the_configuration(self):
        near = {
            'another dictionary': dict(verified={'issue11-dictionary.txt': 'sha-other'}),
            'another boost': dict(hotwords={'file': 'issue11-dictionary.txt', 'score': 9.0}),
            'another beam': dict(decoding={'method': 'modified_beam_search', 'max_active_paths': 4}),
            'other threads': dict(threads=2),
            'another cutting': dict(cutting={'min_chunk_s': 12.0}),
            'silent chunks decoded': dict(post={'skip_silent_chunks': False}),
            'another decoder': dict(verified={'model/decoder.onnx': 'sha-other'}),
            'another vocabulary': dict(verified={'model/bpe.vocab': 'sha-other'}),
            'a second model beside it': dict(verified={'other/encoder.onnx': 'sha-other'}),
        }
        for label, changes in near.items():
            self.fixture.phone(rates={'parakeet-v3-matmul8': 0.25}, name='near', **changes)
            with self.subTest(label):
                self.fixture.out = self.fixture.corpus / label.replace(' ', '-')
                results = self.run_sweep('--models', 'parakeet-v3-matmul8')
                self.assertEqual('extrapolated', self.basis(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'))

    def test_the_same_configuration_measured_on_the_phone_counts(self):
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.25})
        results = self.run_sweep('--models', 'parakeet-v3-matmul8')
        self.assertEqual('phone-measured', self.basis(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'))
        self.assertEqual('extrapolated', self.basis(results, 'parakeet-v3-matmul8-beam8-nodict-chunk20-t4'))

    def test_extrapolation_starts_from_a_measurement_of_the_same_model_where_there_is_one(self):
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.9}, hotwords=variant.DEFAULT['hotwords'])
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'parakeet-v3-matmul8')
        row = self.row(results, 'parakeet-v3-fp32-beam8-nodict-chunk20-t4')
        self.assertAlmostEqual(0.5, row['stop_wait']['cost'])

    def test_model_files_are_told_apart_by_content_however_they_are_named(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.5}, name='control',
                           verified={'model/acoustic.onnx': 'sha-encoder-parakeet-v3-fp32'})
        pinned = json.loads(self.fixture.manifest.read_text())
        pinned['artifacts'] = {name.replace('encoder.onnx', 'acoustic.onnx'): digest
                               for name, digest in pinned['artifacts'].items()}
        self.fixture.manifest.write_text(json.dumps(pinned))
        (self.fixture.corpus / 'lab/phone-results/parakeet-v3-fp32.json').unlink()
        results = self.run_sweep('--models', 'parakeet-v3-matmul8', encoder='acoustic.onnx')
        self.assertEqual('extrapolated', self.basis(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'))

    def test_a_language_without_data_gets_no_verdict_and_admits_nothing(self):
        self.fixture = self.new_fixture(languages=('de',))
        results = self.run_sweep('--median-target', '100', '--p95-target', '100')
        row = self.row(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4')
        self.assertEqual({'de': 'yes', 'en': 'no verdict'},
                         {g['language']: g['admissible'] for g in row['guard']})
        self.assertEqual(([], []), (results['named'], results['ranking']))

    def test_a_control_that_is_not_candidate_a_by_content_is_refused_before_any_decode(self):
        for label, fake in (('dictionary', dict(dictionary='sha-other')), ('model', dict(encoder='other.onnx'))):
            with self.subTest(label), self.assertRaises(SystemExit) as stopped:
                self.run_sweep(**fake)
            self.assertIn('Candidate A', str(stopped.exception))
            self.assertEqual([], self.fixture.engine.decoded)

    def test_a_configuration_meets_the_target_only_on_both_sets_of_stops(self):
        results = self.run_sweep('--median-target', '8', '--p95-target', '13')
        self.assertEqual([], results['named'])
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('whole takes (2): median 10.10 s, p95 12.60 s, fails', comment)
        self.assertIn('phrase-end Stops (5): median 5.30 s, p95 12.80 s, meets', comment)
        self.assertIn('Below 20 Stops the p95 is the maximum', comment)
        self.assertIn('not independent', comment)
        with open(self.fixture.out / 'ranking.csv', newline='') as source:
            first = next(csv.DictReader(source))
        self.assertEqual(('5', '2'), (first['phrase_stops'], first['whole_takes']))

    def test_the_dictionary_effect_compares_the_same_configuration_with_and_without_it(self):
        results = self.run_sweep()
        row = next(row for row in results['configurations']
                   if row['name'] == 'parakeet-v3-fp32-beam8-dict-chunk20-t4')
        self.assertEqual('parakeet-v3-fp32-beam8-nodict-chunk20-t4', row['dictionary_effect']['without'])
        english = next(g for g in row['dictionary_effect']['languages'] if g['language'] == 'en')
        self.assertEqual((0, 6), (english['with']['errors'], english['without']['errors']))
        self.assertEqual((0, 3), (english['with']['meaning_changing_errors'],
                                  english['without']['meaning_changing_errors']))

    def test_the_verdict_names_the_two_fastest_admissible_configurations_that_meet_the_target(self):
        results = self.run_sweep('--min-chunk', '8', '20', '--median-target', '11', '--p95-target', '13')
        self.assertEqual(['parakeet-v3-fp32-beam8-dict-chunk8-t4', 'parakeet-v3-fp32-beam8-dict-chunk20-t4'],
                         results['named'])
        comment = (self.fixture.out / 'comment.md').read_text()
        for name in results['named']:
            self.assertIn(name, comment)
        self.assertIn('phone-measured', comment)
        for words in ('the train leaves', 'Saxby', 'Fenster', 'open the door'):
            self.assertNotIn(words, comment)

    def test_the_verdict_says_none_meets_the_target(self):
        results = self.run_sweep('--median-target', '1', '--p95-target', '2')
        self.assertEqual([], results['named'])
        self.assertIn('No configuration meets the target', (self.fixture.out / 'comment.md').read_text())

    def test_greedy_is_a_reference_and_is_never_named(self):
        results = self.run_sweep('--median-target', '100', '--p95-target', '100')
        greedy = next(row for row in results['configurations'] if 'greedy' in row['name'])
        self.assertTrue(greedy['reference_only'])
        self.assertNotIn(greedy['name'], results['ranking'])

    def test_an_admissible_configuration_says_which_model_files_the_release_app_does_not_hold(self):
        results = self.run_sweep('--models', 'var-A-enc8', '--median-target', '100', '--p95-target', '100')
        self.assertIn('var-A-enc8-beam8-dict-chunk20-t4', results['named'])
        self.assertIn('- needs model files the release app does not hold: var-A-enc8/encoder.onnx',
                      (self.fixture.out / 'comment.md').read_text())

    def test_the_dictionary_twin_is_found_by_its_settings_not_its_name(self):
        results = self.run_sweep('--models', 'old-dict-fp32')
        row = self.row(results, 'old-dict-fp32-beam8-dict-chunk20-t4')
        self.assertEqual('old-dict-fp32-beam8-nodict-chunk20-t4', row['dictionary_effect']['without'])

    def test_a_missing_model_file_is_reported_by_name_and_the_grid_is_incomplete(self):
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'var-A-enc8', absent=['var-A-enc8/bpe.vocab'])
        rows = {row['name']: row for row in results['configurations']}
        self.assertEqual('not run: file missing: var-A-enc8/bpe.vocab',
                         rows['var-A-enc8-beam8-dict-chunk20-t4']['status'])
        self.assertEqual('ran', rows['var-A-enc8-beam8-nodict-chunk20-t4']['status'])
        self.assertTrue(results['incomplete'])
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('incomplete', comment)
        self.assertIn('var-A-enc8/bpe.vocab', comment)

    def test_a_rerun_gives_identical_texts_and_scores(self):
        def texts_and_scores():
            shutil.rmtree(self.fixture.out, ignore_errors=True)
            results = self.run_sweep('--min-chunk', '8', '20', jitter=True)
            reports = {path.name: path.read_text() for path in sorted((self.fixture.out / 'runs').iterdir())}
            return reports, [(row['name'], row['guard']) for row in results['configurations']]

        first = texts_and_scores()
        self.assertEqual(first, texts_and_scores())
        self.assertGreater(len(first[0]), 1)

    def refused(self, *arguments, **fake):
        with self.assertRaises(SystemExit) as stopped:
            self.run_sweep(*arguments, **fake)
        self.assertEqual([], self.fixture.engine.decoded if self.fixture.engine else [])
        message = str(stopped.exception)
        for private in (str(self.fixture.corpus), str(self.fixture.guard), 'one.wav', 'two.wav', 'issue11-dictionary'):
            self.assertNotIn(private, message)
        return message

    def test_a_run_without_a_phone_measured_decode_cost_stops_before_any_decode(self):
        (self.fixture.corpus / 'lab/phone-results/parakeet-v3-fp32.json').unlink()
        self.assertIn('phone-measured', self.refused('--overhead-seconds', '0.1'))

    def test_a_run_without_a_stop_within_the_limit_stops_before_any_decode(self):
        self.assertIn('within the take limit', self.refused('--max-take-seconds', '1'))

    def test_a_missing_or_unreadable_take_stops_before_any_decode_without_naming_it(self):
        take = self.fixture.corpus / 'files/benchmark/one.wav'
        take.write_text('not audio')
        self.assertIn('JSONDecodeError', self.refused())
        take.unlink()
        self.assertIn('FileNotFoundError', self.refused())

    def test_a_reference_the_scorer_cannot_read_stops_before_any_decode(self):
        references = self.fixture.corpus / 'references/baseline-v1.json'
        data = json.loads(references.read_text())
        data['references']['de-two'][0] = 'xx'
        references.write_text(json.dumps(data))
        self.refused()

    def test_an_unreadable_argument_file_is_not_named(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as printed:
            self.fixture.main(sweep, ['@' + str(self.fixture.corpus / 'no-such-targets')])
        self.assertNotIn('no-such-targets', printed.getvalue())

    def test_results_stay_in_the_ignored_corpus_of_this_repository(self):
        root = self.fixture.root
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        elsewhere = Path(other.name)
        sweep.git(elsewhere, 'init', '--quiet')
        (elsewhere / '.gitignore').write_text('corpus/\n')
        (self.fixture.corpus / 'way-out').symlink_to(root / 'open', target_is_directory=True)
        outside = [root / 'sweep', root / 'other/corpus/sweep', elsewhere / 'corpus/sweep',
                   self.fixture.corpus / 'way-out']
        for out in outside:
            with self.subTest(str(out.relative_to(out.parents[1]))):
                self.assertIn('ignored corpus', self.refused('--out', str(out)))
                self.assertFalse((out / 'results.json').exists())
        shutil.copytree(self.fixture.corpus, elsewhere / 'corpus', ignore=shutil.ignore_patterns('way-out'))
        self.assertIn('ignored corpus', self.refused('--corpus', str(elsewhere / 'corpus'),
                                                     '--out', str(elsewhere / 'corpus/sweep')))
        self.assertIn('ignored corpus', self.refused('--corpus', str(root)))
        (root / '.gitignore').write_text('')
        self.assertIn('ignored corpus', self.refused())
        self.assertFalse(self.fixture.out.exists())

    def test_an_interrupted_run_resumes_from_the_decodes_it_finished(self):
        with contextlib.redirect_stderr(io.StringIO()) as printed, self.assertRaises(KeyboardInterrupt):
            self.run_sweep(fail_after=3)
        total = int(re.search(r'(\d+) decodes to do, 0 reused', printed.getvalue())[1])
        with contextlib.redirect_stderr(io.StringIO()) as printed:
            self.run_sweep(jitter=True)
        self.assertIn(f'{total - 3} decodes to do, 3 reused', printed.getvalue())
        self.assertEqual(total - 3, len(self.fixture.engine.decoded))
        first = (self.fixture.out / 'ranking.csv').read_text(), (self.fixture.out / 'results.json').read_text()
        with contextlib.redirect_stderr(io.StringIO()) as printed:
            self.run_sweep(jitter=True)
        self.assertIn(f'0 decodes to do, {total} reused', printed.getvalue())
        self.assertEqual(0, self.fixture.engine.loaded)
        self.assertEqual(first, ((self.fixture.out / 'ranking.csv').read_text(),
                                 (self.fixture.out / 'results.json').read_text()))

    def test_a_cut_off_line_of_an_interrupted_write_is_decoded_again(self):
        self.run_sweep()
        stored = sorted((self.fixture.out / 'cache').iterdir())[0]
        stored.write_text(stored.read_text()[:-20])
        self.run_sweep()
        self.assertEqual(1, len(self.fixture.engine.decoded))
        self.run_sweep()
        self.assertEqual(0, len(self.fixture.engine.decoded))

    def test_decodes_of_another_runtime_version_or_dictionary_are_not_reused(self):
        self.run_sweep()
        first = len(self.fixture.engine.decoded)
        self.run_sweep(version='fake 2')
        self.assertEqual(first, len(self.fixture.engine.decoded))

    def test_a_margin_the_guard_refuses_stops_before_any_decode(self):
        self.refused('--max-word-rise', '-1')

    def test_a_stored_text_with_a_line_separator_is_reused(self):
        phrases = [['we\N{LINE SEPARATOR}go', 4.0], *TAKES['one.wav'][1][1:]]
        with mock.patch.dict(TAKES, {'one.wav': ('en', phrases)}):
            self.fixture = self.new_fixture()
            self.run_sweep()
            self.run_sweep()
        self.assertEqual(0, len(self.fixture.engine.decoded))

    def test_a_git_environment_of_the_caller_changes_nothing(self):
        decoy = self.fixture.root / 'decoy'
        with mock.patch.dict(os.environ, {'GIT_DIR': str(decoy), 'GIT_WORK_TREE': str(decoy)}):
            self.fixture = self.new_fixture()
            self.run_sweep()
        self.assertFalse(decoy.exists())

    def test_greedy_runs_at_one_thread_count(self):
        results = self.run_sweep('--threads', '2', '4', '6')
        greedy = [row['settings']['threads'] for row in results['configurations'] if row['reference_only']]
        self.assertEqual([4], greedy)

    def test_the_target_and_the_margin_have_no_default(self):
        arguments = self.fixture.arguments()
        for option in ('--median-target', '--p95-target', '--max-take-seconds', '--max-word-rise'):
            at = arguments.index(option)
            with self.subTest(option), self.assertRaises(SystemExit):
                sweep.main(arguments[:at] + arguments[at + 2:], backend=None)

    def test_the_target_and_the_margin_can_come_from_a_file(self):
        arguments = self.fixture.arguments()
        at = arguments.index('--median-target')
        targets = self.fixture.corpus / 'targets'
        targets.write_text('\n'.join(arguments[at:]))
        self.assertEqual(0, self.fixture.main(sweep, arguments[:at] + ['@' + str(targets)]))

    def test_no_tracked_file_holds_the_target_or_the_margin(self):
        written = re.compile(r'(--(median-target|p95-target|max-take-seconds|max-word-rise)[ =\'",]+[0-9])'
                             r'|((median_target|p95_target|max_take_seconds|max_word_rise)[\'"]?\s*[:=]\s*[0-9])')
        root = Path(__file__).resolve().parents[3]
        found = [name for name in repository_files(root)
                 if not Path(name).name.startswith(('test_', 'fixtures'))
                 and (root / name).is_file() and written.search((root / name).read_text(errors='ignore'))]
        self.assertEqual([], found)

    def test_phone_results_of_endpoint_runs_count_as_measurements_too(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 1.0}, rows='endpoints')
        results = self.run_sweep()
        self.assertEqual((5, 10.5, 25.5, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4'))
