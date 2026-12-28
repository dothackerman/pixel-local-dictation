import contextlib
import dataclasses
import io
import random
import subprocess
import sys
from unittest import mock

from reference_transcripts import cohere, openrouter, qwen, run, vote, voters
from reference_transcripts.review import AgreedText, Alternative, DisputedSlot, Reason, restore, stored
from reference_transcripts.test_run import HALVES, CorpusWorkspace, DetectingModel, ReplayModel, captured

FIRST, SECOND, THIRD = cohere.Cohere.name, 'second-model', 'third-model'


def reasons(take):
    return restore(take.state.review).reasons if take.state.review else []


def untimed(text):
    return [(word, None, None) for word in text.split()]


class HeardWorkspace(CorpusWorkspace):
    def heard(self, model, *segments):
        replay = ReplayModel(*segments)
        replay.name = model
        run.run_corpus(self.corpus, lambda pcm: HALVES, replay)


class VoteWorkspace(HeardWorkspace):
    def setUp(self):
        super().setUp()
        self.name_voters(FIRST, SECOND, THIRD)
        lineages = mock.patch.dict(voters.LINEAGES, {SECOND: 'second', THIRD: 'third'})
        lineages.start()
        self.addCleanup(lineages.stop)

    def name_voters(self, *models):
        named = tuple(dataclasses.replace(slot, key=name, primary=name, fallbacks=())
                      for slot, name in zip(voters.VOTER_SLOTS, models))
        patched = mock.patch.object(voters, 'VOTER_SLOTS', named)
        patched.start()
        self.addCleanup(patched.stop)

    def settled(self):
        [take] = self.corpus.takes()
        return take.state.reference_transcript


def timed(text, start=0.0):
    return [(word, start + number / 64, start + (number + 1) / 64) for number, word in enumerate(text.split())]


class NamedModelVoteTests(HeardWorkspace):
    def test_a_slot_cohere_cannot_time_takes_the_times_of_the_second_local_model(self):
        self.add_takes('one')
        self.heard(cohere.MODEL, untimed('open the red door'), [])
        self.heard(openrouter.MODEL, timed('open the blue door'), [])
        self.heard(qwen.MODEL, timed('open the blue door', 0.125), [])
        vote.vote_corpus(self.corpus)
        [take] = self.corpus.review_queue()
        self.assertEqual([(part.start, part.end) for part in restore(take.state.review).parts
                          if isinstance(part, DisputedSlot)], [(0.15625, 0.171875)])


class DetectedLanguageVoteTests(VoteWorkspace):
    def reasons_after_a_run_that_detects(self, detected):
        self.add_takes('one')
        model = DetectingModel(detected, timed('all clear'), [])
        model.name = FIRST
        run.run_corpus(self.corpus, lambda pcm: HALVES, model)
        self.heard(SECOND, timed('all clear'), [])
        self.heard(THIRD, timed('all clear'), [])
        vote.vote_corpus(self.corpus)
        [take] = self.corpus.takes()
        return reasons(take)

    def test_a_detected_language_other_than_that_of_the_take_record_queues_the_take(self):
        self.assertEqual(self.reasons_after_a_run_that_detects('de'), [Reason.LANGUAGE_MISMATCH])

    def test_a_detection_that_could_not_say_queues_the_take(self):
        self.assertEqual(self.reasons_after_a_run_that_detects(None), [Reason.LANGUAGE_MISMATCH])

    def test_a_detected_language_that_agrees_leaves_the_take_accepted(self):
        self.assertEqual(self.reasons_after_a_run_that_detects('en'), [])
        self.assertEqual(self.settled(), 'all clear')


class FoundLanguageVoteTests(VoteWorkspace):
    def test_a_unanimous_take_with_a_found_language_is_still_put_to_review_and_says_why(self):
        self.add_takes('one', record=None)
        finder = DetectingModel('en', timed('all clear'), [])
        finder.name = FIRST
        run.run_corpus(self.corpus, lambda pcm: HALVES, finder)
        self.heard(SECOND, timed('all clear'), [])
        self.heard(THIRD, timed('all clear'), [])
        vote.vote_corpus(self.corpus)
        [take] = self.corpus.takes()
        self.assertEqual((reasons(take), take.state.reference_transcript), ([Reason.LANGUAGE_FOUND], None))


