from review_page import page
from review_page.test_page import AT, PageWorkspace

SAID = 'open the blue door'


class SpotCheckTests(PageWorkspace):
    def auto_accepted(self, *names, batch='batch'):
        folder = self.root / batch
        for name in names:
            self.take(name, batch=folder)
        self.corpus.add_batch(folder)
        for name in names:
            path = self.folder / 'owner/takes' / name / 'take.json'
            path.write_text('{"take_record": {"language": "en"}, "reference_transcript": "' + SAID + '"}')

    def offered(self):
        return [item.take_id for item in page.pending(self.corpus) if item.kind == 'spot-check']

    def check(self, take_id, **form):
        view = page.shown_take(self.corpus, take_id)
        return page.decide(self.corpus, take_id, {'action': 'accept', 'version': view.version, **form}, 3, AT)

    def test_one_in_ten_auto_accepted_takes_of_a_batch_is_offered_and_at_least_one(self):
        for count, expected in ((0, 0), (1, 1), (10, 1), (11, 2), (25, 3)):
            with self.subTest(count):
                self.setUp()
                if count:
                    self.auto_accepted(*(f'take{number:02}' for number in range(count)))
                self.assertEqual(len(self.offered()), expected)

    def test_every_batch_has_its_own_sample(self):
        self.auto_accepted('a', 'b', batch='first')
        self.auto_accepted('c', 'd', batch='second')
        first, second = self.offered()
        self.assertIn(first, ('a', 'b'))
        self.assertIn(second, ('c', 'd'))

    def test_a_checked_take_is_not_offered_again_and_no_other_takes_its_place(self):
        self.auto_accepted(*(f'take{number:02}' for number in range(10)))
        [chosen] = self.offered()
        self.check(chosen)
        self.assertEqual(self.offered(), [])

    def stored(self):
        state = self.corpus.take('one').state
        [decision] = state.owner_reviews
        return state.reference_transcript, decision.words_changed

    def test_accepting_a_spot_check_records_that_the_agreement_held(self):
        self.auto_accepted('one')
        view = page.shown_take(self.corpus, 'one')
        self.assertEqual((view.kind, view.parts, view.reasons), ('spot-check', [page.AgreedText(SAID)], []))
        self.check('one')
        self.assertEqual(self.stored(), (SAID, False))

    def test_punctuation_and_casing_the_owner_types_are_stored_without_counting_as_wrong_words(self):
        self.auto_accepted('one')
        self.check('one', text='Open the blue door!')
        self.assertEqual(self.stored(), ('Open the blue door!', False))

    def test_a_spot_check_the_owner_corrects_replaces_the_reference_transcript(self):
        self.auto_accepted('one')
        self.check('one', text='open the new door')
        self.assertEqual(self.stored(), ('open the new door', True))

    def test_a_spot_check_can_be_settled_as_nothing_said(self):
        self.auto_accepted('one')
        self.check('one', action='empty')
        self.assertEqual(self.stored(), ('', True))

    def test_a_reviewed_take_is_never_spot_checked(self):
        self.said('one', 'Open the blue door.', third='open the new door')
        self.decide()
        self.assertEqual(page.pending(self.corpus), [])
