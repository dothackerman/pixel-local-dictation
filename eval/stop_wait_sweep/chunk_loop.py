def decoded(pieces, skip_silent, decode, skipped):
    return [decode(piece) if speech or not skip_silent else skipped(piece) for piece, speech in pieces]


def take_report(name, feeds, run):
    runs = [dict(run(feed), feed=feed) for feed in feeds]
    return dict(runs[0], file=name, jitter=runs[1:])