class VoteTests(VoteWorkspace):
    def review(self):
        [take] = self.corpus.review_queue()
        return restore(take.state.review).parts

    def test_three_models_that_agree_give_a_reference_transcript_with_raw_punctuation_and_casing(self):
        self.add_takes('one')
        self.heard(FIRST, untimed('Um, please open the blue door.'), untimed('Then try again.'))
        self.heard(SECOND, untimed('please open the blue door'), untimed('then try again'))
        self.heard(THIRD, untimed('Please, open the blue door!'), untimed('Then try again!'))
        summary = vote.vote_corpus(self.corpus)
        self.assertEqual(self.settled(), 'Um, please open the blue door. Then try again.')
        self.assertEqual(self.corpus.review_queue(), [])
        self.assertEqual((summary.accepted, summary.queued), (1, 0))

    def spans(self):
        return [(part.start, part.end) for part in self.review() if isinstance(part, DisputedSlot)]

    def test_a_slot_the_first_model_cannot_time_takes_the_second_clock(self):
        self.add_takes('one')
        self.heard(FIRST, untimed('open the red door'), [])
        self.heard(SECOND, timed('open the blue door'), [])
        self.heard(THIRD, timed('open the blue door', 0.125), [])
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.03125, 0.046875)])

    def test_the_first_model_times_a_slot_ahead_of_the_second_clock(self):
        self.add_takes('one')
        self.heard(FIRST, timed('open the red door'), [])
        self.heard(SECOND, timed('open the blue door', 0.125), [])
        self.heard(THIRD, timed('open the blue door', 0.125), [])
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.03125, 0.046875)])

    def test_the_model_of_the_hosted_slot_never_times_a_slot(self):
        self.add_takes('one')
        self.heard(FIRST, untimed('open the red door'), [])
        self.heard(SECOND, untimed('open the blue door'), [])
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

    def test_a_word_without_times_spans_the_gap_between_its_timed_neighbours(self):
        self.add_takes('one')
        self.heard(FIRST, [('only', 0.0, 0.03125), ('50', 0.03125, 0.0625), ('%', None, None),
                           ('here', 0.125, 0.15625)], [])
        self.heard(SECOND, untimed('only 50 percent here'), [])
        self.heard(THIRD, untimed('only 50 percent here'), [])
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.0625, 0.125)])

    def test_words_without_times_at_a_segment_edge_reach_that_edge(self):
        self.add_takes('one')
        self.heard(FIRST, [], [('&', None, None), ('€', None, None), ('go', 0.0625, 0.09375), ('now', 0.09375, 0.125),
                               ('%', None, None)])
        self.heard(SECOND, [], untimed('and go now percent'))
        self.heard(THIRD, [], untimed('and go now percent'))
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.25, 0.3125), (0.375, 0.5)])

    def test_the_second_clock_takes_neighbour_times_too(self):
        self.add_takes('one')
        self.heard(FIRST, untimed('only 50 % here'), [])
        self.heard(SECOND, [('only', 0.0, 0.03125), ('50', 0.03125, 0.0625), ('percent', None, None),
                            ('here', 0.125, 0.15625)], [])
        self.heard(THIRD, untimed('only 50 percent here'), [])
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.0625, 0.125)])

    def heard_by_all(self, *texts):
        self.add_takes('one')
        for model, text in zip((FIRST, SECOND, THIRD), texts):
            self.heard(model, timed(text), [])
        vote.vote_corpus(self.corpus)

    def alternatives(self):
        return [[(choice.text, choice.models) for choice in part.alternatives] if isinstance(part, DisputedSlot)
                else part.text for part in self.review()]

    def test_a_word_only_the_second_clock_hears_is_a_slot_timed_by_it(self):
        self.heard_by_all('do open', 'do not open', 'do open')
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

    def test_no_take_is_queued_without_a_reason(self):
        with self.assertRaisesRegex(ValueError, 'no reason to queue the take'):
            stored([AgreedText('made up')], [])

    def test_fewer_than_three_outputs_are_never_accepted(self):
        self.add_takes('one')
        self.heard(FIRST, timed('All clear.'), [])
        self.heard(SECOND, timed('all clear'), [])
        summary = vote.vote_corpus(self.corpus)
        self.assertIsNone(self.settled())
        self.assertEqual((summary.accepted, summary.queued), (0, 1))
        self.assertEqual(self.review(), [AgreedText('All clear.')])
        self.assertEqual(self.reasons(), [Reason.MISSING_OUTPUT])

    def reasons(self):
        [take] = self.corpus.review_queue()
        return reasons(take)

    def assert_silence_is_disputed(self, end):
        summary = vote.vote_corpus(self.corpus)
        self.assertEqual((summary.accepted, summary.queued, self.settled()), (0, 1, None))
        self.assertEqual(self.review(), [DisputedSlot(0.0, end, [Alternative('', [FIRST, SECOND, THIRD])])])
        self.assertEqual(self.reasons(), [Reason.NO_SPEECH])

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
        self.assertEqual(self.reasons(), [Reason.DISPUTED, Reason.NAME])
        self.assertEqual(self.review(), [
            AgreedText('Open the'),
            DisputedSlot(0.03125, 0.046875, [Alternative('blue', [SECOND, THIRD]), Alternative('red', [FIRST])]),
            AgreedText('door.')])
        [take] = self.corpus.review_queue()
        self.assertEqual(take.state.review['parts'][1], {'start': 0.03125, 'end': 0.046875, 'alternatives': [
            {'text': 'blue', 'models': [SECOND, THIRD]}, {'text': 'red', 'models': [FIRST]}],
            'delete_preselected': False})


