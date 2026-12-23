import json
import os
import subprocess
import sys
from unittest import mock

from reference_transcripts import cohere, mistral, run, vote, voters
from reference_transcripts.review import DisputedSlot, Reason, restore
from reference_transcripts.test_run import HALVES, CorpusWorkspace, ReplayModel, captured
from reference_transcripts.test_vote import timed, untimed

COHERE, HOSTED = cohere.MODEL, mistral.MODEL
QWEN, WHISPER, VOXTRAL_MINI = 'Qwen3-ASR-1.7B', 'whisper-large-v3', 'Voxtral-Mini-3B-2507'


class SlotWorkspace(CorpusWorkspace):
    def heard(self, model, text='all clear', start=0.0):
        words = untimed(text) if start is None else timed(text, start)
        replay = ReplayModel(*[segment for _ in self.corpus.take_ids() for segment in (words, [])])
        replay.name = model
        run.run_corpus(self.corpus, lambda pcm: HALVES, replay)

    def voted(self):
        [take] = self.corpus.takes()
        return take.state.voters

    def queued_for(self):
        [take] = self.corpus.review_queue()
        return restore(take.state.review).reasons

    def spans(self):
        [take] = self.corpus.review_queue()
        return [(part.start, part.end) for part in restore(take.state.review).parts if isinstance(part, DisputedSlot)]

    def configure(self, **slots):
        (self.folder / 'voters.json').write_text(json.dumps(slots))

    def vote(self):
        return captured(vote.main, ['--no-dictionary'], corpus=self.folder)

    def untouched(self):
        return [take.state.reference_transcript or take.state.review for take in self.corpus.takes()]


class ConfigTests(SlotWorkspace):
    def test_a_config_with_two_whisper_lineage_voters_is_refused_before_any_take_is_touched(self):
        self.add_takes('one')
        for model in (WHISPER, QWEN, HOSTED):
            self.heard(model)
        self.configure(cohere='whisper')
        status, output = self.vote()
        self.assertEqual((status, self.untouched()), (1, [None]))
        self.assertIn('The vote failed: voters.json makes whisper-large-v3 and voxtral-small-transcribe-3-0 vote '
                      'together, and both are whisper-lineage.', output)

    def test_a_config_that_puts_whisper_in_both_local_slots_names_the_pair(self):
        self.add_takes('one')
        self.configure(cohere='whisper', qwen='whisper')
        status, output = self.vote()
        self.assertEqual(status, 1)
        self.assertIn('whisper-large-v3 and whisper-large-v3 vote together', output)

    def test_the_lineage_of_a_model_is_the_one_value_that_decides(self):
        self.add_takes('one')
        for model in (WHISPER, QWEN, HOSTED):
            self.heard(model)
        self.configure(cohere='whisper')
        with mock.patch.dict(voters.LINEAGES, {HOSTED: 'its-own'}):
            status, _ = self.vote()
        self.assertEqual((status, self.voted()), (0, [WHISPER, QWEN, HOSTED]))

    def test_a_config_that_cannot_be_meant_is_refused(self):
        self.add_takes('one')
        self.heard(COHERE)
        cases = ((b'{', 'no readable JSON object in'), (b'[]', 'no readable JSON object in'),
                 (b'{"voxtral": "whisper"}', 'names no slot "voxtral", the slots are cohere, qwen, mistral'),
                 (b'{"cohere": "voxtral-mini"}', 'can only set "cohere" to whisper, its fallbacks'),
                 (b'{"mistral": ["whisper"]}', 'can only set "mistral" to whisper or voxtral-mini, its fallbacks'))
        for content, sentence in cases:
            with self.subTest(content):
                (self.folder / 'voters.json').write_bytes(content)
                status, output = self.vote()
                self.assertEqual((status, self.untouched()), (1, [None]))
                self.assertIn(sentence, output)


    def test_help_names_the_slots_their_fallbacks_and_the_config(self):
        result = subprocess.run([sys.executable, vote.__file__, '--help'], capture_output=True, text=True,
                                env={**os.environ, 'COLUMNS': '1000'})
        text = ' '.join(result.stdout.split())
        for stated in ('mistral (voxtral-small-transcribe-3-0, falling back to whisper or voxtral-mini)',
                       'cohere (cohere-transcribe-2.0, falling back to whisper)', 'corpus/voters.json',
                       '{"mistral": "voxtral-mini"}'):
            self.assertIn(stated, text)


