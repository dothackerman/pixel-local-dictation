from reference_transcripts import vote
from reference_transcripts.review import AgreedText, Alternative
from reference_transcripts.test_vote import FIRST, SECOND, THIRD, VoteWorkspace, untimed
from review_page import page

AT = '2026-12-23T08:00:00+01:00'


class PageWorkspace(VoteWorkspace):
    def said(self, take, first, second=None, third=None):
        self.add_takes(take)
        for model, text in ((FIRST, first), (SECOND, second), (THIRD, third)):
            self.heard(model, untimed(first if text is None else text), [])
        vote.vote_corpus(self.corpus)

    def transcript(self, take='one'):
        return self.corpus.take(take).state.reference_transcript

    def decide(self, take='one', seconds=4.0, **form):
        view = page.view(self.corpus, take)
        return page.decide(self.corpus, take, {'action': 'accept', 'version': view.version, **form}, seconds, AT)


class DecisionTests(PageWorkspace):
    def test_a_disputed_take_shows_the_majority_first_and_chosen(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        view = page.view(self.corpus, 'one')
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
        _, slot = page.view(self.corpus, 'one').parts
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
        self.assertEqual(page.pending(self.corpus), [page.Item('one', 'review')])

    def test_a_decision_on_a_page_the_vote_has_since_changed_stores_nothing(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        stale = page.view(self.corpus, 'one').version
        self.assertEqual(page.decide(self.corpus, 'one', {'action': 'accept', 'version': 'old' + stale}, 1, AT),
                         page.STALE)
        self.assertIsNone(self.transcript())

    def reviews(self, take='one'):
        return self.corpus.take(take).state.owner_reviews

    def test_every_decision_records_the_time_it_took_on_the_take(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide(action='next', seconds=12.5)
        self.decide(seconds=4)
        self.assertEqual(self.reviews(), [{'kind': 'skip', 'seconds': 12.5, 'at': AT},
                                          {'kind': 'review', 'seconds': 4, 'at': AT}])

    def test_a_take_left_open_counts_five_minutes_at_most(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide(seconds=3600)
        self.assertEqual(self.reviews()[0]['seconds'], 300)

    def test_a_settled_take_is_not_stored_a_second_time(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        view = page.view(self.corpus, 'one')
        self.decide()
        again = {'action': 'accept', 'version': view.version, 'slot0': '1'}
        self.assertEqual(page.decide(self.corpus, 'one', again, 1, AT), page.GONE)
        self.assertEqual(self.transcript(), 'Open the blue door.')
