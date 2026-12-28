#!/usr/bin/env python3

import re, unicodedata
from decimal import Decimal

NUM = {
    "de": dict(zwei=2, drei=3, vier=4, fünf=5, sechs=6, sieben=7, acht=8, neun=9, zehn=10, elf=11,
               zwölf=12, dreizehn=13, vierzehn=14, fünfzehn=15, sechzehn=16, siebzehn=17, achtzehn=18,
               neunzehn=19, zwanzig=20, ersten=1, zweiten=2, dritten=3, vierten=4, fünften=5,
               sechsten=6, siebten=7, achten=8, neunten=9, zehnten=10, elften=11, zwölften=12),
    "en": dict(two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10, eleven=11,
               twelve=12, thirteen=13, fourteen=14, fifteen=15, sixteen=16, seventeen=17, eighteen=18,
               nineteen=19, twenty=20, first=1, second=2, third=3, fourth=4, fifth=5, sixth=6,
               seventh=7, eighth=8, ninth=9, tenth=10, eleventh=11, twelfth=12),
}


def _german_numbers():
    ones = ["", "ein", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun"]
    teens = ["zehn", "elf", "zwölf", "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn", "achtzehn", "neunzehn"]
    tens = ["", "", "zwanzig", "dreissig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig"]
    def below100(n):
        if n < 10: return ones[n]
        if n < 20: return teens[n - 10]
        return tens[n // 10] if n % 10 == 0 else ones[n % 10] + "und" + tens[n // 10]
    out = {}
    for n in range(21, 1000):
        h, r = divmod(n, 100)
        if h:
            out[ones[h] + "hundert" + below100(r)] = n
            if h == 1: out["hundert" + below100(r)] = n
        else:
            out[below100(n)] = n
    return out


GERMAN_NUMBERS = _german_numbers()
GERMAN_COMPOUNDS = dict(GERMAN_NUMBERS)

GERMAN_COMPOUNDS.update({w + "ten": n for w, n in list(NUM["de"].items()) if 13 <= n <= 19 and not w.endswith("ten")})
GERMAN_COMPOUNDS.update({w + "sten": n for w, n in list(GERMAN_COMPOUNDS.items()) if 20 < n <= 31 and not w.endswith("ten")})
GERMAN_COMPOUNDS.update({"zwanzigsten": 20, "dreissigsten": 30})
NUM["en"].update(thirteenth=13, fourteenth=14, fifteenth=15, sixteenth=16, seventeenth=17, eighteenth=18,
                 nineteenth=19, twentieth=20, thirtieth=30)
EN_ORDINAL_UNITS = dict(first=1, second=2, third=3, fourth=4, fifth=5, sixth=6, seventh=7, eighth=8, ninth=9)
EN_TENS = dict(twenty=20, thirty=30, forty=40, fifty=50, sixty=60, seventy=70, eighty=80, ninety=90)
EN_UNITS = dict(one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9)

VARIANTS = {"flavour": "flavor", "tyres": "tires", "colour": "color", "grey": "gray", "café": "cafe",
            "gigabyte": "gb", "gigabytes": "gb", "percent": "%", "prozent": "%", "chilli": "chili",
            "franc": "franken", "frank": "franken", "francs": "franken", "pound": "pounds", "euro": "euros"}


def _english_numbers(words):

    out, i = [], 0
    while i < len(words):
        w, n, k = words[i], None, i
        if w in EN_UNITS and k + 1 < len(words) and words[k + 1] == "hundred":
            n, k = EN_UNITS[w] * 100, k + 2
            if k < len(words) and words[k] == "and" and k + 1 < len(words) and (words[k + 1] in EN_TENS or words[k + 1] in NUM["en"]):
                k += 1
        if k < len(words) and words[k] in EN_TENS:
            n, k = (n or 0) + EN_TENS[words[k]], k + 1
            if k < len(words) and (words[k] in EN_UNITS or words[k] in EN_ORDINAL_UNITS):
                n, k = n + {**EN_UNITS, **EN_ORDINAL_UNITS}[words[k]], k + 1
        elif n is not None and k < len(words) and words[k] in NUM["en"] and not words[k].endswith(("st", "nd", "rd", "th")):
            n, k = n + NUM["en"][words[k]], k + 1
        if n is None:
            out.append(w); i += 1
        else:
            out.append(str(n)); i = k
    return out


UNITS = {"km": "kilometer", "kilometern": "kilometer", "ml": "milliliter", "millilitres": "milliliter",
         "milliliters": "milliliter", "g": "gramm", "fr": "franken", "litern": "liter", "litres": "liters"}
CURRENCY = {"£": "pounds", "€": "euros"}
CURRENCIES = (*CURRENCY.values(), "franken")


def _accents(t):
    keep = "äöü"
    return "".join(c if c in keep else unicodedata.normalize("NFD", c)[0] for c in t)


def _money_and_times(t):
    t = re.sub(r"([£€])\s?(\d+)(?:[.,](\d\d))?", lambda m: f" {m.group(2)} {CURRENCY[m.group(1)]} {m.group(3) or ''} ", t)
    t = re.sub(r"\b(\d+)[.,](\d\d)\s+(franken|frank\b|franc\b|fr\b\.?|pounds|euros?)", r"\1 \3 \2", t)
    t = re.sub(r"\b0?(\d{1,2})[:.](\d\d)(?=\s*(uhr|[ap]\.?\s?m\b))", r"\1 \2", t)
    return t


def _years(words, lang):
    out, i = [], 0
    while i < len(words):
        w = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else ""
        nxt2 = words[i + 2] if i + 2 < len(words) else ""
        if w == "2" and nxt in ("thousand", "tausend") and nxt2.isdecimal() and len(nxt2) <= 2:
            out.append(str(2000 + int(nxt2))); i += 3
        elif w == "2" and nxt in ("thousand", "tausend") and nxt2 == "and" and i + 3 < len(words) and words[i + 3].isdecimal():
            out.append(str(2000 + int(words[i + 3]))); i += 4
        elif w == "20" and nxt.isdecimal() and len(nxt) == 2 and 20 <= int(nxt) <= 99:
            out.append("20" + nxt); i += 2
        else:
            out.append(w); i += 1
    return out


FILLERS = {"de": re.compile(r"ä+h+m*|ö+h+m*|h+m+|m+h+m+"),
           "en": re.compile(r"u+h+m*|u+m+|e+r+m+|h+m+|m+h+m+")}


def _spelled(text, lang):
    t = _accents(text.lower()).replace("ß", "ss")
    t = t.replace("&", " and " if lang == "en" else " und ")
    t = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", t)
    t = re.sub(r"(?<=\d)['’](?=\d)", "", t)
    t = re.sub(r"zweitausend(?=\w)", "zwei tausend ", t)
    t = _money_and_times(t)
    t = t.replace("-", " ").replace("%", " % ")
    t = re.sub(r"\b([ap])\.?\s?m\b\.?", r"\1m", t)
    t = re.sub(r"[^\w\s%]", " ", t)
    t = re.sub(r"(\d)([^\W\d])", r"\1 \2", t)
    words = [VARIANTS.get(w, w) for w in t.split()]
    return [UNITS.get(w, w) for w in words]


def normalise(text, lang, drop_fillers=False):
    words = _spelled(text, lang)
    if drop_fillers:
        words = [w for w in words if not FILLERS[lang].fullmatch(w)]
    if lang == "en":
        words = _english_numbers(words)
    else:
        words = [str(GERMAN_COMPOUNDS.get(w, w)) for w in words]
    words = [str(NUM[lang].get(w, w)) for w in words]
    words = _years(words, lang)
    i = 0
    while i < len(words) - 2:
        if words[i + 1] == "uhr" and words[i].isdigit() and (i == 0 or not words[i - 1].isdigit()) \
                and words[i + 2].isdigit() and len(words[i + 2]) <= 2 \
                and (i + 3 >= len(words) or words[i + 3] not in ("minuten", "gramm", "kilometer", "liter", "franken")):
            words[i + 1], words[i + 2] = words[i + 2], "uhr"
            i += 3
        else:
            i += 1
    return words


def _keeping_decimals(text, words_of):
    protected = {}

    def decimal(match):
        if re.match(r'\s*(?:uhr\b|[ap]\.?\s?m\b)', text[match.end():], re.I):
            return match[0]
        key = 'zzdecimal' + 'z' * len(protected) + 'q'
        protected[key] = format(Decimal(match[0].replace(',', '.')).normalize(), 'f')
        return key

    text = re.sub(r'(?<=[^\W\d_])(?=\d)', ' ', text)
    text = re.sub(r'(?<=\d)[\u2019\x27](?=\d)', '', text)
    text = re.sub(r'(\b\d+[.,]\d+)(?=[^\W\d_])', r'\1 ', text)
    text = re.sub(r'\b\d+[.,]\d+\b', decimal, text)
    text = re.sub(r'([£€])\s*(zzdecimalz*q)', lambda m: m[2] + ' ' + CURRENCY[m[1]], text)
    return [protected.get(word, word) for word in words_of(text)]


def without_fillers(text, language):
    return re.sub(rf"(?<![\w'’-])(?:{FILLERS[language].pattern})(?![\w'’-])", '', text, flags=re.IGNORECASE)


def spelled_words(text, language):
    return _keeping_decimals(text, lambda kept: _spelled(kept, language))


def transcript_words(text, language, drop_fillers=False):
    words = _keeping_decimals(text, lambda kept: normalise(kept, language, drop_fillers))
    result, i = [], 0
    while i < len(words):
        if (i + 2 < len(words) and words[i].isdecimal() and words[i + 1] in CURRENCIES
                and words[i + 2].isdecimal() and 0 <= int(words[i + 2]) < 100):
            result.extend((format(Decimal(words[i] + '.' + words[i + 2].zfill(2)).normalize(), 'f'), words[i + 1]))
            i += 3
        else:
            result.append(words[i])
            i += 1
    return result
