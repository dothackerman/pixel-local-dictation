from collections import Counter

from owner_corpus import store


def each_take(corpus, step, take_ids=None):
    outcomes, failed = {}, []
    for take_id in corpus.take_ids() if take_ids is None else take_ids:
        try:
            outcomes[take_id] = step(corpus.take(take_id))
        except Exception as error:
            reason = str(error) if isinstance(error, store.MissingLanguage) else type(error).__name__
            failed.append((take_id, reason))
    return outcomes, Counter(outcomes.values()), tuple(failed)


def report_failures(failed):
    if failed:
        print('Failed, rerun to retry: ' + ', '.join(f'{name} ({kind})' for name, kind in failed))
    return 1 if failed else 0
