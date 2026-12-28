READ = (
    ('Cardinals and ordinals; an ordinal equals its cardinal', (
        ('en', ('one hundred and twenty one', '121', '121st', 'one hundred and twenty first')),
        ('en', ('1,000', "1'000", 'one thousand', 'thousandth', '1000th')),
        ('de', ('hunderteinundzwanzig', '121', '121.')), ('de', ('zweitausend zwanzig', '2.020', '2020')),
        ('de', ('tausendste', '1.000', '1000.')), ('de', ('hunderttausendste', '100000.')),
    )),
    ('Large numbers, also digits with a multiplier word', (
        ('en', ('2 million 500 thousand', '2.5 million', '2500000')), ('en', ('two billion', '2 bn')),
        ('en', ('one trillion', '1 trillion')), ('en', ('millionth', '1000000th')),
        ('de', ('zwei Millionen', '2 Mio.')), ('de', ('zwei Milliarden', '2 Mrd.')), ('de', ('eine Billion', '1 Billion')),
        ('de', ('millionste', '1000000.')),
    )),
    ('Decimals', (
        ('en', ('three point five', '3.5')), ('en', ('point five', 'zero point five', '.5')),
        ('de', ('null Komma fünf', '0,5')),
    )),
    ('Fractions with a one-word numerator', (
        ('en', ('half', '1/2', '½', '0.5')), ('en', ('three quarters', '3/4', '¾')), ('en', ('two fifths', '2/5')),
        ('en', ('one fifth', '1/5')), ('en', ('two and a half', '2 1/2', '2½')), ('en', ('two and a third', '2 1/3')),
        ('de', ('halb', '1/2')), ('de', ('dreiviertel', 'drei Viertel', '3/4')), ('de', ('zweifünftel', '2/5')),
        ('de', ('ein Fünftel', '1/5')), ('de', ('zweieinhalb', 'zweiundeinhalb', '2,5')), ('de', ('anderthalb', '1,5')),
    )),
    ('Years', (
        ('en', ('nineteen ninety four', '1994')), ('en', ('nineteen oh five', '1905')),
        ('de', ('neunzehnhundertvierundneunzig', '1994')),
    )),
    ('Times', (
        ('en', ('twice', 'two times')), ('en', ('thrice', '3 times')), ('de', ('zweimal', '2mal', '2 mal')),
    )),
    ('Clock', (
        ('en', ('nine twenty am', '9:20 am', '09:20am')), ('en', ('nine oh five', '09:05')),
        ('en', ("ten o'clock", '10:00')), ('de', ('vierzehn Uhr fünfunddreissig', '14:35 Uhr', '14.35 Uhr')),
        ('de', ('neun Uhr fünf', '9 Uhr 05', '09:05')), ('de', ('zehn Uhr', '10:00')),
    )),
    ('Prices in £, €, $ and Franken', (
        ('en', ('four pounds eighty', 'four pounds and eighty pence', '£4.80')),
        ('en', ('five dollars fifty', '$5.50')), ('en', ('five million pounds', '£5 million')),
        ('de', ('4 Euro 05', '€4,05')), ('de', ('vier Franken achtzig', '4 Franken 80 Rappen', '4.80 Franken')),
    )),
    ('Minus', (
        ('en', ('minus five', '-5', '- 5')), ('en', ('minus five dollars', '-$5', '$-5')),
    )),
    ('Digits with a common unit', (
        ('en', ('5mg', '5 mg', 'five mg')), ('en', ('9am', 'nine am')), ('en', ('5%', 'five percent')),
    )),
)