FAMILIES = {
    'fractions': (Reason.NUMBER, {
        'en': ('a third of it', 'two thirds', 'three quarters', 'a fifth', 'a hundredth', 'by halves'),
        'de': ('ein drittel davon', 'ein viertel', 'dreiviertel voll', 'ein fünftel', 'zwei achtel',
               'ein hundertstel', 'ein zwanzigstel', 'die hälfte', 'anderthalb', 'zweieinhalb')}),
    'multiples': (Reason.NUMBER, {
        'en': ('once a day', 'twice a day', 'thrice', 'double it', 'tripled', 'a twofold rise', 'a hundredfold'),
        'de': ('zweimal am tag', 'einmal', 'dreimal', 'hundertmal', 'ein zweifaches', 'dreifach', 'doppelt so viel',
               'das ist einmalig')}),
    'collective numbers': (Reason.NUMBER, {
        'en': ('hundreds of them', 'dozens', 'thousands', 'millions', 'the nineties', 'in her twenties', 'zeroes'),
        'de': ('hunderte', 'dutzende', 'tausende', 'die neunziger', 'zu zweit', 'zu dritt', 'neunzehnhundert',
               'zwo', 'millionen', 'zweihunderttausend')}),
    'ordinals and ordinal adverbs': (Reason.NUMBER, {
        'en': ('the zeroth case', 'firstly', 'secondly', 'thirdly', 'fourthly', 'the fortieth'),
        'de': ('erstens', 'zweitens', 'drittens', 'zwanzigstens', 'der erste', 'die dritte', 'am siebten')}),
    'units': (Reason.UNIT, {
        'en': ('a ton', 'an inch', 'an ounce', 'a gram', 'some watts', 'a few feet', 'a pound', 'two tonnes',
               'a square metre', 'some kilowatts', 'a gallon', 'per kilobyte'),
        'de': ('ein pfund', 'viele tonnen', 'pro quadratmeter', 'ein stundenkilometer', 'ein kubikzentimeter',
               'ein paar kilowattstunden', 'eine viertelstunde', 'ein megahertz', 'eine unze', 'die arbeitsstunden')}),
    'weekdays and months': (Reason.DATE, {
        'en': ('mondays', "monday's meeting", 'on saturdays', 'early september', 'sunday evening'),
        'de': ('am freitagabend', 'montags', 'am montagmorgen', 'im jänner', 'am ostersonntag', 'anfang mai',
               'die maifeier', 'ein aprilabend', 'im feber', 'jeden sonnabend')})}
