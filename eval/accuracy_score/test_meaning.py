import hashlib
import json
import random
import unittest
from unittest import mock

from accuracy_score import meaning, score

FORMS = {
    'en': [
        (['five', '5'], ['six', '6']),
        (['twenty one', 'twenty-one', '21'], ['twenty two', '22']),
        (['one hundred and twenty', '120'], ['one hundred and thirty', '130']),
        (['one hundred and twenty thousand', '120,000', '120000'], ['one hundred and thirty thousand', '130,000']),
        (['two thousand five hundred', '2,500', '2500'], ['two thousand six hundred', '2600']),
        (['two million', '2 million', '2000000'], ['three million', '3 million', '3000000']),
        (['three point five', '3.5', 'three and a half'], ['three point six', '3.6']),
        (['half a million', '0.5 million', '500000'], ['a million', '1000000']),
        (['nineteen ninety four', '1994'], ['nineteen ninety five', '1995']),
        (['twenty nineteen', '2019'], ['twenty eighteen', '2018']),
        (['nine twenty am', '9.20 am', '9:20 am'], ['nine thirty am', '9.30 am', '10.20 am']),
        (['five to ten', '5 to 10', '5-10', '5 - 10'], ['five to eleven', '5 to 11', '5-11']),
        (['between one hundred and two hundred', 'between 100 and 200'],
         ['between one hundred and three hundred', 'between 100 and 300']),
        (['twelfth', '12th'], ['thirteenth', '13th']),
        (['fortieth', '40th'], ['fiftieth', '50th']),
        (['four pounds eighty', '4 pounds 80', '£4.80', '4.80 pounds'], ['four pounds ninety', '£4.90']),
        (['£5 million', 'five million pounds', '5 million pounds'], ['£6 million', 'six million pounds']),
        (['four pounds and eighty pence', '4 pounds 80 pence', '£4.80'], ['four pounds and ninety pence', '£4.90']),
        (['three quarters', '3/4'], ['one quarter', '1/4']),
        (['two and a quarter', '2.25'], ['three and a quarter', '3.25']),
        (['one point oh five', '1.05'], ['one point oh six', '1.06']),
        (['nineteen oh five', '1905'], ['nineteen oh six', '1906']),
        (['twice', 'two times', '2 times'], ['three times', 'thrice', '3 times']),
        (['minus five', '-5', '- 5'], ['minus six', '-6']),
        (['minus seven', '-7'], ['seven', '7']),
    ],
    'de': [
        (['fünf', '5'], ['sechs', '6']),
        (['einundzwanzig', '21'], ['zweiundzwanzig', '22']),
        (['hundertzwanzig', 'einhundertzwanzig', '120'], ['hundertdreissig', '130']),
        (['hundertzwanzigtausend', '120.000', '120000'], ['hundertdreissigtausend', '130.000']),
        (['zweitausendeins', '2001'], ['zweitausendzwei', '2002']),
        (['zweitausendfünfhundert', '2.500', '2500'], ['zweitausendsechshundert', '2600']),
        (['zwei Millionen', '2 Millionen', '2000000'], ['drei Millionen', '3000000']),
        (['drei Komma fünf', '3,5', 'dreieinhalb'], ['drei Komma sechs', '3,6']),
        (['anderthalb', 'eineinhalb', '1,5'], ['zweieinhalb', '2,5']),
        (['neunzehnhundertvierundneunzig', '1994'], ['neunzehnhundertfünfundneunzig', '1995']),
        (['vierzehn Uhr fünfunddreissig', '14.35 Uhr', '14:35 Uhr'],
         ['vierzehn Uhr sechsunddreissig', '14.36 Uhr', '15.35 Uhr']),
        (['fünf bis zehn', '5 bis 10'], ['fünf bis elf', '5 bis 11']),
        (['zwischen hundert und zweihundert', 'zwischen 100 und 200'],
         ['zwischen hundert und dreihundert', 'zwischen 100 und 300']),
        (['zwölfte', '12.'], ['dreizehnte', '13.']),
        (['vierzigste', '40.'], ['fünfzigste', '50.']),
        (['vier Euro achtzig', '4 Euro 80', '€4,80', '4,80 Euro'], ['vier Euro neunzig', '€4,90']),
        (['€5 Millionen', 'fünf Millionen Euro', '5 Millionen €'], ['€6 Millionen', 'sechs Millionen Euro']),
        (['vier Euro und achtzig Cent', '4 Euro 80 Cent', '4,80 €'], ['vier Euro und neunzig Cent', '4,90 €']),
        (['drei Viertel', 'dreiviertel', '3/4'], ['ein Viertel', '1/4']),
        (['zwei Komma null fünf', '2,05'], ['zwei Komma null sechs', '2,06']),
        (['zweimal', 'zwei mal', '2 mal'], ['dreimal', 'drei mal', '3 mal']),
        (['minus fünf', '-5', '- 5'], ['minus sechs', '-6']),
        (['minus sieben', '-7'], ['sieben', '7']),
    ],
}
FILLERS = {'en': 'we measured yesterday people went slowly around green tables while birds sang'.split(),
           'de': 'wir messen gestern leute gehen langsam draussen tische vögel singen gerne'.split()}
