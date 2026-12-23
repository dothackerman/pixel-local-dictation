import contextlib
import io
import os
import subprocess
import sys
from pathlib import Path

from owner_corpus.test_store import recorded_writes
from reference_transcripts import run, sherpa, vote
from reference_transcripts.test_run import HALVES, CorpusWorkspace, ReplayModel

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
        return take.state.review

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
        return [(part['start'], part['end']) for part in self.review() if 'alternatives' in part]

    def test_a_slot_the_first_model_cannot_time_takes_the_second_clock(self):
        self.add_takes('one')
        self.heard(FIRST, untimed('open the red door'), [])
        self.heard(SECOND, timed('open the blue door'), [])
        self.heard(THIRD, timed('open the blue door', 0.125), [])
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.03125, 0.046875)])

    def test_a_slot_no_output_can_time_takes_the_span_of_its_segment(self):
        self.add_takes('one')
        self.heard(FIRST, timed('all clear'), untimed('open the red door'))
        self.heard(SECOND, timed('all clear'), untimed('open the blue door'))
        self.heard(THIRD, timed('all clear'), untimed('open the blue door'))
        vote.vote_corpus(self.corpus)
        self.assertEqual(self.spans(), [(0.25, 0.5)])

    def heard_by_all(self, *texts):
        self.add_takes('one')
        for model, text in zip((FIRST, SECOND, THIRD), texts):
            self.heard(model, timed(text), [])
        vote.vote_corpus(self.corpus)

    def alternatives(self):
        return [[(choice['text'], choice['models']) for choice in part['alternatives']] if 'alternatives' in part
                else part['text'] for part in self.review()]

    def test_a_word_only_one_model_hears_is_a_slot_timed_by_that_model(self):
        self.heard_by_all('do open', 'do not open', 'do open')
        self.assertEqual(self.alternatives(), ['do', [('', [FIRST, THIRD]), ('not', [SECOND])], 'open'])
        self.assertEqual(self.spans(), [(0.015625, 0.03125)])

    def test_neighbouring_disagreements_are_one_slot(self):
        self.heard_by_all('we are gonna leave', 'we are going to leave', 'we are gonna leave')
        self.assertEqual(self.alternatives(),
                         ['we are', [('gonna', [FIRST, THIRD]), ('going to', [SECOND])], 'leave'])

    def test_a_word_written_apart_or_together_is_agreement(self):
        self.heard_by_all('Every day.', 'everyday', 'every day')
        self.assertEqual(self.settled(), 'Every day.')

    def test_a_slot_widens_to_the_whole_of_a_word_written_apart(self):
        self.heard_by_all('see you every day', 'see you everyday', 'see you every night')
        self.assertEqual(self.alternatives(),
                         ['see you', [('every day', [FIRST, SECOND]), ('every night', [THIRD])]])

    def test_a_slot_never_splits_a_raw_word(self):
        self.heard_by_all('run 5km now', 'run 9 km now', 'run 5 kilometer now')
        self.assertEqual(self.alternatives(), ['run', [('5km', [FIRST, THIRD]), ('9 km', [SECOND])], 'now'])

    def test_fewer_than_three_outputs_are_never_accepted(self):
        self.add_takes('one')
        self.heard(FIRST, timed('All clear.'), [])
        self.heard(SECOND, timed('all clear'), [])
        summary = vote.vote_corpus(self.corpus)
        self.assertIsNone(self.settled())
        self.assertEqual((summary.accepted, summary.queued), (0, 1))
        self.assertEqual(self.review(), [{'text': 'All clear.'}])

    def assert_silence_is_disputed(self, end):
        summary = vote.vote_corpus(self.corpus)
        self.assertEqual((summary.accepted, summary.queued, self.settled()), (0, 1, None))
        self.assertEqual(self.review(), [
            {'start': 0.0, 'end': end, 'alternatives': [{'text': '', 'models': [FIRST, SECOND, THIRD]}]}])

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
        self.corpus.save_vote('one', reference_transcript='What the owner wrote.')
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
            {'text': 'Open the'},
            {'start': 0.03125, 'end': 0.046875, 'alternatives': [
                {'text': 'blue', 'models': [SECOND, THIRD]}, {'text': 'red', 'models': [FIRST]}]},
            {'text': 'door.'}])


class CommandTests(VoteWorkspace):
    def two_takes(self):
        self.add_takes('a', 'b')
        for model in (FIRST, SECOND, THIRD):
            self.heard(model, untimed('private words'), [], untimed('private words'), [])

    def run_command(self):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = vote.main([], corpus=self.folder)
        return status, output.getvalue() + errors.getvalue()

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
        with recorded_writes() as writes:
            vote.vote_corpus(self.corpus)
        self.assertTrue(writes)
        inside = self.folder.resolve()
        self.assertEqual([w for w in writes if not Path(os.fsdecode(w)).resolve().is_relative_to(inside)], [])

    def test_help_says_what_it_does_and_how_it_exits(self):
        result = subprocess.run([sys.executable, vote.__file__, '--help'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Exit status', result.stdout)
        self.assertIn('Review queue', result.stdout)
