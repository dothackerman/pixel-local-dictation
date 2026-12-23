import random
import subprocess
import sys

from reference_transcripts import run, sherpa, vote
from reference_transcripts.review import AgreedText, Alternative, DisputedSlot, restore
from reference_transcripts.test_run import HALVES, CorpusWorkspace, ReplayModel, captured

FIRST, SECOND, THIRD = sherpa.Cohere.name, 'second-model', 'third-model'


def untimed(text):
    return [(word, None, None) for word in text.split()]


class VoteWorkspace(CorpusWorkspace):
    def heard(self, model, *segments):
        replay = ReplayModel(*segments)
        replay.name = model
        run.run_corpus(self.corpus, lambda pcm: HALVES, replay)

    def settled(self):
        [take] = self.corpus.takes()
        return take.state.reference_transcript


def timed(text, start=0.0):
    return [(word, start + number / 64, start + (number + 1) / 64) for number, word in enumerate(text.split())]


class VoteTests(VoteWorkspace):
    def review(self):
        [take] = self.corpus.review_queue()
        return restore(take.state.review)

    def test_three_models_that_agree_give_a_reference_transcript_with_raw_punctuation_and_casing(self):
        self.add_takes('one')
        self.heard(FIRST, untimed('Um, please open the blue door.'), untimed('Twenty five times.'))
        self.heard(SECOND, untimed('please open the blue door'), untimed('25 times'))
        self.heard(THIRD, untimed('Please, open the Blue Door'), untimed('Twenty-five times!'))
        summary = vote.vote_corpus(self.corpus)
        self.assertEqual(self.settled(), 'Um, please open the blue door. Twenty five times.')
        self.assertEqual(self.corpus.review_queue(), [])
        self.assertEqual((summary.accepted, summary.queued), (1, 0))

    def spans(self):
        return [(part.start, part.end) for part in self.review() if isinstance(part, DisputedSlot)]

    def test_a_slot_the_first_model_cannot_time_takes_the_second_clock(self):
        self.add_takes('one')
        self.heard(FIRST, untimed('open the red door'), [])
        self.heard(SECOND, timed('open the blue door', 0.125), [])
        self.heard(THIRD, timed('open the blue door'), [])
        vote.vote_corpus(self.corpus, second_clock=THIRD)
        self.assertEqual(self.spans(), [(0.03125, 0.046875)])

    def test_the_first_model_times_a_slot_ahead_of_the_second_clock(self):
        self.add_takes('one')
        self.heard(FIRST, timed('open the red door'), [])
        self.heard(SECOND, timed('open the blue door', 0.125), [])
        self.heard(THIRD, timed('open the blue door', 0.125), [])
        vote.vote_corpus(self.corpus, second_clock=SECOND)
        self.assertEqual(self.spans(), [(0.03125, 0.046875)])

    def test_a_model_that_is_no_clock_never_times_a_slot(self):
        self.add_takes('one')
        self.heard(FIRST, untimed('open the red door'), [])
        self.heard(SECOND, timed('open the blue door'), [])
        self.heard(THIRD, timed('open the blue door'), [])
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.0, 0.25)])

    def test_a_slot_no_output_can_time_takes_the_span_of_its_segment(self):
        self.add_takes('one')
        self.heard(FIRST, timed('all clear'), untimed('open the red door'))
        self.heard(SECOND, timed('all clear'), untimed('open the blue door'))
        self.heard(THIRD, timed('all clear'), untimed('open the blue door'))
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.25, 0.5)])

    def heard_by_all(self, *texts, **clocks):
        self.add_takes('one')
        for model, text in zip((FIRST, SECOND, THIRD), texts):
            self.heard(model, timed(text), [])
        vote.vote_corpus(self.corpus, **clocks)

    def alternatives(self):
        return [[(choice.text, choice.models) for choice in part.alternatives] if isinstance(part, DisputedSlot)
                else part.text for part in self.review()]

    def test_a_word_only_the_second_clock_hears_is_a_slot_timed_by_it(self):
        self.heard_by_all('do open', 'do not open', 'do open', second_clock=SECOND)
        self.assertEqual(self.alternatives(), ['do', [('', [FIRST, THIRD]), ('not', [SECOND])], 'open'])
        self.assertEqual(self.spans(), [(0.015625, 0.03125)])

    def test_neighbouring_disagreements_are_one_slot(self):
        self.heard_by_all('we are gonna leave', 'we are going to leave', 'we are gonna leave')
        self.assertEqual(self.alternatives(),
                         ['we are', [('gonna', [FIRST, THIRD]), ('going to', [SECOND])], 'leave'])

    def test_a_word_written_apart_is_a_slot_of_its_own(self):
        self.heard_by_all('see you every day', 'see you everyday', 'see you every night')
        self.assertEqual(self.alternatives(), ['see you', [
            ('every day', [FIRST]), ('everyday', [SECOND]), ('every night', [THIRD])]])

    def test_a_number_and_its_unit_written_together_differ_from_written_apart(self):
        self.heard_by_all('run 5km now', 'run 9 km now', 'run 5 kilometer now')
        self.assertEqual(self.alternatives(), ['run', [
            ('5km', [FIRST]), ('9 km', [SECOND]), ('5 kilometer', [THIRD])], 'now'])

    def test_fewer_than_three_outputs_are_never_accepted(self):
        self.add_takes('one')
        self.heard(FIRST, timed('All clear.'), [])
        self.heard(SECOND, timed('all clear'), [])
        summary = vote.vote_corpus(self.corpus)
        self.assertIsNone(self.settled())
        self.assertEqual((summary.accepted, summary.queued), (0, 1))
        self.assertEqual(self.review(), [AgreedText('All clear.')])

    def assert_silence_is_disputed(self, end):
        summary = vote.vote_corpus(self.corpus)
        self.assertEqual((summary.accepted, summary.queued, self.settled()), (0, 1, None))
        self.assertEqual(self.review(), [DisputedSlot(0.0, end, [Alternative('', [FIRST, SECOND, THIRD])])])

    def test_silence_from_every_model_is_disputed_over_the_segments(self):
        self.add_takes('one')
        for model in (FIRST, SECOND, THIRD):
            self.heard(model, untimed('Um.'), [])
        self.assert_silence_is_disputed(0.5)

    def test_a_take_without_segments_is_disputed_over_its_whole_audio(self):
        self.add_takes('one')
        for model in (FIRST, SECOND, THIRD):
            replay = ReplayModel()
            replay.name = model
            run.run_corpus(self.corpus, lambda pcm: [], replay)
        self.assert_silence_is_disputed(0.5)

    def test_a_take_no_model_has_heard_is_left_alone(self):
        self.add_takes('one')
        summary = vote.vote_corpus(self.corpus)
        self.assertEqual((summary.accepted, summary.queued, summary.unheard), (0, 0, 1))
        self.assertEqual((self.settled(), self.corpus.review_queue()), (None, []))

    def test_a_queued_take_leaves_the_queue_once_the_third_model_agrees(self):
        self.add_takes('one')
        self.heard(FIRST, timed('All clear.'), [])
        self.heard(SECOND, timed('all clear'), [])
        vote.vote_corpus(self.corpus)
        self.heard(THIRD, timed('all clear'), [])
        vote.vote_corpus(self.corpus)
        self.assertEqual((self.settled(), self.corpus.review_queue()), ('All clear.', []))
        [take] = self.corpus.takes()
        self.assertIsNone(take.state.review)

    def test_a_settled_reference_transcript_is_never_voted_over(self):
        self.add_takes('one')
        for model in (FIRST, SECOND, THIRD):
            self.heard(model, timed('all clear'), [])
        self.corpus.accept_reference_transcript('one', 'What the owner wrote.')
        summary = vote.vote_corpus(self.corpus)
        self.assertEqual((self.settled(), summary.settled, summary.accepted), ('What the owner wrote.', 1, 0))

    def test_a_two_to_one_majority_is_queued_with_the_majority_first(self):
        self.add_takes('one')
        self.heard(FIRST, timed('Open the red door.'), [])
        self.heard(SECOND, untimed('open the blue door'), [])
        self.heard(THIRD, untimed('Open the Blue door'), [])
        summary = vote.vote_corpus(self.corpus)
        self.assertIsNone(self.settled())
        self.assertEqual((summary.accepted, summary.queued), (0, 1))
        self.assertEqual(self.review(), [
            AgreedText('Open the'),
            DisputedSlot(0.03125, 0.046875, [Alternative('blue', [SECOND, THIRD]), Alternative('red', [FIRST])]),
            AgreedText('door.')])
        [take] = self.corpus.review_queue()
        self.assertEqual(take.state.review[1], {'start': 0.03125, 'end': 0.046875, 'alternatives': [
            {'text': 'blue', 'models': [SECOND, THIRD]}, {'text': 'red', 'models': [FIRST]}]})


