from dataclasses import replace
from datetime import datetime

from reference_transcripts import openrouter
from review_page import render, stats
from review_page.test_page import PageWorkspace

NOW = datetime.fromisoformat('2026-12-23T09:00:00+01:00')


class StatsWorkspace(PageWorkspace):
    def statistics(self):
        return stats.statistics(self.corpus, NOW)


def decision(kind, seconds, at='2026-12-23T08:00:00+01:00', **extra):
    return {'kind': kind, 'seconds': seconds, 'at': at, **extra}


class StatsTests(StatsWorkspace):
    def test_the_review_rate_is_the_share_of_voted_takes_that_needed_the_owner(self):
        self.stored('waiting', review={'parts': [], 'reasons': ['name']})
        self.stored('reviewed', batch='b2', reference_transcript='x', owner_reviews=[decision('review', 5)])
        self.stored('agreed1', 'agreed2', batch='b3', reference_transcript='x')
        self.stored('unvoted', batch='b4')
        [one, two, three, four] = self.statistics().batches
        self.assertEqual([(batch.needed_owner, batch.voted, batch.takes) for batch in (one, two, three, four)],
                         [(1, 1, 1), (1, 1, 1), (0, 2, 2), (0, 0, 1)])

    def test_takes_waiting_for_a_language_or_left_out_for_it_are_counted_apart_from_those_not_voted_yet(self):
        for name, language in (('french', None), ('unheard', None), ('named', 'fr'), ('unvoted', 'en')):
            self.take(name, **({'takeRecord': {'language': language}} if language else {}))
        self.corpus.add_batch(self.batch)
        self.corpus.save_heard_language('french', 'French')
        statistics = self.statistics()
        [batch] = statistics.batches
        self.assertEqual((batch.takes, batch.voted, batch.waiting, batch.left_out), (4, 0, 1, 2))
        self.assertIn('0 of 0, 1 not voted yet, 1 waiting for a model to hear the language, 2 left out for their '
                      'language', render.stats_page(statistics, 0))

    def test_the_spot_check_outcome_of_a_batch(self):
        self.stored('held', reference_transcript='x', owner_reviews=[decision('spot-check', 3, words_changed=False)])
        self.stored('wrong', batch='b2', reference_transcript='x',
                    owner_reviews=[decision('spot-check', 3, words_changed=True)])
        self.stored('open', batch='b3', reference_transcript='x')
        self.assertEqual([(batch.spot_wanted, batch.spot_checked, batch.spot_wrong)
                          for batch in self.statistics().batches], [(1, 1, 0), (1, 1, 1), (1, 0, 0)])

    def test_review_time_per_batch_and_this_week_against_ten_minutes(self):
        self.stored('one', 'two', owner_reviews=[decision('skip', 30), decision('review', 90)],
                    reference_transcript='x')
        self.stored('old', batch='b2', reference_transcript='x',
                    owner_reviews=[decision('review', 200, at='2026-12-20T23:00:00+01:00'),
                                   decision('skip', 1, at='2026-12-20T23:30:00+00:00')])
        result = self.statistics()
        self.assertEqual([batch.review_seconds for batch in result.batches], [240, 201])
        self.assertEqual((result.week_seconds, result.target_seconds), (241, 600))

    def test_the_stats_page_shows_the_target_the_stats_carry(self):
        self.stored('one')
        statistics = replace(self.statistics(), target_seconds=1200)
        shown = render.stats_page(statistics, 0)
        self.assertEqual(shown.count('of 20:00'), 2)
        self.assertNotIn('10:00', shown)

    def test_mistral_minutes_and_cost_of_a_batch(self):
        cost = {'audio_minutes': 0.5, 'cost': 0.002, 'currency': 'USD'}
        self.stored('one', 'two', hosted_costs=[cost])
        self.stored('before', model_outputs={openrouter.MODEL: {'normalised': []}}, batch='b2')
        first, second = self.statistics().batches
        self.assertEqual((first.mistral_minutes, first.mistral_cost, first.mistral_unrecorded),
                         (1.0, {'USD': 0.004}, 0))
        self.assertEqual((second.mistral_minutes, second.mistral_cost, second.mistral_unrecorded), (0, {}, 1))

    def test_a_batch_names_the_hosted_audio_whose_cost_was_not_reported(self):
        unreported = {'audio_minutes': 0.5, 'reported_seconds': None, 'cost': None, 'currency': 'USD',
                      'unreported_seconds': 30}
        self.stored('one', hosted_costs=[unreported])
        self.stored('two', batch='b2', hosted_costs=[unreported, {**unreported, 'cost': 0.002,
                                                                 'unreported_seconds': 0}])
        statistics = self.statistics()
        self.assertEqual([(batch.mistral_cost, batch.mistral_unreported_seconds) for batch in statistics.batches],
                         [({}, 30), ({'USD': 0.002}, 30)])
        shown = render.stats_page(statistics, 0)
        self.assertIn('0.50 min<br>cost not reported for 30 s', shown)
        self.assertIn('1.00 min, 0.0020 USD<br>cost not reported for 30 s', shown)
        self.assertIn('OpenRouter', shown)

    def test_the_real_time_factor_of_each_local_model_of_a_batch(self):
        self.stored('one', model_outputs={'local': {'run_seconds': 3.0, 'audio_seconds': 4.0},
                                          openrouter.MODEL: {}})
        self.stored('two', batch='b2', model_outputs={'local': {'run_seconds': 1.0, 'audio_seconds': 4.0}})
        self.stored('before', batch='b3', model_outputs={'local': {}})
        first, second, third = self.statistics().batches
        self.assertEqual(first.speeds, {'local': stats.Speed(0.75, 0)})
        self.assertEqual(second.speeds, {'local': stats.Speed(0.25, 0)})
        self.assertEqual(third.speeds, {'local': stats.Speed(None, 1)})
