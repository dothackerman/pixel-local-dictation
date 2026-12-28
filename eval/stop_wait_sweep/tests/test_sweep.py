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

    def stop_wait(self, results, name, stops='inside'):
        wait = self.row(results, name)['stop_wait']
        found = wait[stops]
        return (found['stops'], found['median_s'] and round(found['median_s'], 6),
                found['p95_s'] and round(found['p95_s'], 6), wait['basis'])

    def test_stop_wait_is_overhead_plus_cost_of_the_audio_not_decoded_at_stop(self):
        results = self.run_sweep('--min-chunk', '8', '20')
        self.assertEqual((5, 5.3, 12.8, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4'))
        self.assertEqual('phone-measured', self.basis(results, 'parakeet-v3-fp32-beam8-dict-chunk8-t4'))
        self.assertEqual((2, 10.1, 12.6, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4', 'whole'))
        self.assertEqual((5, 3.7, 12.8, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk8-t4'))
        self.assertEqual((2, 8.0, 12.6, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk8-t4', 'whole'))

    def test_a_take_longer_than_the_limit_is_stopped_only_within_it(self):
        results = self.run_sweep('--max-take-seconds', '11')
        name = 'parakeet-v3-fp32-beam8-dict-chunk20-t4'
        self.assertEqual((3, 3.3, 5.3, 'phone-measured'), self.stop_wait(results, name))
        self.assertEqual((0, None, None, 'phone-measured'), self.stop_wait(results, name, 'whole'))

    def test_the_phone_decode_time_is_a_fixed_part_per_chunk_and_a_part_per_audio_second(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.1}, fixed=0.5, takes=((2.0, 10.0), (4.0,)) * 4)
        results = self.run_sweep()
        found = self.row(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4')['stop_wait']
        self.assertAlmostEqual(0.5, found['fixed_s'])
        self.assertAlmostEqual(0.1, found['rate'])
        self.assertEqual((5, 1.64, 3.14, 'phone-measured'),
                         self.stop_wait(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4'))

    def fitted(self, results):
        wait = self.row(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4')['stop_wait']
        return wait['fit'], round(wait['fixed_s'], 5), round(wait['rate'], 5)

    def test_times_that_would_fit_a_negative_rate_give_the_pooled_rate(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': -0.1}, fixed=5.0, takes=((2.0,), (20.0,)) * 5)
        self.assertEqual(('pooled rate', 0.0, 0.35455), self.fitted(self.run_sweep()))

    def test_times_that_would_fit_a_negative_fixed_part_are_fitted_through_the_origin(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.5}, fixed=-1.0, takes=((4.0, 10.0),) * 5)
        self.assertEqual(('through the origin', 0.0, 0.37931), self.fitted(self.run_sweep()))

    def test_two_parts_are_fitted_from_a_longest_chunk_one_and_a_half_times_the_shortest(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.1}, fixed=1.0, takes=((10.0, 14.0),) * 5)
        self.assertEqual(('pooled rate', 0.0, 0.18333), self.fitted(self.run_sweep()))
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.1}, fixed=1.0, takes=((10.0, 15.0),) * 5)
        self.assertEqual(('two parts', 1.0, 0.1), self.fitted(self.run_sweep()))

    def test_fewer_than_ten_phone_chunks_are_no_phone_measurement_and_the_output_says_so(self):
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.2})
        name = 'parakeet-v3-fp32-beam8-dict-chunk20-t4'
        for chunks, basis in ((9, 'without phone basis'), (10, 'phone-measured')):
            self.fixture.phone(rates={'parakeet-v3-fp32': 0.5}, takes=((10.0,),) * chunks)
            results = self.run_sweep('--models', 'parakeet-v3-fp32', 'parakeet-v3-matmul8')
            self.assertEqual(basis, self.basis(results, name))
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.0}, fixed=1.0, takes=((2.0,), (3.0,)))
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'parakeet-v3-matmul8', '--min-chunk', '8', '20',
                                 '--median-target', '100', '--p95-target', '100')
        self.assertEqual([], [found for found in results['named'] if 'fp32' in found])
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('2 Chunks in 1 runs, fewer than the 10 a decode time is fitted from: not phone-measured', comment)
        self.assertIn('phone-measured from 10 Chunks on', comment)

    def verdict(self):
        comment = (self.fixture.out / 'comment.md').read_text()
        return next(line for line in comment.splitlines() if line.startswith('Verdict:'))

    def test_a_named_row_resting_on_chunks_outside_the_fitted_range_is_marked_in_the_verdict_line(self):
        arguments = ('--min-chunk', '8', '20', '--median-target', '100', '--p95-target', '100')
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.0}, fixed=1.0, takes=((2.0,), (3.0,)) * 5)
        [named] = self.run_sweep(*arguments)['named']
        self.assertIn(f'{named} [estimates Chunks of 4.0 to 25.4 s, outside the fitted 2.0 to 3.0 s]', self.verdict())
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.1}, fixed=0.5, takes=((2.0, 30.0),) * 5)
        [named] = self.run_sweep(*arguments)['named']
        self.assertIn(named, self.verdict())
        self.assertNotIn('outside the fitted', self.verdict())

    def test_estimates_shorter_than_every_fitted_chunk_are_outside_the_fitted_range(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.5}, takes=((20.0, 30.0),) * 5)
        wait = self.row(self.run_sweep(), 'parakeet-v3-fp32-beam8-dict-chunk20-t4')['stop_wait']
        self.assertLess(wait['estimated_longest_s'], wait['fit_longest_s'])
        self.assertTrue(wait['outside_fit'])

    def test_each_configuration_prints_its_decode_time_once(self):
        self.run_sweep()
        lines = (self.fixture.out / 'comment.md').read_text().splitlines()
        self.assertEqual(sum(line.startswith('### ') for line in lines),
                         sum(line.startswith('- decode time') for line in lines))

    def test_the_output_says_how_the_two_parts_are_fitted(self):
        self.run_sweep()
        self.assertIn('plain least squares (no outlier handling)', (self.fixture.out / 'comment.md').read_text())

    def test_chunks_of_nearly_one_length_give_the_pooled_rate_and_the_output_says_so(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.1}, fixed=1.0, takes=((10.0, 12.0),) * 5)
        self.assertEqual(('pooled rate', 0.0, 0.19091), self.fitted(self.run_sweep()))
        self.assertIn('0.00 s per Chunk + 0.191 s per audio second (pooled rate)',
                      (self.fixture.out / 'comment.md').read_text())

    def test_the_output_shows_what_was_fitted_and_marks_estimates_outside_it(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.1}, fixed=0.5, takes=((2.0, 10.0), (4.0,)) * 4)
        wait = self.row(self.run_sweep(), 'parakeet-v3-fp32-beam8-dict-chunk20-t4')['stop_wait']
        self.assertEqual(('two parts', 12, 2.0, 10.0, True),
                         tuple(wait[field] for field in ('fit', 'fit_chunks', 'fit_shortest_s', 'fit_longest_s',
                                                         'outside_fit')))
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('12 Chunks of 2.0 to 10.0 s', comment)
        self.assertIn('estimates Chunks of 4.4 to 25.4 s, outside the fitted range', comment)
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.1}, fixed=0.5, takes=((2.0, 30.0),) * 5)
        wait = self.row(self.run_sweep(), 'parakeet-v3-fp32-beam8-dict-chunk20-t4')['stop_wait']
        self.assertFalse(wait['outside_fit'])
        with open(self.fixture.out / 'ranking.csv', newline='') as source:
            found = next(row for row in csv.DictReader(source)
                         if row['name'] == 'parakeet-v3-fp32-beam8-dict-chunk20-t4')
        self.assertEqual(('10', '2.0', '30.0', 'False'), tuple(found[field] for field in
                                                             ('fit_chunks', 'fit_shortest_s', 'fit_longest_s',
                                                              'outside_fit')))

    def test_a_configuration_with_the_same_encoder_is_scaled_by_the_laptop_ratio(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.1}, fixed=0.6, takes=((2.0, 10.0),) * 5)
        results = self.run_sweep('--beams', '4', '8', timed=True)
        row = self.row(results, 'parakeet-v3-fp32-beam4-dict-chunk20-t4')['stop_wait']
        self.assertEqual('extrapolated', row['basis'])
        self.assertAlmostEqual(0.6 * 1.25 / 1.5, row['fixed_s'])
        self.assertAlmostEqual(0.1 * 1.25 / 1.5, row['rate'])

    def test_no_measurement_of_another_encoder_is_scaled_to_a_configuration(self):
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'var-A-enc8', '--median-target', '100',
                                 '--p95-target', '100', timed=True, per_chunk=0.7, rates={'var-A-enc8': 0.0})
        row = self.row(results, 'var-A-enc8-beam8-dict-chunk20-t4')
        self.assertEqual('without phone basis', row['stop_wait']['basis'])
        self.assertAlmostEqual(0.7, row['stop_wait']['fixed_s'])
        self.assertAlmostEqual(0.0, row['stop_wait']['rate'])
        self.assertFalse(row['meets_target'])
        self.assertNotIn('var-A-enc8-beam8-dict-chunk20-t4', results['named'])
        self.assertIn('without phone basis: laptop timing, not a phone estimate',
                      (self.fixture.out / 'comment.md').read_text())

    def basis(self, results, name):
        return self.row(results, name)['stop_wait']['basis']

    def test_a_phone_result_that_differs_in_the_configuration_is_not_a_measurement_of_it(self):
        other_setting, none = 'extrapolated', 'without phone basis'
        near = {
            'another dictionary': (none, dict(verified={'issue11-dictionary.txt': 'sha-other'})),
            'another boost': (other_setting, dict(hotwords={'file': 'issue11-dictionary.txt', 'score': 9.0})),
            'another beam': (other_setting, dict(decoding={'method': 'modified_beam_search', 'max_active_paths': 4})),
            'other threads': (other_setting, dict(threads=2)),
            'another decoder': (none, dict(verified={'model/decoder.onnx': 'sha-other'})),
            'another vocabulary': (none, dict(verified={'model/bpe.vocab': 'sha-other'})),
            'a second model beside it': (none, dict(verified={'other/encoder.onnx': 'sha-other'})),
            'the profiler on': (none, dict(runtime={'profile': True})),
        }
        for label, (basis, changes) in near.items():
            self.fixture.phone(rates={'parakeet-v3-matmul8': 0.25}, name='near', **changes)
            with self.subTest(label):
                self.fixture.out = self.fixture.corpus / label.replace(' ', '-')
                results = self.run_sweep('--models', 'parakeet-v3-matmul8')
                self.assertEqual(basis, self.basis(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'))

    def test_a_phone_run_of_another_encoder_runtime_is_not_a_measurement(self):
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.25})
        path = self.fixture.corpus / 'lab/phone-results/parakeet-v3-matmul8.json'
        data = json.loads(path.read_text())
        data['report']['execution'] = {'encoder': 'onnx-webgpu'}
        path.write_text(json.dumps(data))
        results = self.run_sweep('--models', 'parakeet-v3-matmul8')
        self.assertEqual('without phone basis', self.basis(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'))

    def test_a_phone_measurement_counts_whatever_the_cutting_and_the_silent_chunk_handling(self):
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.25}, cutting={'min_chunk_s': 12.0},
                           post={'skip_silent_chunks': False})
        results = self.run_sweep('--models', 'parakeet-v3-matmul8', '--min-chunk', '8', '20')
        for name in ('parakeet-v3-matmul8-beam8-dict-chunk8-t4', 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'):
            self.assertEqual('phone-measured', self.basis(results, name))
        self.assertEqual('extrapolated', self.basis(results, 'parakeet-v3-matmul8-beam8-nodict-chunk20-t4'))

    def test_the_chunks_of_all_matching_phone_runs_are_pooled(self):
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.2}, name='first')
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.4}, name='second', threads=4,
                           cutting={'min_chunk_s': 8.0})
        path = self.fixture.corpus / 'lab/phone-results/second.json'
        data = json.loads(path.read_text())
        data['report']['runId'] = 'another'
        path.write_text(json.dumps(data))
        results = self.run_sweep('--models', 'parakeet-v3-matmul8')
        row = self.row(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4')
        self.assertAlmostEqual(0.3, row['stop_wait']['rate'])

    def test_model_files_are_told_apart_by_content_however_they_are_named(self):
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.25},
                           verified={'model/encoder.onnx': 'sha-decoder'})
        results = self.run_sweep('--models', 'parakeet-v3-matmul8')
        self.assertEqual('without phone basis', self.basis(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'))
        self.fixture.phone(rates={'parakeet-v3-matmul8': 0.25}, verified={
            'model/acoustic.onnx': 'sha-encoder-parakeet-v3-matmul8', 'model/encoder.onnx': 'sha-decoder'})
        results = self.run_sweep('--models', 'parakeet-v3-matmul8')
        self.assertEqual('phone-measured', self.basis(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4'))

    def measured(self, results, configuration):
        return next(found for found in results['back_test'] if found['configuration'] == configuration)

    def test_the_verdict_back_tests_the_estimate_against_the_phone(self):
        for name in (None, 'again'):
            self.fixture.phone(rates={'parakeet-v3-fp32': 0.5}, takes=((20.0, 10.0), (10.0,), (35.0, 10.0)),
                               measured_late=(0.0, 0.0, 0.5), name=name)
        results = self.run_sweep()
        [found] = results['back_test']
        self.assertEqual('parakeet-v3-fp32, beam 8, dictionary on, 4 threads', found['configuration'])
        self.assertEqual((2, 0), (found['runs'], found['not_replayed']))
        for part, count in (('all', 6), ('within_limit', 4)):
            self.assertEqual(count, found[part]['count'])
            self.assertAlmostEqual(0, found[part]['median_s'])
        self.assertAlmostEqual(-0.5, found['all']['smallest_s'])
        self.assertAlmostEqual(0, found['all']['largest_s'])
        self.assertAlmostEqual(0, found['within_limit']['smallest_s'])
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('all takes (6): median +0.00 s, smallest -0.50 s, largest +0.00 s; '
                      'takes up to 40 s (4): median', comment)
        self.assertNotIn('measured Stop wait', comment)
        self.assertIn('ends when the final text is ready: inserting it is not in it', comment)

    def test_each_run_is_back_tested_with_what_the_other_runs_gave(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.5})
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.9}, overhead=0.3, name='again')
        [found] = self.run_sweep()['back_test']
        self.assertAlmostEqual(-4.2, found['all']['smallest_s'])
        self.assertAlmostEqual(4.2, found['all']['largest_s'])

    def test_a_configuration_with_one_run_is_not_back_tested(self):
        [found] = self.run_sweep()['back_test']
        self.assertNotIn('all', found)
        self.assertEqual(1, found['runs'])
        self.assertIn('one run, not back-tested out of sample', (self.fixture.out / 'comment.md').read_text())

    def test_a_back_test_take_keeps_the_phones_chunk_times(self):
        for name in (None, 'again'):
            self.fixture.phone(rates={'parakeet-v3-fp32': 2.0}, takes=((20.0, 10.0), (10.0,)) * 2, name=name)
        [found] = self.run_sweep()['back_test']
        self.assertAlmostEqual(0, found['all']['largest_s'])

    def test_each_phone_configuration_is_also_estimated_as_if_the_phone_had_not_measured_it(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.25}, name='beam4',
                           decoding={'method': 'modified_beam_search', 'max_active_paths': 4})
        self.run_sweep('--beams', '4', '8')
        self.assertIn('as if unmeasured: no timing pass', (self.fixture.out / 'comment.md').read_text())
        results = self.run_sweep('--beams', '4', '8', timed=True)
        found = self.measured(results, 'parakeet-v3-fp32, beam 8, dictionary on, 4 threads')
        self.assertEqual('parakeet-v3-fp32, beam 4, dictionary on, 4 threads', found['as_unmeasured']['from'])
        self.assertAlmostEqual(0.25 * 1.5 / 1.25, found['as_unmeasured']['rate'])
        self.assertAlmostEqual(0.5, found['rate'])
        self.assertIn('as if unmeasured: scaled from parakeet-v3-fp32, beam 4, dictionary on, 4 threads by the laptop'
                      ' ratio 0.00 s per Chunk + 0.300 s per audio second, phone 0.00 s per Chunk + 0.500',
                      (self.fixture.out / 'comment.md').read_text())

    def test_the_as_if_unmeasured_check_scales_only_from_the_same_encoder(self):
        self.fixture.phone(rates={'var-A-enc8': 0.3})
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'var-A-enc8', timed=True)
        found = self.measured(results, 'var-A-enc8, beam 8, dictionary on, 4 threads')
        self.assertEqual({'note': 'no other phone-measured configuration with its encoder'}, found['as_unmeasured'])

    def test_the_as_if_unmeasured_check_marks_a_ratio_that_rests_on_an_unsteady_setting(self):
        self.fixture.phone(rates={'parakeet-v3-fp32': 0.25}, name='beam4',
                           decoding={'method': 'modified_beam_search', 'max_active_paths': 4})
        mark = 'a setting of this ratio had timing repeats more than 10% apart'
        for slow_loads, unsteady in (((2,), False), ((1, 11), True)):
            results = self.run_sweep('--beams', '4', '8', timed=True, slow_loads=slow_loads)
            self.assertEqual([unsteady] * 2, [found['as_unmeasured']['unsteady'] for found in results['back_test']])
            self.assertEqual(2 if unsteady else 0, (self.fixture.out / 'comment.md').read_text().count(mark))

    def test_a_phone_setting_outside_the_grid_is_timed_back_tested_and_scaled_from(self):
        (self.fixture.corpus / 'lab/phone-results/parakeet-v3-fp32.json').unlink()
        for name in ('first', 'again'):
            self.fixture.phone(rates={'parakeet-v3-matmul8': 0.2}, name=name)
        self.fixture.phone(rates={'var-A-enc8': 0.3}, name='elsewhere')
        results = self.run_sweep('--models', 'parakeet-v3-matmul8', '--beams', '4', timed=True,
                                 rates={'parakeet-v3-fp32': 0.2})
        row = self.row(results, 'parakeet-v3-matmul8-beam4-dict-chunk20-t4')['stop_wait']
        self.assertEqual('extrapolated', row['basis'])
        self.assertAlmostEqual(0.2 * 1.25 / 1.5, row['rate'])
        found = self.measured(results, 'parakeet-v3-matmul8, beam 8, dictionary on, 4 threads')
        self.assertEqual(20, found['all']['count'])
        self.assertEqual(1, self.measured(results, 'var-A-enc8, beam 8, dictionary on, 4 threads')['runs'])
        timed = {found['name'] for found in self.timing()['settings'].values()}
        self.assertTrue(any(name.startswith('phone-') for name in timed))
        self.assertEqual(5, len(timed))

    def test_laptop_figures_come_only_from_the_timing_pass(self):
        results = self.run_sweep('--beams', '4', '8')
        row = self.row(results, 'parakeet-v3-fp32-beam4-dict-chunk20-t4')
        self.assertEqual(('extrapolated', None, None), (row['stop_wait']['basis'], row['stop_wait']['rate'],
                                                       row['stop_wait']['inside']['median_s']))
        self.assertEqual(5, row['stop_wait']['inside']['stops'])
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('No timing pass yet', comment)
        self.assertIn('no estimate, not timed', comment)
        cached = sorted((self.fixture.out / 'cache').iterdir())[0].read_text()
        self.assertNotIn('seconds', cached)

    def timing(self):
        return json.loads((self.fixture.out / 'timing.json').read_text())

    def test_the_timing_pass_times_the_same_chunks_for_every_setting_three_times_interleaved(self):
        self.assertEqual(0, self.fixture.main(sweep, self.fixture.arguments('--beams', '4', '8', '--time',
                                                                            '--timing-chunks', '3',
                                                                            '--min-chunk', '3', '8', '20')))
        record = self.timing()
        self.assertEqual(3, len(record['chunks']))
        settings = list(record['settings'].values())
        self.assertEqual(5, len(settings))
        for found in settings:
            self.assertEqual([3, 3, 3], [len(repeat) for repeat in found['seconds']])
            self.assertEqual(3, len(found['load']))
        decoded = self.fixture.engine.decoded
        self.assertEqual(90, len(decoded))
        self.assertEqual(decoded[::2], decoded[1::2])
        order = [name for name, _ in decoded[::6]]
        first, second, third = order[:5], order[5:10], order[10:]
        self.assertEqual(5, len(set(first)))
        self.assertEqual(first[::-1], second)
        self.assertEqual(first, third)
        chunks = {json.dumps(audio) for _, audio in decoded}
        self.assertEqual(3, len(chunks))
        for name in ('results.json', 'comment.md', 'ranking.csv', 'runs', 'cache'):
            self.assertFalse((self.fixture.out / name).exists())

    def test_the_timing_pass_takes_the_smallest_repeat_and_marks_every_row_that_rests_on_an_unsteady_setting(self):
        results = self.run_sweep('--beams', '4', '8', timed=True, slow_loads=(1, 11))
        self.assertAlmostEqual(0.5 * 1.25 / 1.5,
                               self.row(results, 'parakeet-v3-fp32-beam4-dict-chunk20-t4')['stop_wait']['rate'])
        self.assertEqual([True] * 5, [row['timing_unsteady'] for row in results['configurations']])
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('Repeats differ by more than 10% for: ', comment)
        self.assertIn('load average', comment)
        self.assertIn('including the pass itself', comment)

    def test_an_unsteady_setting_no_other_row_is_scaled_from_marks_only_itself(self):
        results = self.run_sweep('--beams', '4', '8', timed=True, slow_loads=(2,))
        self.assertEqual(['parakeet-v3-fp32-greedy-nodict-chunk20-t4'],
                         [row['name'] for row in results['configurations'] if row['timing_unsteady']])

    def test_the_first_decode_of_a_chunk_is_not_what_is_timed_and_its_excess_is_reported(self):
        def laptop_fit(**fake):
            results = self.run_sweep('--models', 'parakeet-v3-fp32', 'var-A-enc8', timed=True, **fake)
            wait = self.row(results, 'var-A-enc8-beam8-dict-chunk20-t4')['stop_wait']
            return wait['basis'], wait['fixed_s'], wait['rate']

        basis, fixed, rate = without_first_use = laptop_fit()
        _, faster_fixed, faster_rate = laptop_fit(first_use=0.5)
        self.assertAlmostEqual(fixed / 2, faster_fixed)
        self.assertAlmostEqual(rate / 2, faster_rate)
        self.assertEqual(without_first_use, laptop_fit(first_use=2.0))
        self.assertIn('the first decode takes 2.00 times the second (median)',
                      (self.fixture.out / 'comment.md').read_text())

    def test_the_timing_pass_needs_no_target_or_margin(self):
        arguments = self.fixture.arguments('--time')
        for option in ('--median-target', '--p95-target', '--max-take-seconds', '--max-word-rise'):
            at = arguments.index(option)
            del arguments[at:at + 2]
        self.assertEqual(0, self.fixture.main(sweep, arguments))
        self.assertTrue(self.timing()['settings'])

    def test_the_control_is_neither_ranked_nor_named(self):
        results = self.run_sweep('--median-target', '100', '--p95-target', '100')
        name = 'parakeet-v3-fp32-beam8-dict-chunk20-t4'
        row = self.row(results, name)
        self.assertEqual((True, False), (row['control'], row['meets_target']))
        self.assertNotIn(name, results['ranking'] + results['named'])
        results = self.run_sweep()
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertNotIn('Fastest admissible', comment.split('Control (Candidate A), not ranked:')[0]
                         if results['ranking'] else comment)

    def test_it_says_so_when_only_the_control_is_admissible(self):
        self.run_sweep('--beams', '8', '--models', 'parakeet-v3-fp32')
        row_names = (self.fixture.out / 'results.json').read_text()
        self.assertIn('"ranking": []', row_names)
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('No configuration other than the control is admissible.', comment)
        self.assertNotIn('Fastest admissible', comment)

    def test_near_misses_are_those_within_the_controls_own_difference_between_feed_sizes(self):
        worse = {'var-A-enc8': [('did not', 'did'), ('leaves at nine', 'leaves at two')]}
        results = self.run_sweep('--models', 'parakeet-v3-fp32', 'parakeet-v3-matmul8', 'var-A-enc8',
                                 noisy_feeds=(800,), mistakes=worse)
        matmul8 = self.row(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4')
        var_a = self.row(results, 'var-A-enc8-beam8-dict-chunk20-t4')
        self.assertEqual((False, False), (matmul8['admissible'], var_a['admissible']))
        self.assertEqual([], var_a['near_miss'])
        self.assertIn({'language': 'en', 'feed': 640, 'count': 'meaning_changing_errors', 'errors': 1, 'control': 0,
                       'control_spread': 1}, matmul8['near_miss'])
        comment = (self.fixture.out / 'comment.md').read_text()
        near = comment.split('Near misses, not admissible')[1].split('Back-test')[0]
        self.assertIn('parakeet-v3-matmul8-beam8-dict-chunk20-t4', near)
        self.assertIn('en feed 640 meaning changing errors 1 vs 0 (control differs by 1)', near)
        self.assertNotIn('var-A-enc8-beam8-dict', near)
        results = self.run_sweep('--models', 'parakeet-v3-matmul8')
        self.assertEqual([], self.row(results, 'parakeet-v3-matmul8-beam8-dict-chunk20-t4')['near_miss'])

    def test_the_verdict_line_states_which_thread_counts_ran_and_which_did_not(self):
        self.run_sweep('--threads', '2', '4')
        verdict = next(line for line in (self.fixture.out / 'comment.md').read_text().splitlines()
                       if line.startswith('Verdict:'))
        self.assertIn('Thread counts run: 2, 4; not run from the grid default: 6, 8.', verdict)

    def test_the_stops_are_worded_as_what_they_are_and_the_clips_as_the_same_in_every_feed_size(self):
        self.run_sweep('--beams', '4', '8')
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('Stops inside a take (5)', comment)
        self.assertIn('or a forced cut at the speech limit of 20 s', comment)
        self.assertNotIn('pause-bounded', comment)
        self.assertIn('are the same in all three Feed sizes', comment)

    def test_the_end_of_a_take_is_not_counted_among_the_stops_inside_it(self):
        with mock.patch('stop_wait_sweep.tests.fixtures.PAUSE', 0.2):
            results = self.run_sweep()
        wait = self.row(results, 'parakeet-v3-fp32-beam8-dict-chunk20-t4')['stop_wait']
        self.assertEqual((2, 3), (wait['whole']['stops'], wait['inside']['stops']))

    def test_the_cache_keys_of_the_decodes_do_not_change(self):
        self.run_sweep()
        self.assertEqual(['b46ee286b2ca3df3e2b437be704501b005cbdd4eb2942b706840da36b7c1f051.jsonl',
                          'c887c56814fc068e8d39e2eed29af716e9102c689a46ff70d2f9bf22fb51acf7.jsonl',
                          'f839634f0a1b266397729e7bd884d171e8139fac5875bd37c3abaa4152b74a40.jsonl'],
                         sorted(path.name for path in (self.fixture.out / 'cache').iterdir()))

    def test_a_cache_written_with_timings_is_reused_without_decoding(self):
        self.run_sweep()
        for path in (self.fixture.out / 'cache').iterdir():
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            path.write_text(''.join(json.dumps(dict(row, seconds=9.0)) + '\n' for row in rows))
        self.run_sweep()
        self.assertEqual((0, 0), (len(self.fixture.engine.decoded), self.fixture.engine.loaded))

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
        results = self.run_sweep('--min-chunk', '8', '20', '--median-target', '7', '--p95-target', '13')
        self.assertEqual([], results['named'])
        comment = (self.fixture.out / 'comment.md').read_text()
        self.assertIn('whole takes (2): median 8.00 s, p95 12.60 s, fails', comment)
        self.assertIn('Stops inside a take (5): median 3.70 s, p95 12.80 s, meets', comment)
        self.assertIn('Below 20 Stops the p95 is the maximum', comment)
        self.assertIn('not independent', comment)
        with open(self.fixture.out / 'ranking.csv', newline='') as source:
            first = next(csv.DictReader(source))
        self.assertEqual(('5', '2'), (first['inside_stops'], first['whole_takes']))

    def test_a_setting_with_the_same_dictionary_and_boost_supplies_the_ratio_before_another(self):
        self.fixture.phone(rates={'var-A-enc8': 0.2}, name='same')
        self.fixture.phone(rates={'var-A-enc8': 0.9}, name='other',
                           hotwords={'file': 'issue11-dictionary.txt', 'score': 9.0})
        results = self.run_sweep('--models', 'var-A-enc8', '--beams', '4', '8', timed=True)
        self.assertAlmostEqual(0.2 * 1.25 / 1.5,
                               self.row(results, 'var-A-enc8-beam4-dict-chunk20-t4')['stop_wait']['rate'])

    def test_a_phone_only_model_folder_that_cannot_be_read_does_not_stop_the_sweep(self):
        self.fixture.phone(rates={'odd': 0.3})
        results = self.run_sweep(broken={'odd'})
        found = self.measured(results, 'odd, beam 8, dictionary on, 4 threads')
        self.assertEqual(1, found['runs'])
        self.run_sweep(timed=True, broken={'odd'})
        self.assertIn('no setting of this sweep has its model files and Dictionary', (self.fixture.out / 'comment.md').read_text())

    def test_the_dictionary_effect_compares_the_same_configuration_with_and_without_it(self):
        results = self.run_sweep(noisy_feeds=(512, 800))
        row = next(row for row in results['configurations']
                   if row['name'] == 'parakeet-v3-fp32-beam8-dict-chunk20-t4')
        self.assertEqual('parakeet-v3-fp32-beam8-nodict-chunk20-t4', row['dictionary_effect']['without'])
        english = next(g for g in row['dictionary_effect']['languages'] if g['language'] == 'en')
        self.assertEqual(640, row['dictionary_effect']['feed'])
        self.assertEqual((0, 2), (english['with']['errors'], english['without']['errors']))
        self.assertEqual((0, 1), (english['with']['meaning_changing_errors'],
                                  english['without']['meaning_changing_errors']))

    def test_the_verdict_names_the_two_fastest_admissible_configurations_that_meet_the_target(self):
        results = self.run_sweep('--min-chunk', '3', '8', '12', '20', '--median-target', '11', '--p95-target', '13')
        self.assertEqual(['parakeet-v3-fp32-beam8-dict-chunk3-t4', 'parakeet-v3-fp32-beam8-dict-chunk8-t4'],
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
        self.fixture.phone(rates={'var-A-enc8': 0.2})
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
