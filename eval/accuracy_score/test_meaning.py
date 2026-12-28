import functools
import hashlib
import json
import random
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from accuracy_score import meaning, number_forms, score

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
MORE_FORMS = {
    'en': [
        (['two billion', '2 billion', '2 bn', '2000000000'], ['two million', '2 million', '3 billion']),
        (['one trillion', '1 trillion'], ['one billion', '1 billion']),
        (['two fifths', '2 fifths', '2/5'], ['two sixths', 'three fifths', '3/5']),
        (['one eighth', '1/8', '⅛'], ['one seventh', '1/7', '⅞']),
        (['two and a third', '2 1/3', '2⅓'], ['two and a quarter', '2¼']),
        (['half', '1/2', '½'], ['one quarter', '1/4', '¼']),
        (["ten o'clock", '10:00', "10 o'clock"], ["eleven o'clock", '11:00']),
        (['09:05 am', '9:05 am', '9.05 am', 'nine five am'], ['9:50 am', 'nine six am']),
        (['five dollars fifty', '$5.50', '5 dollars 50', 'five dollars and fifty cents'], ['five dollars sixty', '$5.60']),
        (['£4.05', '4 pounds 05', 'four pounds and five pence'], ['£4.06', '4 pounds 06']),
        (['minus five dollars', '-$5', '$-5'], ['five dollars', '$5', '-$6']),
        (['5mg', '5 mg'], ['6mg', '6 mg']),
        (['5%', 'five percent', '5 percent'], ['6%', 'six percent']),
        (['one half', '1/2', '0.5'], ['one third', '1/3', '⅓']),
    ],
    'de': [
        (['zwei Milliarden', '2 Milliarden', '2 Mrd.', '2 Mrd'], ['zwei Millionen', '2 Mio.', '3 Mrd.']),
        (['drei Millionen', '3 Mio.', '3 Mio', '3000000'], ['vier Millionen', '4 Mio.', '3 Mrd.']),
        (['ein Fünftel', '1/5'], ['ein Zehntel', '1/10', 'zwei Fünftel']),
        (['drei Achtel', 'dreiachtel', '3 Achtel', '3/8', '⅜'], ['fünf Achtel', '5/8', '⅝']),
        (['zweidrittel', 'zwei Drittel', '2/3', '⅔'], ['ein Drittel', '1/3', '⅓']),
        (['zehn Uhr', '10 Uhr', '10:00', '10:00 Uhr', '10.00 Uhr'], ['elf Uhr', '11:00']),
        (['neun Uhr fünf', '9 Uhr 05', '09:05 Uhr', '9.05 Uhr'], ['neun Uhr sechs', '9 Uhr 50', '9.06 Uhr']),
        (["10'000", '10.000', 'zehntausend', 'zehn tausend'], ["11'000", '11.000', 'elftausend']),
        (['fünf Franken fünfzig', '5 Franken 50', '5,50 Franken'], ['fünf Franken sechzig', '5,60 Franken']),
        (['2mal', 'zweimal', '2 mal'], ['3mal', 'dreimal']),
        (['4 Euro 05', '€4,05', 'vier Euro und fünf Cent'], ['4 Euro 06', '€4,06']),
        (['minus fünf Dollar', '-$5'], ['fünf Dollar', '$5', '-$6']),
        (['ein halb', 'eine halbe', '1/2', '½'], ['ein Viertel', '1/4', '¼']),
    ],
}
ALL_FORMS = {language: FORMS[language] + MORE_FORMS[language] for language in FORMS}
UNREADABLE = ('5k', '6k', '5000k', '0791234567', '791234567k', '007', 'B12', 'B6', 'A4', 'A12B', 'v2.1', 'v2.10', '1.10.2024',
              '1.1.2024', '1990s', '1980s', '90er', '3D', "5'10", '10²', 'm²', '192.168.0.1', '192.168.0.10', '4x4')