DIFFERENT = (
    ('en', '1,000 people', '1 people'), ('de', '1.000 Leute', '1 Leute'), ('en', '2,500', '2.5'),
    ('en', 'version 1.10', 'version 1.1'), ('en', '-5 degrees', '5 degrees'), ('en', 'C++', 'C'), ('en', '$5', '5'),
    ('en', 'in formal', 'informal'), ('en', 'may be', 'maybe'), ('en', "we're", 'were'), ('en', 'a part', 'apart'),
    ('en', 'every day', 'everyday'), ('en', '5%', '5'), ('en', '-€5', '€5'), ('en', '.5', '5'),
    ('en', '20 25', '2025'), ('en', '1,000', 'one thousand'), ('en', 'twenty, five', '25'),
    ('en', 'twenty. Five', '25'), ('en', 'twenty - five', '25'), ('en', '5 km', 'five kilometer'),
    ('de', "1'000", 'tausend'), ('en', '- 5 degrees', '5 degrees'), ('en', '5 – 3', '5 3'))
ALIKE = (
    ('de', 'Straße', 'strasse'), ('en', 'Um, twelve.', '12'), ('en', 'twenty-five times', '25 times'),
    ('en', 'two thousand twenty five', '2025'), ('en', 'one hundred and five', '105'),
    ('en', 'twenty five', 'twenty-five'), ('de', 'fünfundzwanzig Grad', '25 Grad'),
    ('de', 'acht Uhr dreissig', '8 Uhr 30'), ('en', '“Yes”, (now)!', 'yes now'), ('en', 'go — now', 'go now'))


