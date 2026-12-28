import re

OPENING = '"\'“„‘«('
SENTENCE_END = re.compile(r'[.!?…][^\w\s]*$')
PRONOUN_I = re.compile(r'I(?:[’\']\w+)?\W*$')
ABBREVIATIONS = frozenset(('mr.', 'mrs.', 'ms.', 'dr.', 'prof.', 'st.', 'vs.', 'e.g.', 'i.e.', 'etc.'))


def holds_name(text, language):
    starts = True
    for token in text.split():
        bare = token.lstrip(OPENING)
        if any(letter.isupper() for letter in bare[1:]):
            return True
        if language == 'en' and not starts and bare[:1].isupper() and not PRONOUN_I.match(bare):
            return True
        starts = bool(SENTENCE_END.search(token)) and bare.lower() not in ABBREVIATIONS
    return False
