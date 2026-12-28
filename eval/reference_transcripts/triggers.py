import re

from accuracy_score import names, normalization, score
from reference_transcripts.review import Reason


def _any(*words):
    return '(?:' + '|'.join(sorted(words, key=len, reverse=True)) + ')'


ENDING = '(?:e[nrsm]?)?'
DE_CARDINALS = (
    'eins', 'zwo', 'hundert', 'tausend',
    *(word for word, number in normalization.NUM['de'].items() if not word.endswith('ten')),
    *(word for word, number in normalization.GERMAN_COMPOUNDS.items()
      if number <= 90 and number % 10 == 0 and not word.endswith('ten')))
DE_PARTS = f'(?:{_any("ein", *DE_CARDINALS)}(?:und)?)*'
DE_ORDINALS = ('dritt', 'siebt', 'acht', *(
    word + ('t' if normalization.NUM['de'].get(word, 99) < 20 else 'st') for word in DE_CARDINALS if word != 'eins'))
EN_NUMBERS = (
    'zero', 'nought', 'hundred', 'thousand', 'million', 'billion', 'trillion', 'dozen', 'half', 'quarter',
    *normalization.NUM['en'], *normalization.EN_UNITS, *normalization.EN_ORDINAL_UNITS, *normalization.EN_TENS)
NUMBER = {
    'en': re.compile('|'.join((
        f'(?!(?:one|second)s$){_any(*EN_NUMBERS)}(?:th)?(?:s|es|ly)?',
        f'{_any(*(tens[:-1] for tens in normalization.EN_TENS))}(?:ies|ieths?)',
        f'{_any(*EN_NUMBERS)}fold',
        'once|twice|thrice|halv(?:e|es|ed|ing)|(?:doubl|tripl|quadrupl)(?:e|es|ed|ing|y)'))),
    'de': re.compile('|'.join((
        f'{DE_PARTS}{_any(*DE_CARDINALS)}(?:er|ern|e|en)?',
        f'{DE_PARTS}{_any(*DE_ORDINALS)}(?:e[nrsm]?|ens|el[ns]?)?',
        f'erst(?:e[nrsm]?|ens)',
        f'{DE_PARTS}{_any("ein", "erst", *DE_CARDINALS)}mal(?:s|ig{ENDING})?',
        f'{DE_PARTS}{_any(*DE_CARDINALS)}(?:fach{ENDING}|erlei)',
        f'null(?:en)?|dutzend(?:e[nr]?)?|(?:million|milliarde|billion)(?:e?n)?',
        f'(?:halb|anderthalb|\\w*einhalb){ENDING}|hälften?|halbier\\w*|(?:ver)?doppel\\w*'))),
}
METRIC = '(?:kilo|mega|giga|tera|deci|centi|milli|micro|nano|hecto)'
DE_METRIC = '(?:quadrat|kubik|stunden|kilo|mega|giga|tera|dezi|zenti|centi|milli|mikro|nano|hekto)'
ABBREVIATED_UNITS = 'gb|kb|mb|tb|mm|cm|mg|kg|khz|mhz|ghz|kw|kwh|mah|mph|kmh|kph|kilos?|cents?|dollars?|rappen'
UNIT = {
    'en': re.compile('|'.join((
        ABBREVIATED_UNITS,
        f'{METRIC}?(?:meter|metre|gram|gramme|liter|litre|watt|byte|hertz|volt|ampere|amp|second|joule|calorie)s?',
        'inch(?:es)?|foot|feet|yards?|miles?|ounces?|pounds?|tons?|tonnes?|pints?|quarts?|gallons?|acres?|hectares?',
        'knots?|degrees?|minutes?|hours?'))),
    'de': re.compile('|'.join((
        ABBREVIATED_UNITS,
        f'{DE_METRIC}*(?:meter|metern|gramm|liter|litern|watt|bytes?|hertz|volt|ampere|joule|kalorien?|euros?)',
        '\\w*(?:stunde|minute|sekunde|tonne|meile|unze|pfund|franken)(?:n|s)?',
        'grad|zoll|hektar'))),
}
UNIT_WORDS = frozenset((*normalization.UNITS.values(), *normalization.CURRENCY.values(), '%', 'gb'))
DATE = re.compile('|'.join((
    '(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?',
    '(?:january|february|april|june|july|august|september|october|november|december)s?',
    '\\w*(?:montag(?!e)|dienstag|mittwoch|donnerstag|freitag|samstag|sonnabend|sonntag)\\w*',
    '(?:(?:januar|jänner|februar|feber|märz|april|juni|juli|august|september|oktober|november|dezember)s?|mai)'
    '(?:\\w*(?:anfang|mitte|ende|beginn|tag|abend|morgen|nacht|woche|monat|feier)\\w*)?')))


def content_reasons(text, language, dictionary):
    words = score.transcript_words(text, language)
    found = set()
    if not score.listed_words(dictionary, language).isdisjoint(words):
        found.add(Reason.DICTIONARY)
    if any(any(c.isdigit() for c in word) or NUMBER[language].fullmatch(word) for word in words):
        found.add(Reason.NUMBER)
    if any(DATE.fullmatch(word) for word in words):
        found.add(Reason.DATE)
    if any(word in UNIT_WORDS or UNIT[language].fullmatch(word) for word in words):
        found.add(Reason.UNIT)
    if names.holds_name(text, language):
        found.add(Reason.NAME)
    return found