GLUED = {
    'en': {'negations': ('not', 'no', 'never', 'nor', 'none'), 'numbers': ('ten', 'five', 'twenty', 'half', 'million'),
           'names': ('Aster',)},
    'de': {'negations': ('nicht', 'nie', 'kein', 'ohne'), 'numbers': ('zehn', 'drei', 'zwanzig', 'halb', 'million'),
           'names': ('Aster',)},
}
ENDINGS = {'en': ('able', 'table', 'der', 'green'), 'de': ('haft', 'rad', 'ung', 'stand')}
MODIFIERS = {'en': ('half', 'quarter', 'minus'), 'de': ('halb', 'viertel', 'dreiviertel', 'minus')}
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
ABSORBING = {
    'en': [('four pounds eighty pence', 'pence', ('£4.80', 'four pounds eighty', '4 pounds 80 cents')),
           ('4 pounds and 80 pence', 'and', ('£4.80', '4 pounds 80 pence')),
           ('five dollars and fifty cents', 'cents', ('$5.50', 'five dollars fifty')),
           ('three point five', 'point', ('3.5',)), ('point five', 'point', ('0.5', 'half')),
           ('one hundred and five', 'and', ('105', 'one hundred five')),
           ('two million and five', 'and', ('2000005', '2 million five')),
           ('half a million', 'a', ('500000', '0.5 million')),
           ('two and a half', 'and', ('2.5', '2½')), ('two and a third', 'a', ('2 1/3', '2⅓')),
           ('nineteen oh five', 'oh', ('1905',)), ('one point oh five', 'oh', ('1.05', 'one point zero five'))],
    'de': [('4 Franken 80 Rappen', 'Rappen', ('4 Franken 80', '4.80 Franken')),
           ('vier Euro und achtzig Cent', 'Cent', ('€4,80', 'vier Euro achtzig')),
           ('vier Euro und achtzig Cent', 'und', ('€4,80', 'vier Euro achtzig Cent')),
           ('drei Komma fünf', 'Komma', ('3,5', 'dreieinhalb')), ('hundert und fünf', 'und', ('105', 'hundertfünf')),
           ('zwei und eine halbe', 'und', ('2,5', '2½'))],
}
LISTED_CURRENCIES = {
    'en': [('4 pounds 80', '4 euros 80', 'Pounds'), ('£4.80', '€4.80', 'pounds'), ('$4.80', '£4.80', 'Dollar'),
           ('four dollars eighty', 'four pounds eighty', 'dollars'), ('-$5', '-£5', 'Dollar')],
    'de': [('4 Franken 80 Rappen', '4 Euro 80 Rappen', 'Franken'), ('€4,80', '£4,80', 'Euro')],
}
ONES = [
    ('Cardinals and ordinals; an ordinal equals its cardinal', 'en', 'twenty one', '21', ('20',)),
    ('Cardinals and ordinals; an ordinal equals its cardinal', 'en', 'one hundred and one', '101', ('100',)),
    ('Cardinals and ordinals; an ordinal equals its cardinal', 'de', 'hundert eins', '101', ('100',)),
    ('Cardinals and ordinals; an ordinal equals its cardinal', 'de', 'ein hundert eins', '101', ('100',)),
    ('Large numbers, also digits with a multiplier word', 'en', 'one million one', '1000001', ('1 million',)),
    ('Large numbers, also digits with a multiplier word', 'de', 'eine Million eins', '1000001', ('1 Million',)),
    ('Decimals', 'en', 'one point one', '1.1', ('1', '0.1')), ('Decimals', 'de', 'eins Komma eins', '1,1', ('1', '0,1')),
    ('Decimals', 'en', 'one point oh one', '1.01', ('1', '1.0')), ('Decimals', 'de', 'ein Komma null eins', '1,01', ('1',)),
    ('Fractions with a one-word numerator', 'en', 'one and a half', '1 1/2', ('1/2', '1')),
    ('Fractions with a one-word numerator', 'en', 'one and one third', '1 1/3', ('1/3', '1')),
    ('Fractions with a one-word numerator', 'de', 'ein und ein halb', '1 1/2', ('1/2', '1')),
    ('Years', 'en', 'nineteen oh one', '1901', ('1900', '1902')), ('Years', 'en', 'twenty twenty one', '2021', ('2020',)),
    ('Years', 'de', 'zweitausend eins', '2001', ('2000',)),
    ('Times', 'en', 'twenty one times', '21 times', ('20 times',)), ('Times', 'de', 'hundert ein mal', '101 mal', ('100 mal',)),
    *(('Clock', 'en', f'{hour} oh one', f'{digits}:01', (f'{digits}:00', f'{digits}:02', f"{hour} o'clock", f'{digits} am'))
      for digits, hour in enumerate('one two three four five six seven eight nine ten eleven twelve'.split(), 1)),
    ('Clock', 'en', "one o'clock", '1:00', ("o'clock", '2:00')), ('Clock', 'en', 'one am', '1am', ('am', '2am')),
    ('Clock', 'en', 'one thirty one', '1:31', ('1:30',)),
    *(('Clock', 'de', f'{hour} Uhr eins', f'{digits}:01', (f'{digits}:00', f'{digits}:02', f'{hour} Uhr'))
      for digits, hour in enumerate('ein zwei drei vier fünf sechs sieben acht neun zehn elf zwölf'.split(), 1)),
    ('Prices in £, €, $ and Franken', 'en', 'one pound one', '1 pound 1', ('£1', '1 pound 2')),
    ('Prices in £, €, $ and Franken', 'en', 'one pound and one penny', '£1.01', ('£1', '£1.02')),
    ('Prices in £, €, $ and Franken', 'en', 'five dollars and one cent', '$5.01', ('$5',)),
    ('Prices in £, €, $ and Franken', 'en', 'one dollar', '$1', ('dollar', '$2')),
    ('Prices in £, €, $ and Franken', 'de', 'ein Euro eins', '1 Euro 1', ('€1', '1 Euro 2')),
    ('Prices in £, €, $ and Franken', 'de', 'ein Franken und ein Rappen', '1.01 Franken', ('1 Franken',)),
    ('Prices in £, €, $ and Franken', 'de', 'einen Euro', '€1', ('Euro', '€2')),
    ('Minus', 'en', 'minus one', '-1', ('1', '-2')), ('Minus', 'en', 'five minus one', '5 minus 1', ('5 minus', '5 minus 2')),
    ('Minus', 'de', 'minus eins', '-1', ('1', '-2')),
    ('Digits with a common unit', 'en', 'one mg', '1mg', ('mg', '2mg')), ('Digits with a common unit', 'en', 'one km', '1km', ('km',)),
    ('Digits with a common unit', 'en', 'one percent', '1%', ('percent', '2%')),
    ('Digits with a common unit', 'de', 'ein Prozent', '1%', ('Prozent',)),
]
ODD_DIGITS = {'en': "² ³ 10² m² ½ ٣ one five 7 100 1000 am green birds".split(),
              'de': "² ³ 10² m² ½ ٣ eins zwanzig 7 100 1000 Uhr Uhr Uhr tausend grün leute".split()}
