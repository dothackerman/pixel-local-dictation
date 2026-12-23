from collections import Counter


def each_take(corpus, step):
    outcomes, failed = {}, []
    for take_id in corpus.take_ids():
        try:
            outcomes[take_id] = step(corpus.take(take_id))
        except Exception as error:
            failed.append((take_id, type(error).__name__))
    return outcomes, Counter(outcomes.values()), tuple(failed)


def report_failures(failed):
    if failed:
        print('Failed, rerun to retry: ' + ', '.join(f'{name} ({kind})' for name, kind in failed))
    return 1 if failed else 0