PLAIN = {
    'en': ('the blue ones', 'give me the key', 'send it today', 'a twin room', 'we often went there', 'you may go'),
    'de': ('ein haus und eine tür', 'erst dann', 'ganz einfach', 'das war einst so', 'wir sind einig',
           'ein gutes programm', 'der parameter', 'der ton ist gut', 'die montage', 'mais und eier', 'eine einzige sache')}


class SilenceTests(VoteWorkspace):
    def heard_per_model(self, *models):
        self.add_takes('one')
        for name, segments in zip((FIRST, SECOND, THIRD), models):
            self.heard(name, *[timed(text, start) for text, start in zip(segments, (0.0, 0.25))])
        vote.vote_corpus(self.corpus)
        [take] = self.corpus.review_queue()
        return restore(take.state.review).parts, reasons(take)

    def preselected(self, parts):
        return [[choice.text for choice in part.alternatives] for part in parts
                if isinstance(part, DisputedSlot) and part.delete_preselected]

    def test_text_one_model_hears_over_silence_is_queued_with_delete_preselected(self):
        for lone in range(3):
            with self.subTest(lone=lone):
                self.setUp()
                parts, why = self.heard_per_model(
                    *[['all clear', 'thank you' if model == lone else ''] for model in range(3)])
                self.assertEqual(self.preselected(parts), [['', 'thank you']])
                self.assertEqual(why, [Reason.TEXT_OVER_SILENCE, Reason.DISPUTED])

    def test_text_two_models_hear_is_not_preselected_for_deletion(self):
        parts, why = self.heard_per_model(['thank you', ''], ['thank you', ''], ['', ''])
        self.assertEqual((self.preselected(parts), why), ([], [Reason.DISPUTED]))

    def test_an_only_output_has_no_others_that_heard_silence(self):
        parts, why = self.heard_per_model(['all clear', ''])
        self.assertEqual((self.preselected(parts), why), ([], [Reason.MISSING_OUTPUT]))

    def test_words_one_model_adds_inside_a_segment_are_preselected_for_deletion(self):
        for lone in range(3):
            with self.subTest(lone=lone):
                self.setUp()
                parts, why = self.heard_per_model(
                    *[['all clear thank you' if model == lone else 'all clear', ''] for model in range(3)])
                self.assertEqual(self.preselected(parts), [['', 'thank you']])
                self.assertEqual(why, [Reason.TEXT_OVER_SILENCE, Reason.DISPUTED])

    def test_a_filler_is_silence(self):
        parts, _ = self.heard_per_model(['thank you', ''], ['um', ''], ['', ''])
        self.assertEqual(self.preselected(parts), [['', 'thank you']])


class TriggerWorkspace(VoteWorkspace):
    def reasons_after_the_vote(self, *texts, language='en', **options):
        names = [f'{number:03}' for number in range(len(texts))]
        self.add_takes(*names, record={'language': language})
        for model in (FIRST, SECOND, THIRD):
            self.heard(model, *[segment for text in texts for segment in (untimed(text), [])])
        vote.vote_corpus(self.corpus, **options)
        return dict(zip(texts, map(reasons, self.corpus.takes())))