class VoterTests(SlotWorkspace):
    def test_without_a_config_the_three_primaries_vote_and_the_accepted_take_names_them(self):
        self.add_takes('one')
        for model in (COHERE, QWEN, HOSTED):
            self.heard(model)
        for fallback in (WHISPER, VOXTRAL_MINI):
            self.heard(fallback, 'something else')
        status, output = self.vote()
        [take] = self.corpus.takes()
        self.assertEqual((status, take.state.reference_transcript, self.voted()),
                         (0, 'all clear', [COHERE, QWEN, HOSTED]))
        self.assertNotIn('Ignored', output)

    def test_a_queued_take_names_the_models_that_voted(self):
        self.add_takes('one')
        self.heard(COHERE)
        self.heard(QWEN)
        self.heard(HOSTED, 'something else')
        self.vote()
        self.assertEqual((len(self.corpus.review_queue()), self.voted()), (1, [COHERE, QWEN, HOSTED]))

    def test_the_fallback_of_the_hosted_slot_votes_on_a_take_mistral_has_no_output_for(self):
        self.add_takes('one')
        for model in (COHERE, QWEN, WHISPER, VOXTRAL_MINI):
            self.heard(model)
        self.vote()
        [take] = self.corpus.takes()
        self.assertEqual((take.state.reference_transcript, self.voted()), ('all clear', [COHERE, QWEN, VOXTRAL_MINI]))

    def test_the_config_puts_a_fallback_ahead_of_the_primary(self):
        self.add_takes('one')
        for model in (COHERE, QWEN, WHISPER):
            self.heard(model)
        self.heard(HOSTED, 'something else')
        self.configure(mistral='whisper')
        self.vote()
        [take] = self.corpus.takes()
        self.assertEqual((take.state.reference_transcript, self.voted()), ('all clear', [COHERE, QWEN, WHISPER]))

    def test_a_configured_fallback_without_output_leaves_the_slot_empty(self):
        self.add_takes('one')
        for model in (COHERE, QWEN, HOSTED, WHISPER):
            self.heard(model)
        self.configure(mistral='voxtral-mini')
        self.vote()
        self.assertEqual((self.queued_for(), self.voted()), ([Reason.MISSING_OUTPUT], [COHERE, QWEN]))

    def test_a_take_only_two_whisper_lineage_models_could_complete_is_queued_as_missing_output(self):
        self.add_takes('one')
        for model in (QWEN, HOSTED, WHISPER):
            self.heard(model)
        self.vote()
        self.assertEqual((self.queued_for(), self.voted()), ([Reason.MISSING_OUTPUT], [QWEN, HOSTED]))

    def test_with_the_first_local_slot_on_whisper_its_times_are_the_base_clock(self):
        self.add_takes('one')
        self.heard(QWEN, 'open the blue door', start=0.125)
        self.heard(WHISPER, 'open the red door')
        self.vote()
        self.assertEqual((self.spans(), self.voted()), ([(0.03125, 0.046875)], [WHISPER, QWEN]))

    def test_whisper_in_the_second_local_slot_is_the_second_clock(self):
        self.add_takes('one')
        self.heard(COHERE, 'open the red door', start=None)
        self.heard(WHISPER, 'open the blue door', start=0.125)
        self.vote()
        self.assertEqual((self.spans(), self.voted()), ([(0.15625, 0.171875)], [COHERE, WHISPER]))

    def test_whisper_in_the_hosted_slot_is_no_clock(self):
        self.add_takes('one')
        self.heard(COHERE, 'open the red door', start=None)
        self.heard(QWEN, 'open the blue door', start=None)
        self.heard(WHISPER, 'open the blue door')
        self.vote()
        self.assertEqual((self.spans(), self.voted()), ([(0.0, 0.25)], [COHERE, QWEN, WHISPER]))


if __name__ == '__main__':
    unittest.main()
