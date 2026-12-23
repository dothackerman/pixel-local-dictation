import unittest

from reference_transcripts.segment import Word, timed_words


class TimedWordsTests(unittest.TestCase):
    def assert_times(self, text, *expected):
        aligned = [(word, span) for word, span in expected if span != (None, None)]
        self.assertEqual(timed_words(text.split(), aligned, str), [Word(word, *span) for word, span in expected])

    def test_a_repeated_word_keeps_its_own_times_beside_an_untimed_symbol(self):
        self.assert_times('ja – ja ja', ('ja', (0.0, 0.27)), ('–', (None, None)), ('ja', (1.17, 1.38)),
                          ('ja', (2.1, 2.53)))

    def test_a_repeat_at_the_start_keeps_its_own_times(self):
        self.assert_times('ja ja – ja gut', ('ja', (0.0, 0.27)), ('ja', (0.3, 0.5)), ('–', (None, None)),
                          ('ja', (1.17, 1.38)), ('gut', (1.4, 1.6)))

    def test_a_repeat_at_the_end_keeps_its_own_times(self):
        self.assert_times('gut – nein nein', ('gut', (0.0, 0.27)), ('–', (None, None)), ('nein', (1.17, 1.38)),
                          ('nein', (2.1, 2.53)))

    def test_an_untimed_symbol_between_two_words_takes_nothing_from_them(self):
        self.assert_times('eins – zwei', ('eins', (0.0, 0.27)), ('–', (None, None)), ('zwei', (1.17, 1.38)))

    def test_a_word_the_aligner_writes_differently_does_not_untime_the_words_after_it(self):
        aligned = [('so', (0.0, 0.1)), ('naive', (0.2, 0.3)), ('war', (0.4, 0.5)), ('es', (0.6, 0.7))]
        self.assertEqual(timed_words('so naïve war es'.split(), aligned, str),
                         [Word('so', 0.0, 0.1), Word('naïve', None, None), Word('war', 0.4, 0.5), Word('es', 0.6, 0.7)])