class AgreementTests(VoteWorkspace):
    def settled_after_the_vote(self, cases):
        names = [f'{number:03}' for number in range(len(cases))]
        for language in sorted({language for language, _ in cases}):
            self.add_takes(*[name for name, case in zip(names, cases) if case[0] == language],
                           record={'language': language})
        for position, model in enumerate((FIRST, SECOND, THIRD)):
            self.heard(model, *[segment for _, texts in cases for segment in (untimed(texts[position]), [])])
        vote.vote_corpus(self.corpus)
        return [(case, take.state.reference_transcript) for case, take in zip(cases, self.corpus.takes())]

    def with_one_dissenter(self, pairs):
        return [(language, [dissent if model == position else majority for model in range(3)])
                for language, majority, dissent in pairs
                for position in range(3)]

    def test_a_dissenter_in_any_position_keeps_a_take_from_being_accepted(self):
        voted = self.settled_after_the_vote(self.with_one_dissenter(DIFFERENT))
        self.assertEqual([case for case, reference in voted if reference is not None], [])

    def test_only_the_listed_differences_are_ignored(self):
        voted = self.settled_after_the_vote(self.with_one_dissenter(ALIKE))
        self.assertEqual([case for case, reference in voted if reference is None], [])

    def test_random_takes_are_accepted_exactly_when_nothing_but_the_writing_differs(self):
        chance = random.Random(187)
        words = ('the', 'door', 'Straße', 'twelve', 'twenty-five', 'please', 'open', 'blue')
        written = {'Straße': 'strasse', 'twelve': '12', 'twenty-five': '25'}
        swaps = (('door', 'doors'), ('not', ''), ('1,000', '1'), ('-5', '5'), ('$5', '5'), ('C++', 'C'),
                 ('may be', 'maybe'), ('1.10', '1.1'))

        def rewrite(word):
            word = written[word] if word in written and chance.random() < 0.5 else word
            word = word.upper() if chance.random() < 0.2 else word
            word = chance.choice(('', '', '', '"', '(')) + word + chance.choice(('', '', '', ',', '.', '?!'))
            return 'um ' + word if chance.random() < 0.1 else word

        cases = []
        for number in range(48):
            sentence = [chance.choice(words) for _ in range(chance.randint(1, 6))]
            versions = [list(sentence) for _ in range(3)]
            differs = number % 2 == 0
            if differs:
                one, other = chance.choice(swaps)
                place, dissenter = chance.randrange(len(sentence) + 1), chance.randrange(3)
                for model, version in enumerate(versions):
                    version.insert(place, other if model == dissenter else one)
            texts = [' '.join(rewrite(word) if word in words else word for word in version if word)
                     for version in versions]
            cases.append(('en', texts, differs))
        voted = self.settled_after_the_vote([(language, texts) for language, texts, _ in cases])
        self.assertEqual([texts for (_, texts, differs), (_, reference) in zip(cases, voted)
                          if (reference is None) != differs], [])


class CommandTests(VoteWorkspace):
    def two_takes(self):
        self.add_takes('a', 'b')
        for model in (FIRST, SECOND, THIRD):
            self.heard(model, untimed('private words'), [], untimed('private words'), [])

    def run_command(self):
        return captured(vote.main, [], corpus=self.folder)

    def test_the_summary_counts_takes_and_prints_no_transcript(self):
        self.two_takes()
        status, output = self.run_command()
        self.assertEqual(status, 0)
        self.assertIn('2 accepted, 0 queued for review, 0 already settled, 0 not transcribed, 0 failed', output)
        self.assertNotIn('private', output)

    def test_a_failed_take_is_named_and_does_not_stop_the_vote(self):
        self.two_takes()
        (self.folder / 'owner/takes/a/take.json').write_text('{"take_record": ')
        status, output = self.run_command()
        self.assertEqual(status, 1)
        self.assertIn('1 accepted', output)
        self.assertIn('Failed, rerun to retry: a (JSONDecodeError)', output)

    def test_an_unreadable_owner_corpus_exits_one(self):
        self.two_takes()
        (self.folder / 'owner/index.json').write_text('private')
        status, output = self.run_command()
        self.assertEqual(status, 1)
        self.assertIn('unreadable Owner corpus', output)
        self.assertNotIn('private', output)

    def test_a_vote_writes_nothing_outside_the_corpus_folder(self):
        self.two_takes()
        self.assert_writes_stay_in_the_corpus(lambda: vote.vote_corpus(self.corpus))

    def test_help_says_what_it_does_and_how_it_exits(self):
        result = subprocess.run([sys.executable, vote.__file__, '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Exit status', result.stdout)
        self.assertIn('Review queue', result.stdout)
