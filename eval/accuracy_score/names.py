import re

OPENING = '"\'“„‘«('
SENTENCE_END = re.compile(r'[.!?…][^\w\s]*$')
PRONOUN_I = re.compile(r'I(?:[’\']\w+)?\W*$')
TITLES = frozenset(('mr.', 'mrs.', 'ms.', 'dr.', 'prof.', 'st.'))


def mid_sentence_capitals(text):
    starts = True
    for token in text.split():
        bare = token.lstrip(OPENING)
        yield token, bool(not starts and bare[:1].isupper() and not PRONOUN_I.match(bare))
        starts = bool(SENTENCE_END.search(token)) and bare.lower() not in TITLES
