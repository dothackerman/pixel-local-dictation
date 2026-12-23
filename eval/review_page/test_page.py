import json
import threading
from unittest import mock

from owner_corpus import store
from reference_transcripts import vote
from reference_transcripts.review import AgreedText, Alternative
from reference_transcripts.test_vote import FIRST, SECOND, THIRD, VoteWorkspace, untimed
from review_page import page

AT = '2026-12-23T08:00:00+01:00'


class PageWorkspace(VoteWorkspace):
    def stored(self, *names, batch='batch', **state):
        folder = self.root / batch
        for name in names:
            self.take(name, batch=folder, takeRecord={'language': 'en'})
        self.corpus.add_batch(folder)
        for name in names:
            (self.folder / 'owner/takes' / name / 'take.json').write_text(json.dumps(state))

    def said(self, take, first, second=None, third=None):
        self.add_takes(take)
        for model, text in ((FIRST, first), (SECOND, second), (THIRD, third)):
            self.heard(model, untimed(first if text is None else text), [])
        vote.vote_corpus(self.corpus)

    def transcript(self, take='one'):
        return self.corpus.take(take).state.reference_transcript

    def decide(self, take='one', seconds=4.0, **form):
        view = page.shown_take(self.corpus, take)
        return page.decide(self.corpus, take, {'action': 'accept', 'version': view.version, **form}, seconds, AT)


class DecisionTests(PageWorkspace):
    def test_a_disputed_take_shows_the_majority_first_and_chosen(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        view = page.shown_take(self.corpus, 'one')
        agreed, slot, rest = view.parts
        self.assertEqual((view.kind, agreed, rest), ('review', AgreedText('Open the'), AgreedText('door.')))
        self.assertEqual(slot.alternatives, [Alternative('blue', [FIRST, SECOND]), Alternative('new', [THIRD])])

    def test_accepting_stores_the_majority_text_as_the_reference_transcript(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide()
        self.assertEqual(self.transcript(), 'Open the blue door.')
        self.assertEqual(self.corpus.review_queue(), [])

    def test_a_chosen_alternative_is_stored_in_its_place(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide(slot0='1')
        self.assertEqual(self.transcript(), 'Open the new door.')

    def test_edited_text_replaces_the_whole_transcript(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide(slot0='1', text='  Open the\r\nblue doors. ')
        self.assertEqual(self.transcript(), 'Open the blue doors.')

    def test_text_over_silence_starts_as_deleted_and_can_be_kept(self):
        self.said('one', 'Open the door. Thanks', second='open the door', third='open the door')
        self.said('two', 'Close the window. Bye', second='close the window', third='close the window')
        _, slot = page.shown_take(self.corpus, 'one').parts
        self.assertEqual([choice.text for choice in slot.alternatives], ['', 'Thanks'])
        self.decide('one')
        self.decide('two', slot0='1')
        self.assertEqual((self.transcript('one'), self.transcript('two')), ('Open the door.', 'Close the window. Bye'))

    def test_a_choice_that_was_not_offered_stores_nothing(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        for choice in ('2', '-1', 'x'):
            with self.subTest(choice), self.assertRaises(ValueError):
                self.decide(slot0=choice)
        self.assertIsNone(self.transcript())

    def test_next_keeps_the_take_queued(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide(action='next')
        self.assertIsNone(self.transcript())
        self.assertEqual(page.pending(self.corpus), [page.PendingTake('one', store.DecisionKind.REVIEW)])

    def test_a_decision_on_a_page_the_vote_has_since_changed_stores_nothing(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        stale = page.shown_take(self.corpus, 'one').version
        self.assertEqual(page.decide(self.corpus, 'one', {'action': 'accept', 'version': 'old' + stale}, 1, AT),
                         page.Outcome.STALE)
        self.assertIsNone(self.transcript())

    def test_a_take_can_be_settled_as_nothing_said(self):
        self.said('two', 'Thank you.', third='thanks')
        self.decide('two', action='empty')
        self.assertEqual(self.transcript('two'), '')
        self.assertEqual(self.corpus.review_queue(), [])

    def test_blank_text_keeps_what_is_shown(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide(text=' \r\n ')
        self.assertEqual(self.transcript(), 'Open the blue door.')

    def test_typed_text_is_never_dropped_by_an_action_that_would_not_store_it(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        for action in ('next', 'empty'):
            with self.subTest(action):
                self.assertEqual(self.decide(action=action, text='typed words'), page.Outcome.TYPED)
                self.assertIsNone(self.transcript())
                self.assertEqual(self.corpus.take('one').state.owner_reviews, [])

    def test_nobody_else_can_settle_the_take_while_a_decision_is_being_made(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        refused = []

        def settle():
            try:
                store.OwnerCorpus(self.folder).accept_reference_transcript('one', 'from elsewhere')
            except store.CorpusError:
                refused.append(True)

        rival, real = threading.Thread(target=settle), page.compose

        def compose(*arguments):
            rival.start()
            rival.join(0.2)
            return real(*arguments)

        with mock.patch.object(page, 'compose', compose):
            self.assertEqual(self.decide(), page.Outcome.STORED)
        rival.join(10)
        self.assertEqual((self.transcript(), refused), ('Open the blue door.', [True]))

    def reviews(self, take='one'):
        return self.corpus.take(take).state.owner_reviews

    def test_every_decision_records_the_time_it_took_on_the_take(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide(action='next', seconds=12.5)
        self.decide(seconds=4)
        self.assertEqual(self.reviews(), [store.OwnerDecision(store.DecisionKind.SKIP, 12.5, AT),
                                          store.OwnerDecision(store.DecisionKind.REVIEW, 4, AT)])

    def test_no_decision_counts_more_than_an_hour(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide(seconds=28800)
        self.assertEqual(self.reviews()[0].seconds, 3600)

    def test_a_settled_take_is_not_stored_a_second_time(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        view = page.shown_take(self.corpus, 'one')
        self.decide()
        again = {'action': 'accept', 'version': view.version, 'slot0': '1'}
        self.assertEqual(page.decide(self.corpus, 'one', again, 1, AT), page.Outcome.GONE)
        self.assertEqual(self.transcript(), 'Open the blue door.')
