from owner_corpus import store
from reference_transcripts.test_run import CorpusWorkspace, ReplayModel, captured, run_main


class CollectedTakeRecordTests(CorpusWorkspace):
    def test_an_added_take_is_transcribed_in_the_language_of_the_take_record_in_its_sidecar(self):
        self.take('one', takeRecord={'language': 'de', 'outcome': 'stop'})
        captured(store.main, ['add', str(self.batch)], corpus=self.folder)
        model = ReplayModel([('Fünf', None, None)], [])
        status, output, _ = run_main(self.folder, model)
        self.assertEqual(status, 0)
        self.assertIn('1 transcribed, 0 already done, 0 skipped, 0 failed', output)
        self.assertEqual([language for _, language in model.calls], ['de', 'de'])