DICTIONARY = ['Aster', 'euros']
WORD_FIELDS = ('errors', 'words', 'listed_errors', 'number_format_errors', 'other_errors', 'dictionary_insertions',
               'dictionary_substitutions', 'strict_listed_errors', 'strict_dictionary_insertions',
               'strict_dictionary_substitutions', 'alignment')


def sentences(seed, language, count, *, changed=False, reworded=False, beside=False, swapped=False, table=FORMS):
    source = random.Random(f'{seed} {language}')
    for index in range(count):
        forms = [source.choice(table[language]) for _ in range(source.randint(1, 4))]
        forms[0] = table[language][index % len(table[language])]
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


def neighbours(seed, language, count, *, changed=False, reworded=False, table=FORMS):
    source = random.Random(f'{seed} neighbours {language}')
    signed = [form for form in table[language] if form[0][0].startswith('minus')]
    for index in range(count):
        forms = [source.choice(table[language]) for _ in range(source.randint(2, 4))]
        forms[index % 2] = table[language][index % len(table[language])]
        target = source.randrange(len(forms))
        reference, hypothesis = [], []
        for position, (spellings, others) in enumerate(forms):
            if position:
                gap = source.choice(('mark', 'word', 'mark and word'))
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
                        hypothesis += source.choice(([word], ['zebra'], [] if 'mark' in gap else ['zebra']))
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
            for reference, hypothesis, kind in cases(184, language, count, changed=changed, table=ALL_FORMS, **options):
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

    def test_neighbouring_numbers_keep_their_values_at_edges_and_marks(self):
        for changed in (False, True):
            for reworded in (False, True):
                self.assert_counts(cases=neighbours, changed=changed, reworded=reworded)

    def test_an_edit_that_crosses_kinds_counts_under_each_kind_and_once_in_the_total(self):
        for language in CROSSED:
            for reference, hypothesis, kinds in crossings(language):
                with self.subTest(reference=reference, hypothesis=hypothesis):
                    self.assertEqual(self.counts(reference, hypothesis, language),
                                     (*(int(kind in kinds) for kind in ('numbers', 'names', 'negations')), 1))

    def test_only_what_one_side_shows_makes_a_second_reading(self):
        for language, reference, hypothesis, expected in [
            ('en', 'twenty apples five pears', 'twenty five pears', 2),
            ('en', 'twenty apples five pears', '25 pears', 2),
            ('en', 'twenty five', '20 5', 2),
            ('en', 'one hundred five', '100, 5', 2),
            ('en', 'one hundred and five', '100 and 5', 0),
            ('en', 'five pounds, fifty people', '£5.50 people', 2),
            ('en', '1/2 tablet', '1 2 tablet', 2),
            ('en', '3/4', '3, 4', 2),
            ('en', 'two and a half tablets', '2 1/2 tablets', 0),
            ('en', "at ten o'clock", 'at 10:30', 1),
            ('de', '5€-10€', '5 bis 10 Euro', 0),
            ('en', 'on 07 March', 'on 7 March', 1),
            ('en', 'point 10² home', 'point 102 home', 1),
            ('de', 'zweitausendzwanzig', '2000 20', 2),
            ('de', 'zweitausend zwanzig', '2020', 0),
            ('de', 'zweihundert fünfzig', '250', 0),
            ('de', 'Es waren hundert, zwanzig gingen', 'Es waren 100, dreissig gingen', 1),
            ('de', 'vier Euro ein Hund', '4 Euro 1 Hund', 0),
        ]:
            with self.subTest(reference=reference, hypothesis=hypothesis):
                self.assertEqual(self.counts(reference, hypothesis, language)[0], expected)

    def assert_both_ways(self, language, reference, hypothesis, expected):
        for before, after in ((reference, hypothesis), (hypothesis, reference)):
            with self.subTest(language=language, before=before, after=after):
                self.assertEqual(self.counts(before, after, language)[3], expected)

    def test_a_spelled_one_is_free_only_when_it_stands_alone(self):
        for language, words, plain in (('en', ('one',), 'green'), ('de', ('ein', 'eine', 'einen', 'einem', 'einer', 'eines'),
                                                                   'grün')):
            for word in words:
                for before, after in (('home', plain), ('2020', plain), ('home', '2020'), ('2020,', plain), ('seven.', plain),
                                      ('home', {'en': 'first', 'de': 'erste'}[language]),
                                      ({'en': 'second', 'de': 'zweite'}[language], plain)):
                    for frame in ('{} {{}} {} home', 'home {} {{}} {}'):
                        written = frame.format(before, after)
                        alone = ' '.join(written.format('').split())
                        with self.subTest(written=written):
                            self.assertEqual(self.counts(alone, alone, language)[3], 0)
                        self.assert_both_ways(language, written.format(word), alone, 0)
                        self.assert_both_ways(language, written.format(word), written.format('1'), 0)
                        self.assert_both_ways(language, written.format(word), written.format('3'), 1)

    def test_a_spelled_one_inside_a_longer_number_always_counts(self):
        for language, reference, hypothesis in [
            *(('en', f'{tens} one', tens) for tens in ENGLISH_TENS),
            ('en', 'one hundred one', 'one hundred'), ('en', 'one hundred and one', 'one hundred'),
            ('en', 'one hundred, one left', '100 left'), ('en', 'two thousand one', 'two thousand'),
            ('de', 'hundert eins', 'hundert'), ('de', 'hundert und eins', 'hundert'), ('de', 'zweitausend eins', '2000'),
            ('de', 'hunderteins', 'hundert'), *(('de', 'einund' + tens, tens) for tens in GERMAN_TENS),
        ]:
            self.assert_both_ways(language, f'we saw {reference} home', f'we saw {hypothesis} home', 1)

    def test_a_one_that_a_number_form_takes_in_always_counts(self):
        self.assertEqual({title for title, *_ in ONES}, {title for title, _ in number_forms.READ})
        for title, language, spelled, digits, changed in ONES:
            words = spelled.split()
            spoken = set()
            for index, word in enumerate(words):
                if word in ('one', 'ein', 'einen', 'eine', 'eins'):
                    same_value = words[index + 1:index + 2] in (['hundred'], ['hundert'], ['million'], ['Million'])
                    if not same_value:
                        spoken.add(' '.join(words[:index] + words[index + 1:]))
                    if 'Fractions' not in title:
                        spoken.add(' '.join([*words[:index], {'en': 'three', 'de': 'drei'}[language], *words[index + 1:]]))
            for frame in ('{}', 'home {} green', 'home, {}. home'):
                self.assert_both_ways(language, frame.format(spelled), frame.format(digits), 0)
                for other in sorted({*spoken, *changed}):
                    self.assert_both_ways(language, frame.format(spelled), frame.format(other), 1)

    def test_an_apostrophe_or_a_split_does_not_hide_a_negation(self):
        for written in ('do n’t', "do n't", 'donʼt', 'do nʼt', 'don’t', 'dont'):
            self.assert_both_ways('en', f'we {written} go', 'we do not go', 0)
            self.assert_both_ways('en', f'we {written} go', 'we do go', 1)

    def test_einmal_is_free_and_once_is_not(self):
        for reference, hypothesis, expected in [
            ('nimm es einmal täglich', 'nimm es täglich', 0), ('noch einmal', 'nochmal', 0), ('noch einmal', 'noch mal', 0),
            ('nicht einmal er', 'nicht mal er', 0), ('einmal täglich', '1 mal täglich', 0),
            ('einmal täglich', 'zweimal täglich', 1), ('einmal täglich', '3 mal täglich', 1),
        ]:
            self.assert_both_ways('de', reference, hypothesis, expected)
        self.assert_both_ways('en', 'we met once in May', 'we met in May', 1)
        self.assert_both_ways('en', 'we met once in May', 'we met twice in May', 1)

    def test_joining_or_splitting_words_never_hides_a_unit(self):
        for language, kinds in GLUED.items():
            for kind, units in kinds.items():
                for unit in units:
                    for ending in ENDINGS[language]:
                        for frame in ('we saw {} home', '{}'):
                            self.assert_both_ways(language, frame.format(f'{unit} {ending}'),
                                                  frame.format(unit + ending), 1)
            for first in ENDINGS[language]:
                self.assert_both_ways(language, f'we saw {first} berry', f'we saw {first}berry', 0)
        self.assert_both_ways('en', 'it is now here', 'it is nowhere', 1)
        self.assert_both_ways('de', 'das ist gar nicht gut', 'das ist garnicht gut', 0)

    def test_a_token_with_a_digit_the_reader_cannot_read_is_its_own_value(self):
        for language in FORMS:
            for before in UNREADABLE:
                for after in (*UNREADABLE, '5', '5000', '791234567', '7', '12', '2.1', '510', '10', '102', ''):
                    expected = (int(before != after),) * 2
                    counts = self.counts(f'we saw {before} home', f'we saw {after} home', language)
                    with self.subTest(before=before, after=after):
                        self.assertEqual((counts[0], counts[3]), expected)

    def test_a_price_followed_by_an_unreadable_token_keeps_both(self):
        for language in FORMS:
            for before in UNREADABLE:
                self.assert_both_ways(language, f'we paid 4 pounds {before} home', 'we paid 4 pounds home', 1)
                self.assertEqual(self.counts(f'£ {before} euros', f'£ {before} euros', language), (0, 0, 0, 0))

    def test_a_modifier_beside_a_number_belongs_to_it(self):
        for language, modifiers in MODIFIERS.items():
            for modifier in modifiers:
                for value in range(2, 13):
                    for number in (str(value), {'en': in_english, 'de': in_german}[language](value)):
                        self.assert_both_ways(language, f'we met at {modifier} {number} home', f'we met at {number} home', 1)
            for sign in '£€$¥':
                for minus in '-−–':
                    for number in ('5', '5.50', '.5'):
                        self.assert_both_ways(language, f'we saw {minus}{sign}{number} home', f'we saw {sign}{number} home', 1)
                        self.assert_both_ways(language, f'we saw {minus}{sign}{number} home',
                                              f'we saw {minus}{sign}{number} home', 0)

    def test_the_abbreviation_of_number_is_no_negation_but_its_loss_counts(self):
        for hypothesis, expected in (('We met number 5', 0), ('We met no. 5', 0), ('We met 5', 1)):
            with self.subTest(hypothesis=hypothesis):
                self.assertEqual(self.counts('We met No. 5', hypothesis, 'en')[2], expected)

    def test_any_run_of_number_words_and_marks_equals_itself(self):
        source = random.Random(184)
        for language, forms in ALL_FORMS.items():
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

    def test_a_listed_word_inside_a_number_stays_a_unit_of_its_own(self):
        for language, cases in ABSORBING.items():
            for written, word, others in cases:
                for frame in ('{}', 'home {} green', 'home, {}. 7'):
                    for other in others:
                        for before, after in ((written, other), (other, written)):
                            texts = frame.format(before), frame.format(after), language
                            for listed, expected in (((), 0), ((word,), 1), ((word.upper(),), 1)):
                                result = score.score_text(*texts, listed)
                                with self.subTest(texts=texts, listed=listed):
                                    self.assertEqual((result['number_value_errors'], result['name_errors'],
                                                      result['meaning_changing_errors']), (0, expected, expected))
        for language, cases in LISTED_CURRENCIES.items():
            for before, after, word in cases:
                for texts in ((before, after), (after, before)):
                    with self.subTest(texts=texts):
                        self.assertEqual(score.score_text(*texts, language, (word,))['name_errors'], 1)

    def test_an_unlisted_name_inside_a_number_stays_a_unit_of_its_own(self):
        for reference, hypothesis in (('It cost four pounds eighty Pence today', 'It cost four pounds eighty cents today'),
                                      ('It is Minus five today', 'It is -5 today'), ('We saw three Point five', 'We saw 3.5')):
            with self.subTest(reference=reference):
                self.assertEqual(self.counts(reference, hypothesis, 'en'), (0, 1, 0, 1))

    def test_every_form_the_help_names_goes_the_way_it_says(self):
        def count(language, before, after):
            return self.counts(f'we saw {before} home', f'we saw {after} home', language)[3]
        for _, groups in number_forms.READ:
            for language, forms in groups:
                for before in forms:
                    self.assertGreater(count(language, before, ''), 0, before)
                    self.assertGreater(count(language, before, '77'), 0, before)
                    for after in forms:
                        self.assertEqual(count(language, before, after), 0, (before, after))
        listed = [entry for entry in number_forms.COUNTED if len(entry) > 3]
        for _, language, pairs, term in listed:
            for before, after in pairs:
                self.assertEqual(score.score_text(before, after, language, (term,))['meaning_changing_errors'], 1)
        counted = [*(entry for entry in number_forms.COUNTED if entry not in listed), *(entry[:3] for entry in number_forms.BOTH)]
        missed = [*number_forms.MISSED, *((*entry[:2], entry[3]) for entry in number_forms.BOTH)]
        for entries, wanted in ((counted, True), (missed, False)):
            for title, language, pairs in entries:
                for before, after in pairs:
                    for texts in ((before, after), (after, before)):
                        with self.subTest(title=title, texts=texts):
                            self.assertEqual(count(language, *texts) > 0, wanted)

    def test_the_scorer_says_which_number_forms_it_reads(self):
        result = subprocess.run([sys.executable, str(Path(score.__file__)), 'numbers'], capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (0, number_forms.text() + '\n'))
        for arguments in (['--help'], ['verdict', '--help']):
            result = subprocess.run([sys.executable, str(Path(score.__file__)), *arguments], capture_output=True, text=True)
            self.assertIn('score.py numbers', ' '.join(result.stdout.split()))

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