RULES = (
    'Where the reader is unsure, it counts. A form not named here is not read.',
    'Any other token with a digit is its own value: "5k", "0791234567", "B12", "1.10.2024". Lost or different, it counts.',
    'Units that may be glued to their digits: km, kmh, cm, mm, kg, g, mg, µg, mcg, l, ml, cl, dl, h, min, am, pm, uhr, '
    'mal, kwh, kw, gb, mb, tb, hz, mhz, ghz; in German also m, Mio, Mrd.',
    'Digits neither split nor fuse with a neighbour, except in the forms above.',
    'A spelled number is the longest its own side supports. A second reading exists only where that side shows one: '
    'a mark, "and" after hundred and up, "minus" after a number, a spaced dash.',
    'half / halb, quarter / Viertel, dreiviertel before another number are a number of their own.',
    '"one", "ein" (eine, einen, einem, einer, eines) standing alone, and "einmal", cost nothing when lost, added or '
    'swapped with 1; "einmal" may also become "mal". A "one" or "ein" that a number form takes in is never '
    'optional: beside a spelled number, joined to a larger one by "and", after "minus" or half, around "oh", before '
    '"Uhr", "o\'clock", a currency or a unit, after an English currency. Digits or an ordinal beside it do not take it in. "once" and "eins" are never optional.',
    'A currency is compared as a word of its own. So is a Listed term or name that a number takes in without its '
    'value ("Rappen", "and", "point", "minus"). A Listed term that is itself a number word is compared by value. '
    'So a capitalised "Minus" mid-sentence that becomes "-5" counts as a lost name.',
    'Words are joined or split freely only if none is a negation, a number or a Listed term.',
    '"No. 5" equals "number 5"; its loss counts as a negation. "garnicht" equals "gar nicht".',
)

COUNTED = (
    ('Codes', 'en', (('5k', '5000'), ('five five five', '555'), ('nine eleven', '911'), ('10 000', '10000'),
                     ('A4', 'A 4'), ('5m', '5 m'), ('07 March', '7 March'))),
    ('Clock and dates', 'en', (('half past three', '3:30'), ('twenty thirty', '20:30'), ('ten pm', '22:00'),
                               ('on 3/4', 'on April 3'))),
    ('Clock and dates', 'de', (('halb drei', '2:30'), ('zehn Uhr null fünf', '10:05'),
                               ('am 3.5.2024', 'am 3. Mai 2024'))),
    ('One changed time counts 2 when hour and minute differ', 'en', (('9:20', '8:40'),)),
    ('Number splits', 'en', (('two to three hundred', '200 to 300'), ('two thousand 500', '2500'),
                             ('three sixty five', '365'), ('five hundred twenty and six', '526'))),
    ('Number splits', 'de', (('zwanzig fünfundzwanzig', '2025'), ('dreiundzwanzig', '3 und 20'))),
    ('Fractions', 'en', (('a third', '1/3'), ('two and three quarters', '2 3/4'), ('three halves', '3/2'))),
    ('Prices', 'en', (('five pounds five', '£5.05'), ('£4 and 80 pence', '£4.80'), ('eighty pence', '£0.80'),
                      ('£4.80', 'four eighty'), ('£5m', '£5 million'))),
    ('Joined or split units', 'en', (('half time', 'halftime'), ('twenty one', 'twentyone'), ('no where', 'nowhere'),
                                     ('no one', 'nobody'), ('Black Berry', 'Blackberry'))),
    ('Joined or split units', 'de', (('drei Rad', 'Dreirad'),)),
    ('"ein" lost beside an unrelated number', 'de', (('einen zwei Meter langen', 'zwei Meter langen'),)),
    ('With "minus" as a Listed term', 'en', (('- 5', 'minus 5'),), 'minus'),
)

