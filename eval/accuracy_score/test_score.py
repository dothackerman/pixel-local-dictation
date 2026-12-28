import copy
import json
import tempfile
import subprocess
import sys
import csv
from pathlib import Path
import unittest
from unittest import mock

from accuracy_score import meaning, score as dictionary_score
from stop_wait_sweep import variant


def at_every_feed(name, text, others={}):
    first, *rest = variant.FEEDS
    return {'file': name, 'feed': first, 'text': text,
            'jitter': [{'feed': feed, 'text': others.get(feed, text)} for feed in rest]}


class DictionaryScoringTests(unittest.TestCase):
    def test_cli_does_not_print_private_paths_on_file_error(self):
        result = subprocess.run([sys.executable, '-m', 'accuracy_score.score', 'dictionary',
                                 'private-take-name', 'output'], capture_output=True, text=True)
        self.assertNotEqual(0, result.returncode)
        self.assertNotIn('private-take-name', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_guard_detects_replacing_one_false_accepted_term_with_another(self):
        result = dictionary_score.score_guard('Go home', 'Go Birch', 'Go Aster',
                                              'en', ['Aster', 'Birch'])
        self.assertEqual(result['strict_introduced_dictionary_false_accepts'], 1)

    def test_guard_compares_aligned_occurrences_instead_of_net_error_counts(self):
        cases = [
            ('insertion replacement', 'Go home', 'Go home Aster', 'Go home Birch', 1),
            ('substitution and insertion cancellation', 'Go home now',
             'Go Aster now Aster', 'Go home Aster Aster', 1),
            ('unchanged false accept with another correction', 'Go home now',
             'Go Aster later', 'Go Aster now', 0),
            ('valid correction', 'Go Aster', 'Go Birch', 'Go Aster', 0),
            ('same word at another reference location', 'Go home then work',
             'Go Aster then work', 'Go home then Aster', 1),
            ('duplicate at same insertion gap', 'Go home',
             'Go home Aster', 'Go home Aster Aster', 1),
            ('unchanged duplicates', 'Go home',
             'Go home Aster Aster', 'Go home Aster Aster', 0),
            ('case and punctuation normalization', 'Go home',
             'Go ASTER!', 'Go aster.', 0),
        ]
        for label, reference, control, candidate, expected in cases:
            with self.subTest(label=label):
                result = dictionary_score.score_guard(reference, candidate, control,
                                                      'en', ['Aster', 'Birch'])
                self.assertEqual(result['strict_introduced_dictionary_false_accepts'], expected)

    def test_guard_keeps_strict_listed_set_and_formatting_normalization(self):
        result = dictionary_score.score_guard('Go home', 'Go and', 'Go home',
                                              'en', ['Fern & Footpath'])
        self.assertEqual(result['introduced_dictionary_false_accepts'], 1)
        self.assertEqual(result['strict_introduced_dictionary_false_accepts'], 0)
        result = dictionary_score.score_guard('Die Straße ist frei', 'Die Straße ist Aster',
                                              'Die Strasse ist Aster', 'de', ['Aster'])
        self.assertEqual(result['strict_introduced_dictionary_false_accepts'], 0)
        result = dictionary_score.score_guard('Go blue-green home', 'Go blue green Aster',
                                              'Go bluegreen Aster', 'en', ['Aster'])
        self.assertEqual(result['strict_introduced_dictionary_false_accepts'], 0)

    def test_decimal_values_attached_to_units_are_spacing_variants(self):
        for language, reference, hypothesis in [
            ('de', 'Der Weg ist 1,5km lang.', 'Der Weg ist 1,5 km lang.'),
            ('en', 'It holds 4.8GB.', 'It holds 4.8 GB.'),
            ('de', 'Die Änderung beträgt -1,5km.', 'Die Änderung beträgt -1,5 km.'),
            ('en', 'The change is +4.8GB.', 'The change is +4.8 GB.'),
        ]:
            with self.subTest(language=language):
                self.assertEqual(dictionary_score.score_text(reference, hypothesis, language)['errors'], 0)

    def test_decimal_unit_spacing_does_not_hide_different_numeric_values(self):
        for language, reference, hypothesis in [
            ('de', '1,5km', '1,6 km'),
            ('en', '4.8GB', '48 GB'),
            ('en', '-4.8GB', '-4.9 GB'),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = dictionary_score.score_text(reference, hypothesis, language)
                self.assertEqual(result['errors'], 1)
                self.assertEqual(result['number_format_errors'], 1)

    def test_decimal_unit_boundary_keeps_ordinals_and_attached_clock_times(self):
        for language, reference, hypothesis in [
            ('en', 'On the 12th day', 'On the twelfth day'),
            ('en', 'Meet at 9.20am', 'Meet at nine twenty am'),
            ('de', 'Um 14.35Uhr', 'Um vierzehn Uhr fünfunddreissig'),
        ]:
            with self.subTest(reference=reference):
                self.assertEqual(dictionary_score.score_text(reference, hypothesis, language)['errors'], 0)

    def test_distinct_spoken_numbers_are_not_spacing_variants(self):
        for lang, reference, hypothesis in [('en', 'two three', 'twenty three'),
                                            ('de', 'zwei drei', 'dreiundzwanzig')]:
            with self.subTest(lang=lang):
                self.assertGreater(dictionary_score.score_text(reference, hypothesis, lang)['errors'], 0)

    def test_formatting_forms_do_not_count_as_word_errors(self):
        examples = [
            ('de', 'Der Tensor-Chip kostet 4,80 Franken.', 'Der Tensorchip kostet vier Franken achtzig.'),
            ('en', 'The blue-green box costs £3.80.', 'The blue green box costs three pounds eighty.'),
            ('de', 'Die Strasse hat 16 GB.', 'Die Straße hat sechzehn Gigabytes.'),
            ('en', 'Pixel 10 has 16 GB.', 'Pixel10 has 16GB.'),
            ('en', 'Meet at nine twenty am.', 'Meet at 9.20 am.'),
            ('de', 'Um vierzehn Uhr fünfunddreissig.', 'Um 14.35 Uhr.'),
        ]
        for language, reference, hypothesis in examples:
            with self.subTest(language=language, reference=reference):
                self.assertEqual(dictionary_score.score_text(reference, hypothesis, language)['errors'], 0)

    def test_error_types_partition_the_alignment_and_count_false_accepts(self):
        result = dictionary_score.score_text(
            'Aster paid 12 francs yesterday', 'Birch paid 13 francs today Cedar',
            'en', ['Aster', 'Birch', 'Cedar'])
        self.assertEqual(result['errors'], 4)
        self.assertEqual((result['listed_errors'], result['number_format_errors'], result['other_errors']), (2, 1, 1))
        self.assertEqual((result['dictionary_insertions'], result['dictionary_substitutions']), (1, 1))

    def test_substitution_toward_dictionary_still_counts_as_harm_to_unlisted_speech(self):
        result = dictionary_score.score_text('Visit home', 'Visit Aster', 'en', ['Aster'])
        self.assertEqual((result['other_errors'], result['listed_errors'], result['dictionary_substitutions']), (1, 0, 1))

    def test_repeated_listed_word_is_an_insertion_even_when_reference_contains_it(self):
        result = dictionary_score.score_text('Visit Aster', 'Visit Aster Aster', 'en', ['Aster'])
        self.assertEqual(result['dictionary_insertions'], 1)
        self.assertEqual(result['listed_errors'], 1)

    def test_strict_counts_ignore_generic_words_from_multiword_entries(self):
        result = dictionary_score.score_text('Meet Frau Keller or Aster', 'Meet Herr Keller and Aster Aster',
                                             'en', ['Frau Keller', 'Fern & Footpath', 'Aster'])
        self.assertEqual((result['listed_errors'], result['strict_listed_errors']), (2, 1))
        self.assertEqual((result['dictionary_substitutions'], result['strict_dictionary_substitutions']), (1, 0))
        self.assertEqual((result['dictionary_insertions'], result['strict_dictionary_insertions']), (1, 1))
        self.assertTrue(dictionary_score.STOP_WORDS.issuperset({'and', 'und', 'frau', 'chip', 'bahnhof'}))

    def test_report_rows_bind_counts_to_feed_run_and_no_dictionary_control(self):
        control = {'variant': {'name': 'control', 'decoding': {'method': 'modified_beam_search'}, 'hotwords': {'file': '', 'score': 2.0}},
                   'takes': [{'file': 'a.wav', 'text': 'Visit wrong', 'jitter': [
                       {'feed': 512, 'text': 'Visit wrong'}, {'feed': 800, 'text': 'Visit wrong'}]}]}
        candidate = copy.deepcopy(control)
        candidate['variant']['name'] = 'candidate'
        candidate['variant']['hotwords']['file'] = 'dictionary.txt'
        candidate['takes'][0]['text'] = 'Visit Aster'
        refs = {'a.wav': ('en', 'Visit Aster')}
        with self.assertRaisesRegex(ValueError, 'control'):
            dictionary_score.score_report(candidate, refs, ['Aster'], run_id='candidate-1')
        rows = dictionary_score.score_report(candidate, refs, ['Aster'], run_id='candidate-1',
                                             control=control, control_run_id='control-1')
        self.assertEqual([(r['feed'], r['errors']) for r in rows], [(512, 1), (640, 0), (800, 1)])
        self.assertTrue(all(r['run_id'] == 'candidate-1' and r['control_run_id'] == 'control-1'
                            and len(r['report_sha256']) == 64 for r in rows))
        wrong = copy.deepcopy(control)
        wrong['variant']['threads'] = 8
        with self.assertRaisesRegex(ValueError, 'same pipeline'):
            dictionary_score.score_report(candidate, refs, ['Aster'], run_id='candidate-1',
                                          control=wrong, control_run_id='wrong')

    def test_existing_scripted_references_are_resolved_by_take(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'scripts').mkdir()
            (root / 'references').mkdir()
            (root / 'takes.json').write_text(json.dumps({'a.wav': 'en-1', 'b.wav': 'D6'}))
            (root / 'scripts/en-1.txt').write_text('Hello there')
            (root / 'references/baseline-v1.json').write_text(json.dumps(
                {'schema_version': 1, 'references': {'D6': ['de', 'Guten Tag']}}))
            self.assertEqual(dictionary_score.scripted_references(root),
                             {'a.wav': ('en', 'Hello there'), 'b.wav': ('de', 'Guten Tag')})

    def test_guard_cli_reads_guard_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'report.json').write_text(json.dumps({'guard': [{'id': 'x', 'lang': 'en', 'text': 'hello'}]}))
            (root / 'refs.tsv').write_text('id\tlang\tseconds\treference\nx\ten\t1.0\thello world\n')
            subprocess.run([sys.executable, str(Path(dictionary_score.__file__)), 'guard',
                            str(root / 'report.json'), str(root / 'refs.tsv'), str(root / 'scores.csv')], check=True)
            with (root / 'scores.csv').open() as source:
                rows = list(csv.DictReader(source))
            self.assertEqual((rows[0]['language'], rows[0]['errors']), ('en', '1'))

    def test_guard_report_scores_every_public_clip_and_rejects_missing(self):
        report = {'guard': [{'id': 'a', 'lang': 'en', 'text': 'one wrong'},
                            {'id': 'b', 'lang': 'de', 'text': 'zwei'}]}
        refs = {'a': ('en', 'one right'), 'b': ('de', 'zwei')}
        rows = dictionary_score.score_guard_report(report, refs)
        self.assertEqual([(r['language'], r['errors']) for r in rows], [('de', 0), ('en', 1)])
        with self.assertRaisesRegex(ValueError, 'coverage'):
            dictionary_score.score_guard_report({'guard': report['guard'][:1]}, refs)

    def test_guard_control_must_be_the_same_pipeline_without_dictionary(self):
        candidate = {'variant': {'hotwords': {'file': 'dictionary.txt'},
                                 'decoding': {'method': 'modified_beam_search'}},
                     'guard': [{'id': 'a', 'lang': 'en', 'text': 'hello'}]}
        control = copy.deepcopy(candidate)
        control['variant']['hotwords']['file'] = ''
        control['variant']['threads'] = 8
        with self.assertRaisesRegex(ValueError, 'same pipeline'):
            dictionary_score.score_guard_report(candidate, {'a': ('en', 'hello')}, control=control)

    def test_dictionary_keeps_currency_after_price_and_explicit_name_components(self):
        entries = dictionary_score.prepare_dictionary(
            ['4.80 Franken', 'Aster Birch', 'Lange Straße', '123'], names=['Aster Birch'])
        self.assertEqual(entries, ['Franken', 'Aster Birch', 'Lange Straße', 'Lange Strasse', 'Aster', 'Birch'])
        self.assertFalse(any(c.isdigit() for entry in entries for c in entry))
        self.assertNotIn('Lange', entries)

    def test_negation_added_lost_or_replaced_changes_meaning_in_both_languages(self):
        for language, reference, hypothesis in [
            ('en', 'We can go', 'We can not go'),
            ('en', 'We do not go', 'We do go'),
            ('en', 'We will not go', 'We will never go'),
            ('en', 'We can go', "We can't go"),
            ('de', 'Wir gehen heute', 'Wir gehen heute nicht'),
            ('de', 'Ich habe keine Zeit', 'Ich habe Zeit'),
            ('de', 'Das geht nicht', 'Das geht nie'),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = dictionary_score.score_text(reference, hypothesis, language)
                self.assertEqual((result['negation_errors'], result['meaning_changing_errors']), (1, 1))

    def test_respelled_negation_is_no_meaning_change(self):
        for language, reference, hypothesis in [
            ('en', "We don't go", 'We do not go'),
            ('en', 'We cannot go', "We can't go"),
            ('en', "We won't go", 'We will not go'),
            ('de', 'Ich habe keine Zeit', 'Ich habe keinen Zeit'),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = dictionary_score.score_text(reference, hypothesis, language)
                self.assertGreater(result['errors'], 0)
                self.assertEqual((result['negation_errors'], result['meaning_changing_errors']), (0, 0))

    def test_number_is_meaning_changing_only_when_its_value_differs(self):
        for language, reference, hypothesis, expected in [
            ('en', 'I paid twenty francs', 'I paid 20 francs', 0),
            ('en', 'I paid 20 francs', 'I paid 30 francs', 1),
            ('de', 'Ich zahle zwanzig Franken', 'Ich zahle 20 Franken', 0),
            ('de', 'Ich zahle 20 Franken', 'Ich zahle 30 Franken', 1),
            ('en', 'Take one pill', 'Take 1 pill', 0),
            ('de', 'Nimm eins davon', 'Nimm 1 davon', 0),
            ('en', 'Take one pill', 'Take two pills', 1),
            ('en', 'I like this one', 'I like this', 0),
            ('en', 'It costs one million', 'It costs', 1),
            ('en', 'It costs two thousand francs', 'It costs 2000 francs', 0),
            ('de', 'Es kostet 3 Millionen', 'Es kostet 3000000', 0),
            ('en', 'It costs two thousand francs', 'It costs 3000 francs', 1),
            ('en', 'Call at 09 15', 'Call at 9 15', 0),
            ('en', 'From 2 to 3', 'From 3 to 2', 2),
            ('en', 'Rows 2 3 are free', 'Rows 3 2 are free', 2),
            ('en', 'I have 5 cats', 'I have cats', 1),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = dictionary_score.score_text(reference, hypothesis, language)
                self.assertEqual((result['number_value_errors'], result['meaning_changing_errors']), (expected, expected))

    def test_wrong_name_is_a_listed_term_or_an_english_mid_sentence_capital(self):
        for language, reference, hypothesis, dictionary, expected in [
            ('en', 'Visit Aster today', 'Visit Astra today', ['Aster'], 1),
            ('de', 'Besuche Aster heute', 'Besuche Astra heute', ['Aster'], 1),
            ('en', 'Go home now', 'Go Aster now', ['Aster'], 1),
            ('en', 'We met Alice yesterday', 'We met Alex yesterday', [], 1),
            ('en', 'We met Alice yesterday', 'We met yesterday', [], 1),
            ('en', 'Twenty one days later, we saw Alice.', 'Twenty one days later, we saw Alex.', [], 1),
            ('en', 'We met Alice yesterday', 'We met alice yesterday', [], 0),
            ('en', 'Alice left. Bring the cake', 'Alex left. Sing the cake', [], 0),
            ('en', 'Then I left', 'Then a left', [], 0),
            ('en', "Then I'm done", 'Then am done', [], 0),
            ('en', 'We asked Dr. Keller about it', 'We asked Dr. Kelly about it', [], 1),
            ('de', 'Wir sehen den Hund', 'Wir sehen den Mund', [], 0),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = dictionary_score.score_text(reference, hypothesis, language, dictionary)
                self.assertEqual((result['name_errors'], result['meaning_changing_errors']), (expected, expected))

    def test_report_and_guard_rows_count_meaning_changes_per_language_beside_todays_counts(self):
        report = {'guard': [{'id': 'a', 'lang': 'en', 'text': 'we did go with Alex at 3'},
                            {'id': 'b', 'lang': 'de', 'text': 'ich habe 2 Hunde'}],
                  'takes': [{'file': 'a', 'text': 'we did go with Alex at 3'},
                            {'file': 'b', 'text': 'ich habe 2 Hunde'}]}
        refs = {'a': ('en', 'We did not go with Alice at two'), 'b': ('de', 'Ich habe keine zwei Hunde')}
        for rows in (dictionary_score.score_guard_report(report, refs),
                     dictionary_score.score_report(report, refs, run_id='run-1')):
            self.assertEqual([(r['language'], r['negation_errors'], r['number_value_errors'], r['name_errors'],
                               r['meaning_changing_errors']) for r in rows],
                             [('de', 1, 0, 0, 1), ('en', 1, 1, 1, 3)])
            self.assertEqual([(r['errors'], r['listed_errors'], r['number_format_errors'], r['other_errors'])
                              for r in rows], [(1, 0, 0, 1), (3, 0, 1, 2)])

    def test_accuracy_guard_gives_a_verdict_and_reason_per_language(self):
        refs = {'e': ('en', 'We did not go'), 'd': ('de', 'Wir gehen heute')}
        def report(english, german):
            return {'takes': [at_every_feed('e', english), at_every_feed('d', german)]}
        rows = dictionary_score.accuracy_guard_verdict(report('We did go', 'Wir gehen heute'),
                                               report('We did not go', 'Wir gehen heute'), refs, max_word_rise=5)
        self.assertEqual([(r['language'], r['admissible']) for r in rows], [('de', 'yes'), ('en', 'no')])
        for row, reason in ((rows[0], 'meaning-changing errors 0 vs 0, word errors 0 vs 0'),
                            (rows[1], 'meaning-changing errors 1 vs 0 (worse), word errors 1 vs 0 (more than 5% worse)')):
            self.assertEqual(row['reason'], '; '.join(f'feed {feed}: {reason}' for feed in (512, 640, 800)))

    def test_accuracy_guard_allows_word_errors_up_to_the_relative_rise(self):
        words = ' '.join(['cat'] * 30)
        def report(errors):
            return {'takes': [at_every_feed('a', ' '.join(['dog'] * errors + ['cat'] * (30 - errors)))]}
        for errors, expected in ((19, 'yes'), (20, 'yes'), (21, 'yes'), (22, 'no')):
            with self.subTest(errors=errors):
                rows = dictionary_score.accuracy_guard_verdict(report(errors), report(20), {'a': ('en', words)},
                                                       max_word_rise=5)
                self.assertEqual(rows[0]['admissible'], expected)

    def test_accuracy_guard_refuses_a_margin_that_is_no_finite_number_of_zero_or_more(self):
        refs = {'a': ('en', 'We did not go')}
        report = {'takes': [at_every_feed('a', 'We did not go')]}
        self.assertEqual(dictionary_score.accuracy_guard_verdict(report, report, refs, max_word_rise=0)[0]['admissible'], 'yes')
        for margin in ('nan', 'inf', '-inf', '-1'):
            with self.subTest(margin=margin):
                with self.assertRaisesRegex(ValueError, 'margin'):
                    dictionary_score.accuracy_guard_verdict(report, report, refs, max_word_rise=float(margin))
                result = subprocess.run([sys.executable, str(Path(dictionary_score.__file__)), 'verdict', 'a', 'b', 'c', 'd',
                                         f'--max-word-rise={margin}'], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn('--max-word-rise', result.stderr)

    def test_accuracy_guard_covers_every_feed_and_the_public_clips_on_the_same_audio(self):
        refs = {'a': ('en', 'We did not go')}
        clips = {'c': ('en', 'We met Alice')}
        def report(at_800='We did not go', clip='We met Alice'):
            return {'takes': [at_every_feed('a', 'We did not go', {800: at_800})],
                    'guard': [{'id': 'c', 'lang': 'en', 'text': clip}]}
        for label, run_report, expected in (('same', report(), 'yes'),
                                            ('one feed', report(at_800='We did go'), 'no'),
                                            ('clip', report(clip='We met Alex'), 'no')):
            with self.subTest(label=label):
                rows = dictionary_score.accuracy_guard_verdict(run_report, report(), refs, max_word_rise=5,
                                                       clip_references=clips)
                self.assertEqual(rows[0]['admissible'], expected)
        with self.assertRaisesRegex(ValueError, 'coverage'):
            dictionary_score.accuracy_guard_verdict(report(), {'takes': report()['takes']}, refs, max_word_rise=5,
                                            clip_references=clips)
        other_feeds = {'takes': [{'file': 'a', 'text': 'We did not go'}], 'guard': report()['guard']}
        with self.assertRaisesRegex(ValueError, 'coverage'):
            dictionary_score.accuracy_guard_verdict(report(), other_feeds, refs, max_word_rise=5, clip_references=clips)
        with self.assertRaisesRegex(ValueError, 'clip'):
            dictionary_score.accuracy_guard_verdict(report(), report(), refs, max_word_rise=5)
        with self.assertRaisesRegex(ValueError, 'incomplete feed coverage'):
            dictionary_score.accuracy_guard_verdict(other_feeds, other_feeds, refs, max_word_rise=5, clip_references=clips)

    def test_verdict_cli_writes_one_row_per_language(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'run.json').write_text(json.dumps(
                {'takes': [at_every_feed('a', 'we did go')], 'guard': [{'id': 'c', 'lang': 'de', 'text': 'zwei Hunde'}]}))
            (root / 'control.json').write_text(json.dumps(
                {'takes': [at_every_feed('a', 'we did not go')],
                 'guard': [{'id': 'c', 'lang': 'de', 'text': 'zwei Hunde'}]}))
            (root / 'refs.json').write_text(json.dumps({'a': ['en', 'We did not go']}))
            (root / 'clips.tsv').write_text('id\tlang\tseconds\treference\nc\tde\t1.0\tzwei Hunde\n')
            command = [sys.executable, str(Path(dictionary_score.__file__)), 'verdict', str(root / 'run.json'),
                       str(root / 'control.json'), str(root / 'refs.json'), str(root / 'verdict.csv'),
                       '--clips', str(root / 'clips.tsv')]
            self.assertNotEqual(0, subprocess.run(command, capture_output=True).returncode)
            subprocess.run([*command, '--max-word-rise', '5'], check=True)
            with (root / 'verdict.csv').open() as source:
                rows = list(csv.DictReader(source))
            self.assertEqual([(r['language'], r['admissible']) for r in rows], [('de', 'yes'), ('en', 'no')])

    def assert_number_values(self, cases):
        for language, reference, hypothesis, expected in cases:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = dictionary_score.score_text(reference, hypothesis, language)
                self.assertEqual((result['number_value_errors'], result['meaning_changing_errors']),
                                 (expected, expected))

    def test_number_value_change_is_counted_where_the_digit_itself_aligns(self):
        self.assert_number_values([
            ('en', 'two thousand francs', 'two francs', 1),
            ('en', 'two francs', 'two thousand francs', 1),
            ('en', '2 million', '2 thousand', 1),
            ('en', '2 million', '2 billion', 1),
            ('de', '3 Millionen', '3 Franken', 1),
            ('de', '3 Millionen', '3 Milliarden', 1),
            ('en', 'between 2 million and 3 million', 'between 2000000 and 3000000', 0),
        ])
    def test_equal_number_values_are_not_counted_however_they_are_written(self):
        self.assert_number_values([
            ('en', '1,000', '1000', 0),
            ('de', '1.000', '1000', 0),
            ('de', 'eintausend', '1000', 0),
            ('de', 'der dritte', 'der 3.', 0),
            ('de', 'einen Hund', '1 Hund', 0),
            ('en', 'two thousand five hundred', '2500', 0),
            ('en', 'nineteen ninety four', '1994', 0),
            ('en', 'three point five', '3.5', 0),
            ('de', 'drei Komma fünf', '3,5', 0),
            ('en', 'two hundred and one', '201', 0),
            ('de', 'neunzehnhundertvierundneunzig', '1994', 0),
            ('de', 'einen Hund', 'Hund', 0),
            ('de', 'ein Hund', 'zwei Hunde', 1),
            ('de', 'ein Hund und 5 Katzen', 'Hund und 6 Katzen', 1),
            ('en', '1,000', '1', 1),
            ('en', '1,500', '1.5', 1),
            ('en', 'two thousand five hundred', '2600', 1),
            ('en', 'three point five', '3.6', 1),
        ])
    def test_a_number_written_another_way_is_no_wrong_name(self):
        for reference, hypothesis, expected in [
            ('Go to Station One', 'Go to Station 1', 0),
            ('Take Route Two Thousand', 'Take Route 2000', 0),
            ('Go to Station One', 'Go to Station 2', 1),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = dictionary_score.score_text(reference, hypothesis, 'en', ['Station One'])
                self.assertEqual((result['name_errors'], result['meaning_changing_errors']), (expected, expected))

    def test_every_form_of_kein_and_keinesfalls_is_a_german_negation(self):
        for reference, hypothesis in [
            ('Ich habe keins', 'Ich habe eins'),
            ('Das mache ich keinesfalls', 'Das mache ich'),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                result = dictionary_score.score_text(reference, hypothesis, 'de')
                self.assertEqual((result['negation_errors'], result['meaning_changing_errors']), (1, 1))
    def test_and_joins_a_number_only_where_number_words_allow_it(self):
        self.assert_number_values([
            ('en', 'between one hundred and two hundred people', 'between 100 and 200 people', 0),
            ('en', 'between five hundred and one thousand', 'between 500 and 1000', 0),
            ('en', 'between 100 and 5', 'between 105', 2),
            ('en', 'between 100 and 5', 'between 100 and 5', 0),
            ('en', 'between two thousand and three thousand', 'between 2000 and 3000', 0),
            ('en', 'two thousand and five', '2005', 0),
            ('en', 'one hundred and twenty one', '121', 0),
            ('en', 'two hundred and twenty first', '221st', 0),
            ('en', 'three point twenty five', '3.25', 0),
        ])
    def test_years_from_twenty_ten_are_one_number(self):
        self.assert_number_values([
            ('en', 'in twenty ten', 'in 2010', 0),
            ('en', 'twenty nineteen', '2019', 0),
            ('en', 'twenty twenty one', '2021', 0),
            ('en', 'in twenty ten', 'in 2011', 1),
            ('en', 'May twelfth twenty twenty', 'May 12th 2020', 0),
        ])

    def test_halves_are_read_as_values(self):
        self.assert_number_values([
            ('en', 'two and a half hours', '2.5 hours', 0),
            ('en', 'two and a half million', '2500000', 0),
            ('de', 'anderthalb Stunden', '1,5 Stunden', 0),
            ('de', 'eineinhalb Stunden', '1,5 Stunden', 0),
            ('de', 'zweieinhalb Stunden', '2,5 Stunden', 0),
            ('en', 'two and a half hours', '2 hours', 1),
        ])

    def test_round_ordinals_match_their_figures(self):
        english = ['twentieth', 'thirtieth', 'fortieth', 'fiftieth', 'sixtieth', 'seventieth', 'eightieth',
                   'ninetieth', 'hundredth']
        german = ['zwanzigste', 'dreissigste', 'vierzigste', 'fünfzigste', 'sechzigste', 'siebzigste',
                  'achtzigste', 'neunzigste', 'hundertste']
        figures = [20, 30, 40, 50, 60, 70, 80, 90, 100]
        self.assert_number_values(
            [('en', f'the {word} birthday', f'the {number}th birthday', 0) for word, number in zip(english, figures)]
            + [('de', f'der {word} Geburtstag', f'der {number}. Geburtstag', 0) for word, number in zip(german, figures)]
            + [('en', 'the fortieth birthday', 'the 50th birthday', 1),
               ('en', 'the two hundredth time', 'the 200th time', 0)])

    def test_a_lost_or_added_minus_sign_changes_the_value(self):
        self.assert_number_values([
            ('en', 'minus five degrees', '5 degrees', 1),
            ('en', '-5 degrees', '5 degrees', 1),
            ('de', 'minus fünf Grad', 'fünf Grad', 1),
            ('en', 'minus five', '-5', 0),
            ('de', 'minus fünf Grad', '-5 Grad', 0),
            ('en', 'five minus two', '5-2', 0),
            ('en', 'pages 5-10', 'pages 5 10', 0),
        ])
    def test_a_bare_factor_followed_by_a_number_word_is_readable(self):
        self.assert_number_values([
            ('en', 'thousand twenty cats', '1020 cats', 0),
            ('en', 'hundred eighty', '180', 0),
        ])
    def test_an_ambiguous_and_takes_the_reading_that_agrees_with_the_other_side(self):
        self.assert_number_values([
            ('en', 'one hundred and twenty thousand', '120,000', 0),
            ('en', 'between five hundred and one thousand', 'between 500 and 1000', 0),
            ('en', 'between one hundred and two hundred people', 'between 100 and 200 people', 0),
            ('en', 'one hundred and twenty thousand', '130,000', 1),
            ('en', 'between five hundred and one thousand', 'between 500 and 2000', 1),
            ('en', 'between 100 and 5', 'between 100 and 5', 0),
            ('en', 'between 100 and 5', 'between 100 and 6', 1),
            ('en', '120,000', 'one hundred and twenty thousand', 0),
        ])

    def test_numbers_pair_only_where_the_words_align(self):
        self.assert_number_values([
            ('en', 'We need 2 tablets today and 3 tomorrow', 'We need tablets today and 2 tomorrow', 2),
            ('en', 'We need 2 tablets today and 3 tomorrow', 'We need 2 pills today and 4 tomorrow', 1),
            ('en', 'We need two tablets today and three tomorrow', 'We need 2 tablets today and 3 tomorrow', 0),
            ('de', 'Nimm 2 Tabletten heute und 3 morgen', 'Nimm Tabletten heute und 2 morgen', 2),
            ('en', 'on the fifth of july', 'on july 5th', 0),
            ('en', 'today two hundred and one today 201 from here', 'today 201 today two hundred and one from here', 0),
            ('de', '3,5 heute 5 heute 5 und 500', 'drei Komma fünf heute 5 heute fünf und 500', 0),
        ])

    def test_many_ambiguous_connectors_are_read_without_trying_every_combination(self):
        clauses = 40
        spelled = 'one hundred and twenty thousand people ' * clauses
        with mock.patch.object(meaning, '_phrases', wraps=meaning._phrases) as phrase:
            self.assert_number_values([
                ('en', spelled, spelled, 0),
                ('en', spelled, '120,000 people ' * clauses, 0),
                ('en', spelled, '100 and 20000 people ' * clauses, 0),
                ('en', spelled, '120,000 people ' * (clauses - 1) + '130,000 people', 1),
            ])
        self.assertLess(phrase.call_count, 100 * clauses)

    def test_a_standalone_half_is_a_value(self):
        self.assert_number_values([
            ('en', 'It costs half a million', 'It costs a million', 1),
            ('en', 'It costs half a million', 'It costs 500000', 0),
            ('en', 'It costs half a million', 'It costs 0.5 million', 0),
            ('en', 'half an hour', '0.5 hours', 0),
            ('en', 'half an hour', 'an hour', 1),
            ('en', 'one half', '0.5', 0),
            ('en', 'one million and a half', '1500000', 0),
            ('en', 'half past three', 'half past 3', 0),
            ('en', 'the second half', 'the 2nd half', 0),
            ('en', 'at half-time', 'at halftime', 1),
            ('de', 'Warte eine halbe Stunde', 'Warte eine Stunde', 1),
            ('de', 'Warte eine halbe Stunde', 'Warte 0,5 Stunden', 0),
            ('de', 'eine halbe Million', '500000', 0),
            ('de', 'zwei und eine halbe Stunde', '2,5 Stunden', 0),
            ('de', '1,5 und 500.000 Leute', 'anderthalb und eine halbe Million Leute', 0),
            ('de', 'zwei und eine Stunde', '2 und eine Stunde', 0),
            ('de', 'um halb drei', 'um halb 3', 0),
        ])

    def test_a_dash_before_a_spaced_number_takes_the_reading_that_agrees(self):
        self.assert_number_values([
            ('en', 'minus five degrees', '- 5 degrees', 0),
            ('de', 'minus fünf Grad', '- 5 Grad', 0),
            ('en', '- 5 degrees', '-5 degrees', 0),
            ('en', 'minus five degrees', '- 6 degrees', 1),
            ('en', 'We left - 5 people stayed', 'We left, five people stayed', 0),
            ('en', 'five minus two', '5 - 2', 0),
            ('en', 'pages 5 - 10', 'pages 5 10', 0),
        ])


class FillerTests(unittest.TestCase):
    def test_the_scorer_still_keeps_fillers(self):
        self.assertEqual(dictionary_score.transcript_words('twenty um five', 'en'), ['20', 'um', '5'])


if __name__ == '__main__':
    unittest.main()