ENGLISH_SMALL = ('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen '
                 'seventeen eighteen nineteen').split()
ENGLISH_TENS = 'twenty thirty forty fifty sixty seventy eighty ninety'.split()
GERMAN_SMALL = ('null ein zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn '
                'siebzehn achtzehn neunzehn').split()
GERMAN_TENS = 'zwanzig dreissig vierzig fünfzig sechzig siebzig achtzig neunzig'.split()


def in_english(value):
    if value < 20:
        return ENGLISH_SMALL[value]
    if value < 100:
        return ENGLISH_TENS[value // 10 - 2] + (' ' + ENGLISH_SMALL[value % 10] if value % 10 else '')
    if value < 1000:
        return ENGLISH_SMALL[value // 100] + ' hundred' + (' and ' + in_english(value % 100) if value % 100 else '')
    rest = value % 1000
    return in_english(value // 1000) + ' thousand' + (
        (' and ' if rest < 100 else ' ') + in_english(rest) if rest else '')


def german_compound(value):
    if value < 20:
        return GERMAN_SMALL[value]
    if value < 100:
        return (GERMAN_SMALL[value % 10] + 'und' if value % 10 else '') + GERMAN_TENS[value // 10 - 2]
    size, name = (100, 'hundert') if value < 1000 else (1000, 'tausend')
    return german_compound(value // size) + name + (german_compound(value % size) if value % size else '')


def in_german(value):
    return german_compound(value) + ('s' if value % 100 == 1 else '')


class ReferenceWithoutLowerCaseTests(unittest.TestCase):
    def test_a_reference_written_wholly_in_capitals_gives_no_name_evidence(self):
        found = meaning.changes('THE BLUE CAT SAT ON THE MAT', 'the blue bat sat on the mat', 'en', set())
        self.assertEqual(set(), found.names)

    def test_numbers_negations_and_listed_terms_still_count_in_it(self):
        found = meaning.changes('DO NOT SEND SEVEN CATS TO SAXBY', 'do send six cats to sax bee', 'en', {'saxby'})
        self.assertEqual((1, 1, 1), tuple(len(rows) for rows in found))


class ValueOracleTests(unittest.TestCase):
    RENDERERS = {'en': in_english, 'de': in_german}
    CARRIERS = {'en': 'we saw {} birds today', 'de': 'wir sahen {} vögel heute'}
    DECIMALS = {
        'en': {'0.5': ('zero point five', 'point five', '0.5', '1/2'), '1.5': ('one point five', '1.5', '1 1/2'),
               '0.05': ('zero point zero five', 'point oh five', '0.05'), '5': ('five', '5'), '50': ('fifty', '50'),
               '15': ('fifteen', '15'), '0.75': ('zero point seven five', 'three quarters', '3/4'), '1': ('one', '1')},
        'de': {'0.5': ('null Komma fünf', '0,5', '1/2'), '1.5': ('eins Komma fünf', 'anderthalb', '1,5', '1 1/2'),
               '0.05': ('null Komma null fünf', '0,05'), '5': ('fünf', '5'), '50': ('fünfzig', '50'),
               '15': ('fünfzehn', '15'), '0.75': ('null Komma sieben fünf', 'drei Viertel', '3/4'), '1': ('eins', '1')},
    }

    def assert_values(self, language, pairs):
        carrier, wrong = self.CARRIERS[language], []
        with mock.patch.object(meaning, '_stream', functools.lru_cache(maxsize=None)(meaning._stream)):
            for reference, hypothesis, same in pairs:
                changes = meaning.changes(carrier.format(reference), carrier.format(hypothesis), language, frozenset())
                if len(changes.numbers) != (not same):
                    wrong.append((reference, hypothesis, len(changes.numbers)))
        self.assertEqual(wrong[:10], [], f'{len(wrong)} wrong')

    def written(self, language, value):
        return self.RENDERERS[language](value), str(value)

    def test_every_pair_of_small_values(self):
        for language in self.RENDERERS:
            forms = {value: self.written(language, value) for value in range(132)}
            self.assert_values(language, ((reference, hypothesis, before == after)
                                          for before in forms for after in forms
                                          for reference in forms[before] for hypothesis in forms[after]))

    def test_sampled_pairs_up_to_a_million(self):
        source = random.Random(184)
        for language in self.RENDERERS:
            pairs = []
            for _ in range(500):
                before = source.choice((source.randrange(10**6), source.randrange(3000)))
                after = source.choice((before, before + 1, before // 10, before // 100 * 100, before // 1000 * 1000,
                                       source.randrange(10**6)))
                pairs += [(reference, hypothesis, before == after) for reference in self.written(language, before)
                          for hypothesis in self.written(language, after)]
            self.assert_values(language, pairs)

    def test_several_values_in_one_sentence_count_one_error_for_each_changed_value(self):
        source = random.Random(184)
        for language in self.RENDERERS:
            words, connector = FILLERS[language], {'en': 'and', 'de': 'und'}[language]
            for _ in range(600):
                before = [source.choice((source.randrange(132), source.randrange(10**6)))
                          for _ in range(source.randint(2, 4))]
                after = [source.choice((value, value, value + 1, value // 10, source.randrange(200))) for value in before]
                word = source.choice(words)
                gap = source.choice((', ', '. ', f' {word} ', f' {word} {connector} '))
                reference, hypothesis = (gap.join(source.choice(self.written(language, value)) for value in values)
                                         for values in (before, after))
                with self.subTest(reference=reference, hypothesis=hypothesis):
                    changes = meaning.changes(reference, hypothesis, language, frozenset())
                    self.assertEqual(len(changes.numbers), sum(a != b for a, b in zip(before, after)))

    def test_every_pair_of_decimals(self):
        for language, forms in self.DECIMALS.items():
            self.assert_values(language, [(reference, hypothesis, before == after)
                                          for before in forms for after in forms
                                          for reference in forms[before] for hypothesis in forms[after]])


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

    def test_word_counts_of_odd_digits_equal_those_from_before_the_meaning_counts(self):
        results = []
        for language, words in ODD_DIGITS.items():
            source = random.Random(f'odd {language}')
            for _ in range(1500):
                reference = source.choices(words, k=source.randint(1, 6))
                hypothesis = [source.choice([word, word, source.choice(words)]) for word in reference]
                result = score.score_text(' '.join(reference), ' '.join(hypothesis), language, DICTIONARY)
                results.append({field: result[field] for field in WORD_FIELDS})
        digest = hashlib.sha256(json.dumps(results, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        self.assertEqual(digest, PINNED_ODD_DIGEST)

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
PINNED_ODD_DIGEST = '0738b8b34a4195c610a97efc651b4812b65deeeffc6655346c79f5751e545fd8'
PINNED_DIGEST = '0b73805b88bf4b632a6445f95033aa936fbd9d76d35684f071fe3494c1d68e58'


if __name__ == '__main__':
    unittest.main()