class TriggerTests(TriggerWorkspace):
    def test_a_unanimous_take_with_a_number_is_queued_and_says_why(self):
        texts = ('we need five of them', 'we need 5 of them', 'only one left', 'about a hundred people',
                 'the fortieth time', 'half of it')
        self.assertEqual(self.reasons_after_the_vote(*texts), dict.fromkeys(texts, [Reason.NUMBER]))

    def assert_family_is_queued(self, name):
        reason, texts = FAMILIES[name]
        for language, spoken in texts.items():
            with self.subTest(language=language):
                self.setUp()
                voted = self.reasons_after_the_vote(*spoken, language=language)
                self.assertEqual([text for text, found in voted.items() if reason not in found], [])

    def test_fractions_are_numbers(self):
        self.assert_family_is_queued('fractions')

    def test_multiples_are_numbers(self):
        self.assert_family_is_queued('multiples')

    def test_collective_numbers_are_numbers(self):
        self.assert_family_is_queued('collective numbers')

    def test_ordinals_and_ordinal_adverbs_are_numbers(self):
        self.assert_family_is_queued('ordinals and ordinal adverbs')

    def test_units_are_found_alone_and_in_compounds(self):
        self.assert_family_is_queued('units')

    def test_weekdays_and_months_are_dates_in_every_form(self):
        self.assert_family_is_queued('weekdays and months')

    def test_words_that_only_look_covered_queue_nothing(self):
        for language, spoken in PLAIN.items():
            with self.subTest(language=language):
                self.setUp()
                voted = self.reasons_after_the_vote(*spoken, language=language)
                self.assertEqual({text: found for text, found in voted.items() if found}, {})

    def test_a_unanimous_take_with_a_name_is_queued(self):
        names = ('we met Keller there', 'ask the Kubernetes team', 'see you. then call Anna', 'a chat with "Bob" later',
                 'Mr. Smith left', 'talk to GitHub', 'ask my iPhone', 'macOS froze', 'iPhone sales rose',
                 'it was us vs. Them', 'fruit etc. Apple', 'that is, i.e. Claude')
        plain = ('Then we left.', 'we left. Then we ate', 'and I think I\'m right', 'Was it late? Yes it was!')
        voted = self.reasons_after_the_vote(*names, *plain)
        self.assertEqual(voted, {**dict.fromkeys(names, [Reason.NAME]), **dict.fromkeys(plain, [])})

    def test_a_name_one_model_capitalises_queues_the_take(self):
        self.add_takes('one')
        for model, text in ((FIRST, 'we met keller'), (SECOND, 'we met Keller'), (THIRD, 'we met keller')):
            self.heard(model, untimed(text), [])
        vote.vote_corpus(self.corpus)
        [take] = self.corpus.review_queue()
        self.assertEqual(reasons(take), [Reason.NAME])

    def test_german_capitals_are_no_names(self):
        self.assertEqual(self.reasons_after_the_vote('wir öffnen die Tür', 'Die Tür ist auf', language='de'),
                         {'wir öffnen die Tür': [], 'Die Tür ist auf': []})

    def test_a_capital_inside_a_german_word_is_a_technical_term(self):
        self.assertEqual(self.reasons_after_the_vote('wo ist mein iPhone', language='de'),
                         {'wo ist mein iPhone': [Reason.NAME]})

    def reported(self, *languages):
        self.add_takes('one')
        for model in (FIRST, SECOND, THIRD):
            self.heard(model, untimed('all clear'), [])
        for model, language in zip((FIRST, SECOND, THIRD), languages):
            output = self.corpus.take('one').state.model_outputs[model]
            self.corpus.save_model_output('one', model, output, reported_language=language)
        vote.vote_corpus(self.corpus)
        return [reasons(take) for take in self.corpus.takes()]

    def test_a_model_reporting_another_language_than_the_take_record_queues_the_take(self):
        self.assertEqual(self.reported(None, 'de', 'en'), [[Reason.LANGUAGE_MISMATCH]])

    def test_the_reported_language_of_the_take_record_is_no_mismatch(self):
        self.assertEqual(self.reported('en', 'EN', None), [[]])

    def test_a_date_without_a_number_queues_the_take(self):
        voted = self.reasons_after_the_vote('wir sehen uns im März', 'bis Freitag', 'bis morgen', language='de')
        self.assertEqual(voted, {'wir sehen uns im März': [Reason.DATE], 'bis Freitag': [Reason.DATE],
                                 'bis morgen': []})

    def test_an_english_date_without_a_number_queues_the_take(self):
        voted = self.reasons_after_the_vote('Monday works', 'september was fine', 'you may go', 'we march on')
        self.assertEqual(voted, {'Monday works': [Reason.DATE], 'september was fine': [Reason.DATE],
                                 'you may go': [], 'we march on': []})

    def test_a_unit_without_a_number_queues_the_take(self):
        units = ('price per kilometre', 'a few minutes', 'paid in euros', 'what percent', 'some megabytes')
        plain = ('a long way', 'give me the key')
        voted = self.reasons_after_the_vote(*units, *plain)
        self.assertEqual(voted, {**dict.fromkeys(units, [Reason.UNIT]), **dict.fromkeys(plain, [])})

    def test_a_unanimous_take_matching_the_dictionary_is_queued(self):
        matches = ('wir fragen keller morgen', 'die strasse ist frei', 'mit sherpa onnx gehts', 'starte jetzt sherpaonnx')
        plain = ('wir fragen morgen', 'im kellergeschoss')
        voted = self.reasons_after_the_vote(*matches, *plain, language='de',
                                            dictionary=['Frau Keller', 'Straße', 'sherpa-onnx'])
        self.assertEqual(voted, {**dict.fromkeys(matches, [Reason.DICTIONARY]), **dict.fromkeys(plain, [])})

    def test_german_number_words_are_numbers_and_articles_are_not(self):
        numbers = ('wir sind zu dritt und null', 'der erste versuch', 'die zwanzigste runde', 'eins nach dem anderen',
                   'tausende leute', 'eine million gründe', 'eine halbe stunde', 'fünfundzwanzig leute')
        plain = ('ein haus und eine tür', 'erst dann', 'wir warten darauf')
        voted = self.reasons_after_the_vote(*numbers, *plain, language='de')
        self.assertEqual({text for text, found in voted.items() if Reason.NUMBER in found}, set(numbers))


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
    def disputed_after_the_vote(self, cases):
        names = [f'{number:03}' for number in range(len(cases))]
        for language in sorted({language for language, _ in cases}):
            self.add_takes(*[name for name, case in zip(names, cases) if case[0] == language],
                           record={'language': language})
        for position, model in enumerate((FIRST, SECOND, THIRD)):
            self.heard(model, *[segment for _, texts in cases for segment in (untimed(texts[position]), [])])
        vote.vote_corpus(self.corpus)
        return [(case, Reason.DISPUTED in reasons(take)) for case, take in zip(cases, self.corpus.takes())]

    def with_one_dissenter(self, pairs):
        return [(language, [dissent if model == position else majority for model in range(3)])
                for language, majority, dissent in pairs
                for position in range(3)]

    def test_a_dissenter_in_any_position_keeps_a_take_from_being_accepted(self):
        voted = self.disputed_after_the_vote(self.with_one_dissenter(DIFFERENT))
        self.assertEqual([case for case, disputed in voted if not disputed], [])

    def test_only_the_listed_differences_are_ignored(self):
        voted = self.disputed_after_the_vote(self.with_one_dissenter(ALIKE))
        self.assertEqual([case for case, disputed in voted if disputed], [])

    def test_random_takes_are_disputed_exactly_when_more_than_the_writing_differs(self):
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
        voted = self.disputed_after_the_vote([(language, texts) for language, texts, _ in cases])
        self.assertEqual([texts for (_, texts, differs), (_, disputed) in zip(cases, voted)
                          if disputed != differs], [])


