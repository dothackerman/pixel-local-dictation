from dataclasses import dataclass
from datetime import datetime

from owner_corpus.store import DecisionKind, LanguageState
from reference_transcripts import openrouter
from review_page import page

WEEKLY_TARGET_SECONDS = 600


@dataclass(frozen=True)
class Speed:
    real_time_factor: float | None
    untimed: int


@dataclass(frozen=True)
class BatchStats:
    name: str | None
    added: str | None
    takes: int
    needed_owner: int
    voted: int
    spot_wanted: int
    spot_checked: int
    spot_wrong: int
    review_seconds: float
    mistral_minutes: float
    mistral_cost: dict
    mistral_unrecorded: int
    mistral_unreported_seconds: float
    speeds: dict
    waiting: int
    left_out: int


@dataclass(frozen=True)
class Stats:
    batches: list
    week_seconds: float
    target_seconds: int = WEEKLY_TARGET_SECONDS


def statistics(corpus, now):
    takes = {take.id: take for take in corpus.takes()}
    batches = [_batch(batch, [takes[take_id] for take_id in batch.take_ids]) for batch in corpus.batches()]
    week = now.isocalendar()[:2]
    week_seconds = sum(decision.seconds for take in takes.values() for decision in take.state.owner_reviews
                       if datetime.fromisoformat(decision.at).astimezone(now.tzinfo).isocalendar()[:2] == week)
    return Stats(batches, week_seconds)


def _batch(batch, takes):
    needed = [take for take in takes if take.in_review_queue or page.decisions(take, DecisionKind.REVIEW)]
    accepted = [take for take in takes if page.auto_accepted(take)]
    checks = [check for take in accepted for check in page.decisions(take, DecisionKind.SPOT_CHECK)]
    voted = {take.id for take in (*needed, *accepted)}
    states = [take.language_state for take in takes if take.id not in voted]
    sent = [cost for take in takes for cost in take.state.hosted_costs]
    cost = {}
    for call in sent:
        if call['cost'] is not None:
            cost[call['currency']] = cost.get(call['currency'], 0) + call['cost']
    return BatchStats(
        batch.name, batch.added, len(takes), len(needed), len(needed) + len(accepted),
        page.spot_check_size(len(accepted)), len(checks), sum(check.words_changed for check in checks),
        sum(decision.seconds for take in takes for decision in take.state.owner_reviews),
        sum(call['audio_minutes'] for call in sent), cost,
        sum(openrouter.MODEL in take.state.model_outputs and not take.state.hosted_costs for take in takes),
        sum(call.get('unreported_seconds', 0) for call in sent),
        _speeds(takes), states.count(LanguageState.UNHEARD),
        states.count(LanguageState.NOT_FOUND) + states.count(LanguageState.NAMED_OTHER))


def _speeds(takes):
    speeds = {}
    models = sorted({model for take in takes for model in take.state.model_outputs} - {openrouter.MODEL})
    for model in models:
        outputs = [take.state.model_outputs[model] for take in takes if model in take.state.model_outputs]
        timed = [output for output in outputs if 'run_seconds' in output]
        audio = sum(output['audio_seconds'] for output in timed)
        factor = sum(output['run_seconds'] for output in timed) / audio if audio else None
        speeds[model] = Speed(factor, len(outputs) - len(timed))
    return speeds
