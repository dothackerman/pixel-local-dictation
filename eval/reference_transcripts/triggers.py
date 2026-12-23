import re

from accuracy_score import names, normalization, score
from reference_transcripts.review import Reason

GERMAN_ORDINALS = ('erst', 'zweit', 'dritt', 'viert', 'fünft', 'sechst', 'siebt', 'siebent', 'acht', 'neunt', 'zehnt',
                   'elft', 'zwölft', *(word + ('t' if number < 20 else 'st') for word, number in
                                       (*normalization.NUM['de'].items(), *normalization.GERMAN_COMPOUNDS.items())
                                       if number > 12))
NUMBER_WORDS = {
    'en': re.compile(r'zero|one|half|halves|quarters?|(dozen|hundred|thousand|million|billion|trillion)(s|th)?'
                     r'|(fort|fift|sixt|sevent|eight|ninet)ieth'),
    'de': re.compile(rf'null|eins|\w*tausend\w*|million(en)?|milliarden?|billion(en)?|dutzend'
                     rf'|anderthalb|\w*einhalb|(halb|viertel)(e[nrsm]?)?|({"|".join(GERMAN_ORDINALS)})e[nrsm]?'),
}


DATE_WORDS = frozenset((
    'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday', 'january', 'february', 'april',
    'june', 'july', 'august', 'september', 'october', 'november', 'december',
    'montag', 'dienstag', 'mittwoch', 'donnerstag', 'freitag', 'samstag', 'sonnabend', 'sonntag', 'januar', 'februar',
    'märz', 'mai', 'juni', 'juli', 'oktober', 'dezember'))
UNIT_WORDS = frozenset((
    *normalization.UNITS.values(), *normalization.CURRENCY.values(), '%', 'gb', 'kb', 'mb', 'tb', 'mm', 'cm', 'kg',
    'kilo', 'kilos', 'kilogramm', 'kilogram', 'kilograms', 'grams', 'milligramm', 'milligram', 'milligrams', 'meter',
    'meters', 'metre', 'metres', 'millimeter', 'millimeters', 'millimetre', 'millimetres', 'centimeter',
    'centimeters', 'centimetre', 'centimetres', 'zentimeter', 'kilometers', 'kilometre', 'kilometres', 'mile',
    'miles', 'meile', 'meilen', 'milliliter', 'litre', 'liter', 'liters', 'megabyte', 'megabytes', 'kilobyte',
    'kilobytes', 'terabyte', 'terabytes', 'rappen', 'cent', 'cents', 'dollar', 'dollars', 'grad', 'degree',
    'degrees', 'minute', 'minutes', 'minuten', 'hour', 'hours', 'stunde', 'stunden', 'seconds', 'sekunde',
    'sekunden'))


def content_reasons(text, language, dictionary):
    words = score.normalise(text, language)
    found = set()
    if not score._listed_words(dictionary, language).isdisjoint(words):
        found.add(Reason.DICTIONARY)
    if any(any(c.isdigit() for c in word) or NUMBER_WORDS[language].fullmatch(word) for word in words):
        found.add(Reason.NUMBER)
    if not DATE_WORDS.isdisjoint(words):
        found.add(Reason.DATE)
    if not UNIT_WORDS.isdisjoint(words):
        found.add(Reason.UNIT)
    if language == 'en' and any(named for _, named in names.mid_sentence_capitals(text)):
        found.add(Reason.NAME)
    return found
