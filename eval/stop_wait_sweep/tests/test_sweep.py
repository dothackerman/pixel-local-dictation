import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from stop_wait_sweep import sweep
from stop_wait_sweep.tests.fixtures import Fake, Fixture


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

    def stop_wait(self, results, name):
        row = next(row for row in results['configurations'] if row['name'] == name)
        wait = row['stop_wait']
        return round(wait['median_s'], 6), round(wait['p95_s'], 6), wait['basis']

    def test_stop_wait_is_overhead_plus_phone_cost_of_the_audio_not_decoded_at_stop(self):
        results = self.run_sweep('--min-chunk', '8', '20')
        self.assertEqual((7.3, 12.8, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4'))
        self.assertEqual((3.7, 12.8, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk8-t4'))

    def test_a_take_longer_than_the_limit_is_stopped_only_within_it(self):
        results = self.run_sweep('--max-take-seconds', '11')
        self.assertEqual((3.3, 5.3, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4'))

    def test_a_model_without_a_phone_measurement_is_scaled_by_its_laptop_ratio(self):
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'parakeet-v3-matmul8')
        self.assertEqual((3.7, 6.45, 'extrapolated'),
                         self.stop_wait(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'))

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
        results = self.run_sweep('--min-chunk', '8', '20', '--median-target', '8', '--p95-target', '13')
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

    def test_a_named_configuration_says_which_model_files_the_release_app_does_not_hold(self):
        results = self.run_sweep('--models', 'parakeet-v3-matmul8', '--median-target', '100',
                                 '--p95-target', '100', '--max-word-rise', '500', held=['sha-decoder'])
        rows = {row['name']: row for row in results['configurations']}
        row = rows['parakeet-v3-matmul8-beam8-dict-chunk20-t4']
        self.assertEqual(['parakeet-v3-matmul8/encoder.onnx'], row['release_lacks'])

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
            results = self.run_sweep('--min-chunk', '8', '20', jitter=True)
            reports = {path.name: path.read_text() for path in sorted((self.fixture.out / 'runs').iterdir())}
            return reports, [(row['name'], row['guard']) for row in results['configurations']]

        first = texts_and_scores()
        self.assertEqual(first, texts_and_scores())
        self.assertGreater(len(first[0]), 1)

    def test_results_are_refused_outside_a_corpus_folder(self):
        with self.assertRaises(SystemExit):
            self.run_sweep('--out', str(self.fixture.root / 'elsewhere'))
        self.assertFalse((self.fixture.root / 'elsewhere').exists())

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
        self.assertEqual(0, sweep.main(arguments[:at] + ['@' + str(targets)], backend=lambda _: Fake()))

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
        self.assertEqual((14.5, 25.5, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4'))

    def test_a_phone_measurement_counts_only_for_the_model_file_it_was_made_with(self):
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.25})
        results = self.run_sweep('--models', 'parakeet-v3-matmul8')
        self.assertEqual('phone-measured',
                         self.stop_wait(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4')[2])
        self.assertEqual('extrapolated',
                         self.stop_wait(results, 'parakeet-v3-matmul8-beam8-nodict-chunk20-t4')[2])