BESIDE = {
    'en': [('names', 'Aster', 'Birch'), ('names', 'Aster', ''), ('negations', 'not', ''),
           ('negations', '', 'not'), ('negations', 'never', 'not')],
    'de': [('names', 'Aster', 'Birch'), ('names', 'Aster', ''), ('negations', 'nicht', ''),
           ('negations', '', 'nicht'), ('negations', 'nie', 'nicht')],
}
CURRENCY_SWAPS = {
    'en': [(['four euros eighty', '4 euros 80', '€4.80', '4.80 euros'],
            ['four pounds eighty', '4 pounds 80', '£4.80', '4.80 pounds'])],
    'de': [(['vier Euro achtzig', '4 Euro 80', '€4,80', '4,80 Euro'],
            ['vier Franken achtzig', '4 Franken 80', '4,80 Franken'])],
}
MARKS = (',', '.', ';', '!', ' –')
CROSSED = {
    'en': {'numbers': [('five', '5')], 'names': [('Aster', 'Aster')], 'negations': [('not', 'not'), ('never', 'never')]},
    'de': {'numbers': [('fünf', '5')], 'names': [('Aster', 'Aster')], 'negations': [('nicht', 'nicht'), ('nie', 'nie')]},
}
DICTIONARY = ['Aster', 'euros']
WORD_FIELDS = ('errors', 'words', 'listed_errors', 'number_format_errors', 'other_errors', 'dictionary_insertions',
               'dictionary_substitutions', 'strict_listed_errors', 'strict_dictionary_insertions',
               'strict_dictionary_substitutions', 'alignment')


def sentences(seed, language, count, *, changed=False, reworded=False, beside=False, swapped=False):
    source = random.Random(f'{seed} {language}')
    for index in range(count):
        forms = [source.choice(FORMS[language]) for _ in range(source.randint(1, 4))]
        forms[0] = FORMS[language][index % len(FORMS[language])]
        source.shuffle(forms)
        target = source.randrange(len(forms))
        reference, hypothesis, kind = [], [], None
        for position, (spellings, others) in enumerate(forms):
            for word in source.sample(FILLERS[language], source.randint(1, 3)):
                reference.append(word)
                hypothesis.append('zebra' if reworded and source.random() < 0.25 else word)
            reference.append(source.choice(spellings))
            hypothesis.append(source.choice(others if changed and position == target else spellings))
            if beside and position == target:
                kind, before, after = source.choice(BESIDE[language])
                where = source.choice((len(reference), len(reference) - 1))
                reference.insert(where, before)
                hypothesis.insert(where, after)
        if swapped:
            before, after = source.choice(CURRENCY_SWAPS[language])
            reference += [FILLERS[language][0], source.choice(before)]
            hypothesis += [FILLERS[language][0], source.choice(after)]
            kind = 'names'
        yield (' '.join([*reference, 'home']), ' '.join([*hypothesis, 'home']), kind)