MISSED = (
    ('A unit, currency or direction; still a word error', 'en', (('5 mg', '5 g'), ('£5', '$5'))),
    ('A unit, currency or direction; still a word error', 'de', (('5 vor 12', '5 nach 12'),)),
    ('Words for a number', 'en', (('hundreds', 'thousands'), ('double', 'triple'), ('5th floor', '5 floor'),
                                  ('twice', 'two'), ('once', 'one'))),
    ('Words for a number', 'de', (('zweimal', 'zwei'), ('zweimal', '2'))),
    ('A lost lone "one", "ein" or "einmal"', 'en', (('one', ''),)),
    ('A lost lone "one", "ein" or "einmal"', 'de', (('ein', ''), ('einmal', ''))),
    ('"keinmal"', 'de', (('keinmal', ''), ('einmal', 'keinmal'))),
    ('Signs and zeros', 'en', (('five minus two', 'five two'), ('- 5', '5'), ('3.10', '3.1'), ('07 12', '7 12'))),
    ('The spelled side allows both', 'en', (('one hundred, twenty', '120'), ('one hundred and five', '100 and 5'))),
)

BOTH = (
    ('A negation, number or Listed term moved: past one word free, further up to 2', 'en',
     (('five green tall birds', 'green tall birds five'),), (('five birds', 'birds five'),)),
    ('Dozen, couple', 'en', (('a dozen', 'twelve'), ('a couple', '2')), (('a dozen eggs', 'eggs'),)),
    ('Decades', 'en', (('the nineties', 'the 90s'),), (('the nineties', 'the eighties'),)),
    ('Unread number words', 'en', (('nought', '0'), ('negative five', '-5')), (('nought', ''), ('negative five', 'five'))),
    ('Unread number words', 'de', (('zwo', '2'), ('zweitens', '2.'), ('fünffach', '5fach'), ('zu zweit', 'zu 2')),
     (('zwo', ''), ('zweitens', 'drittens'), ('fünffach', 'sechsfach'), ('zu zweit', 'zu dritt'))),
    ('Compounds', 'de', (('dreijähriges', '3-jähriges'), ('zweidreiviertel', '2 3/4'), ('Viertelstunde', '15 Minuten'),
                         ('zweimillionste', '2000000.')),
     (('dreijähriges', 'vierjähriges'), ('zweidreiviertel', 'dreidreiviertel'), ('Viertelstunde', 'Stunde'),
      ('halbstündig', 'stündig'), ('zweimillionste', 'dreimillionste'))),
    ('Other fractions', 'en', (('one hundredth', '1/100'), ('one thousandth', '1/1000'), ('twenty five hundredths', '0.25')),
     (('one hundredth', 'one hundred'), ('twenty five hundredths', 'twenty five'))),
    ('A "-zehntel" word reads as one over the teen', 'de',
     (('dreizehntel', '3/10'), ('fünfzehntel', '5/10'), ('achtzehntel', '8/10'), ('neunzehntel', '9/10')),
     (('dreizehntel', '1/13'), ('fünfzehntel', '1/15'), ('achtzehntel', '1/18'), ('neunzehntel', '1/19'))),
)


def _pairs(pairs):
    return ', '.join(f'"{before}" -> ' + (f'"{after}"' if after else 'lost') for before, after in pairs)


def text():
    lines = ['Number forms the scorer reads. The spellings in one group are equal; one changed value counts once.', '']
    for title, groups in READ:
        lines.append(f'- {title}:')
        lines += [f'    {language}: ' + ' = '.join(f'"{form}"' for form in forms) for language, forms in groups]
    lines += ['', 'Rules:', *(f'- {rule}' for rule in RULES), '', 'Known limits.',
              'A change the reader does not see as a number is still a word error and counts against the word-error '
              'margin.', '', 'Counted although nothing changed:']
    lines += [f'- {title}: {language}: {_pairs(pairs)}' for title, language, pairs, *_ in COUNTED]
    lines += ['', 'Missed although something changed:']
    lines += [f'- {title}: {language}: {_pairs(pairs)}' for title, language, pairs in MISSED]
    lines += ['', 'Both ways:']
    lines += [f'- {title}: {language}: counted {_pairs(counted)}; missed {_pairs(missed)}'
              for title, language, counted, missed in BOTH]
    return '\n'.join(lines)