REMOVED = 'cohere-transcribe-03-2026-int8'


class KnownModelTests(CorpusWorkspace):
    def heard_by(self, *models):
        for model in models:
            replay = ReplayModel(*[segment for _ in self.corpus.take_ids() for segment in (timed('all clear'), [])])
            replay.name = model
            run.run_corpus(self.corpus, lambda pcm: HALVES, replay)

    def test_an_output_under_a_name_the_vote_does_not_know_is_ignored_named_and_kept(self):
        self.add_takes('one')
        self.heard_by(cohere.Cohere.name, openrouter.MODEL, REMOVED)
        summary = vote.vote_corpus(self.corpus)
        [take] = self.corpus.review_queue()
        self.assertEqual((summary.accepted, summary.ignored), (0, (REMOVED,)))
        self.assertEqual(reasons(take), [Reason.MISSING_OUTPUT])
        self.assertEqual(list(take.state.model_outputs), [cohere.Cohere.name, openrouter.MODEL, REMOVED])

    def test_a_take_only_unknown_models_heard_is_not_transcribed(self):
        self.add_takes('one')
        self.heard_by(REMOVED)
        summary = vote.vote_corpus(self.corpus)
        self.assertEqual((summary.queued, summary.unheard, self.corpus.review_queue()), (0, 1, []))

    def test_the_report_names_each_ignored_model_once(self):
        self.add_takes('one', 'two')
        self.heard_by(cohere.Cohere.name, REMOVED)
        status, output = captured(vote.main, ['--no-dictionary'], corpus=self.folder)
        self.assertEqual((status, output.count(REMOVED)), (0, 1))
        self.assertIn('Ignored, stored under no known Reference model: ' + REMOVED, output)
        self.assertNotIn('Ignored', captured(vote.main, ['--no-dictionary'], corpus=self.root / 'empty')[1])