def neighbours(seed, language, count, *, changed=False, reworded=False):
    source = random.Random(f'{seed} neighbours {language}')
    signed = [form for form in FORMS[language] if form[0][0].startswith('minus')]
    for index in range(count):
        forms = [source.choice(FORMS[language]) for _ in range(source.randint(2, 4))]
        forms[index % 2] = FORMS[language][index % len(FORMS[language])]
        target = source.randrange(len(forms))
        reference, hypothesis = [], []
        for position, (spellings, others) in enumerate(forms):
            if position:
                gap = source.choice(('mark', 'word', 'mark and word', 'none'))
                if gap == 'none' and forms[position] in signed:
                    gap = 'mark'
                if 'mark' in gap:
                    mark = source.choice(MARKS)
                    reference[-1] += mark
                    hypothesis[-1] += mark
                if 'word' in gap:
                    word = source.choice(FILLERS[language])
                    reference.append(word)
                    if not reworded or forms[position] in signed:
                        hypothesis.append(word)
                    else:
                        hypothesis += source.choice(([word], ['zebra'], []))
            reference.append(source.choice(spellings))
            hypothesis.append(source.choice(others if changed and position == target else spellings))
        yield ' '.join(reference), ' '.join(hypothesis), None


def crossings(language):
    for kind, before in CROSSED[language].items():
        for other, after in CROSSED[language].items():
            for lost, _ in before:
                for _, added in after:
                    if kind != other:
                        for frame in ('{}', 'home {}', '{} home', 'home {} green'):
                            yield frame.format(lost), frame.format(added), {kind, other}


class MeaningInvariantTests(unittest.TestCase):
    def counts(self, reference, hypothesis, language):
        result = score.score_text(reference, hypothesis, language, DICTIONARY)
        return (result['number_value_errors'], result['name_errors'], result['negation_errors'],
                result['meaning_changing_errors'])

    def assert_counts(self, *, count=200, changed=False, cases=sentences, **options):
        for language in FORMS:
            for reference, hypothesis, kind in cases(184, language, count, changed=changed, **options):
                counts = self.counts(reference, hypothesis, language)
                expected = (int(changed), int(kind == 'names'), int(kind == 'negations'), changed + bool(kind))
                if counts != expected:
                    with self.subTest(reference=reference, hypothesis=hypothesis):
                        self.assertEqual(counts, expected)

    def test_respelling_numbers_changes_no_meaning_count(self):
        self.assert_counts()
        self.assert_counts(reworded=True)

    def test_one_changed_value_counts_once_whatever_other_numbers_the_sentence_holds(self):
        self.assert_counts(changed=True)
        self.assert_counts(changed=True, reworded=True)

    def test_neighbouring_numbers_keep_their_values_at_edges_marks_and_lost_words(self):
        for changed in (False, True):
            for reworded in (False, True):
                self.assert_counts(cases=neighbours, changed=changed, reworded=reworded)

    def test_an_edit_that_crosses_kinds_counts_under_each_kind_and_once_in_the_total(self):
        for language in CROSSED:
            for reference, hypothesis, kinds in crossings(language):
                with self.subTest(reference=reference, hypothesis=hypothesis):
                    self.assertEqual(self.counts(reference, hypothesis, language),
                                     (*(int(kind in kinds) for kind in ('numbers', 'names', 'negations')), 1))

    def test_a_word_lost_between_two_numbers_changes_no_value_unless_they_were_written_as_one(self):
        for language, reference, hypothesis, expected in [
            ('en', 'twenty apples five pears', 'twenty five pears', 0),
            ('en', 'twenty apples five pears', '20 5 pears', 0),
            ('en', 'twenty apples five pears', '25 pears', 2),
            ('de', 'hundert Birnen zwanzig Äpfel', 'hundert zwanzig Äpfel', 0),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                self.assertEqual(self.counts(reference, hypothesis, language)[0], expected)

    def test_any_run_of_number_words_and_marks_equals_itself(self):
        source = random.Random(184)
        for language, forms in FORMS.items():
            words = sorted({word for spellings, _ in forms for spelling in spellings for word in spelling.split()})
            for _ in range(300):
                text = ' '.join(source.choices([*words, *MARKS, 'Aster', 'home'], k=8))
                with self.subTest(text=text):
                    self.assertEqual(self.counts(text, text, language), (0, 0, 0, 0))

    def test_a_listed_term_or_negation_beside_a_number_phrase_still_counts(self):
        self.assert_counts(beside=True)
        self.assert_counts(beside=True, changed=True)
        self.assert_counts(beside=True, changed=True, reworded=True)

    def test_a_listed_currency_inside_a_price_still_counts(self):
        self.assert_counts(swapped=True)
        self.assert_counts(swapped=True, changed=True)

    def test_reviewed_examples(self):
        for reference, hypothesis, expected in [
            ('I paid 4 euros 80 today', 'I paid 4 pounds 80 today', (0, 1, 1)),
            ('In twenty twenty, five people came', 'In 2020, five people came', (0, 0, 0)),
            ('I counted twenty. Five were red', 'I counted 20. 5 were red', (0, 0, 0)),
            ('It cost £5 million', 'It cost five million pounds', (0, 0, 0)),
            ('Take 5 pills', 'Take Aster pills', (1, 1, 1)),
            ('We measured three point five yesterday five today and seven tomorrow',
             'We measured 3.5 overnight 5 today and 8 tomorrow', (1, 0, 1)),
        ]:
            with self.subTest(reference=reference):
                result = score.score_text(reference, hypothesis, 'en', DICTIONARY)
                self.assertEqual((result['number_value_errors'], result['name_errors'],
                                  result['meaning_changing_errors']), expected)


class WordCountTests(unittest.TestCase):
    def cases(self):
        for language, words in FILLERS.items():
            for changed, reworded, beside in ((False, True, False), (True, True, True)):
                yield from ((language, *case[:2]) for case in sentences(
                    7, language, 150, changed=changed, reworded=reworded, beside=beside))
            source = random.Random(f'plain {language}')
            for _ in range(150):
                reference = source.choices([*words, 'Aster', 'euros'], k=9)
                yield language, ' '.join(reference), ' '.join(
                    source.choice([word, word, word, 'zebra', 'Aster', '']) for word in reference)

    def word_level(self):
        return [{field: result[field] for field in WORD_FIELDS} for result in (
            score.score_text(reference, hypothesis, language, DICTIONARY)
            for language, reference, hypothesis in self.cases())]

    def test_word_counts_and_alignment_equal_those_from_before_the_meaning_counts(self):
        results = self.word_level()
        self.assertEqual({field: sum(result[field] for result in results) for field in WORD_FIELDS[:-1]}, PINNED_TOTALS)
        digest = hashlib.sha256(json.dumps(results, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        self.assertEqual(digest, PINNED_DIGEST)

    def test_word_counts_do_not_depend_on_the_meaning_stream(self):
        expected = self.word_level()
        with mock.patch.object(meaning, 'changes', return_value=meaning.Changes({0}, {1}, {2})) as changes:
            self.assertEqual(self.word_level(), expected)
        self.assertEqual(changes.call_count, len(expected))


class MeaningWorkTests(unittest.TestCase):
    def test_ambiguous_readings_share_one_stream_and_one_alignment(self):
        clause = 'one hundred and twenty thousand people walked home '
        for clauses in (5, 40):
            text = clause * clauses
            stream = meaning._stream(text, 'en', set(), True)
            self.assertLessEqual(len(stream), 2 * len(text.split()))
            self.assertLessEqual(sum(map(len, stream)), 2 * len(text.split()))
            with mock.patch.object(meaning, '_align', wraps=meaning._align) as align:
                score.score_text(text, '120,000 people walked home ' * clauses, 'en')
            self.assertEqual(align.call_count, 1)


PINNED_TOTALS = {
    'errors': 3672, 'words': 9329, 'listed_errors': 318,
    'number_format_errors': 714, 'other_errors': 2640, 'dictionary_insertions': 12,
    'dictionary_substitutions': 404, 'strict_listed_errors': 318, 'strict_dictionary_insertions': 12,
    'strict_dictionary_substitutions': 404,
}
PINNED_DIGEST = '0b73805b88bf4b632a6445f95033aa936fbd9d76d35684f071fe3494c1d68e58'


if __name__ == '__main__':
    unittest.main()