class CommandTests(VoteWorkspace):
    def two_takes(self):
        self.add_takes('a', 'b')
        for model in (FIRST, SECOND, THIRD):
            self.heard(model, untimed('private words'), [], untimed('private words'), [])

    def run_command(self):
        return captured(vote.main, ['--no-dictionary'], corpus=self.folder)

    def test_the_summary_counts_takes_and_prints_no_transcript(self):
        self.two_takes()
        status, output = self.run_command()
        self.assertEqual(status, 0)
        self.assertIn('2 accepted, 0 queued for review, 0 already settled, 0 not transcribed, 0 failed', output)
        self.assertNotIn('private', output)

    def test_the_command_refuses_to_vote_until_told_about_the_dictionary(self):
        self.two_takes()
        output = io.StringIO()
        with contextlib.redirect_stderr(output), self.assertRaises(SystemExit) as stop:
            vote.main([], corpus=self.folder)
        self.assertEqual(stop.exception.code, 2)
        self.assertIn('--dictionary FILE, or --no-dictionary', output.getvalue())
        self.assertIn('accepted unseen', output.getvalue())
        self.assertEqual([take.state.reference_transcript for take in self.corpus.takes()], [None, None])
        self.assertEqual(self.corpus.review_queue(), [])

    def test_a_dictionary_and_no_dictionary_at_once_are_wrong_usage(self):
        output = io.StringIO()
        with contextlib.redirect_stderr(output), self.assertRaises(SystemExit) as stop:
            vote.main(['--no-dictionary', '--dictionary', 'terms.txt'], corpus=self.folder)
        self.assertEqual(stop.exception.code, 2)

    def test_the_dictionary_is_a_file_named_on_the_command_line(self):
        self.two_takes()
        terms = self.root / 'terms.txt'
        terms.write_text('Words\n', encoding='utf-8')
        status, output = captured(vote.main, ['--dictionary', str(terms)], corpus=self.folder)
        self.assertEqual(status, 0)
        self.assertIn('0 accepted, 2 queued for review', output)
        self.assertNotIn('private', output)

    def test_an_unreadable_dictionary_stops_the_vote_before_any_take_is_touched(self):
        self.two_takes()
        status, output = captured(vote.main, ['--dictionary', str(self.root / 'absent.txt')], corpus=self.folder)
        self.assertEqual(status, 1)
        self.assertIn('unreadable Dictionary', output)
        self.assertEqual([take.state.reference_transcript for take in self.corpus.takes()], [None, None])
        self.assertEqual(self.corpus.review_queue(), [])

    def test_a_failed_take_is_named_and_does_not_stop_the_vote(self):
        self.two_takes()
        (self.folder / 'owner/takes/a/take.json').write_text('{"take_record": ')
        status, output = self.run_command()
        self.assertEqual(status, 1)
        self.assertIn('1 accepted', output)
        self.assertIn('Failed, rerun to retry: a (JSONDecodeError)', output)

    def test_a_take_without_a_language_fails_with_a_sentence_that_says_so_and_the_rest_are_voted(self):
        self.two_takes()
        (self.folder / 'owner/takes/a/app.json').write_text('{"text": "made up words"}')
        status, output = self.run_command()
        self.assertEqual(status, 1)
        self.assertIn('1 accepted', output)
        self.assertIn('Failed, rerun to retry: a (its Take record names no language, de or en)', output)
        self.assertIsNone(self.corpus.take('a').state.reference_transcript)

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
