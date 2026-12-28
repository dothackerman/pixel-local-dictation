from datetime import datetime
from html import escape
from urllib.parse import quote

from owner_corpus.store import DecisionKind
from review_page import page

NOTHING = '∅'


def take_url(take_id):
    return '/take/' + quote(take_id, safe='')


def _audio_url(take_id):
    return '/audio/' + quote(take_id, safe='')


def clock_time(seconds):
    minutes, seconds = divmod(round(seconds), 60)
    return f'{minutes}:{seconds:02}'


def week_line(statistics):
    seconds, target = statistics.week_seconds, statistics.target_seconds
    verdict = 'within the target' if seconds <= target else 'over the target'
    return f'This week: {clock_time(seconds)} of {clock_time(target)} review time, {verdict}'


def _document(title, body):
    return ('<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{title}</title><link rel="stylesheet" href="/review.css">'
            f'<script src="/review.js" defer></script></head>\n<body>{body}</body></html>\n')


def not_stored_page(reason, typed):
    kept = (f'<p><label for="kept">What you typed, to copy</label>\n'
            f'<textarea id="kept" rows="3" readonly autofocus>\n{escape(typed)}</textarea></p>\n'
            if typed.split() else '')
    return _document('Not stored', f"""
<main>
<h1>Not stored</h1>
{_refusal(reason)}
{kept}<p><a href="/">Go on to what is left</a></p>
</main>""")


def _refusal(reason):
    return f'<p role="alert">Not stored: {escape(reason)}.</p>'


def take_page(take_id, shown, language, left, statistics, active, refused=None, typed=''):
    parts, slots = [], []
    count = sum(isinstance(part, page.DisputedSlot) for part in shown.parts)
    for part in shown.parts:
        if isinstance(part, page.AgreedText):
            parts.append(f'<span>{escape(part.text)}</span>')
            continue
        number = len(slots)
        chosen = part.alternatives[0].text
        parts.append(f'<mark id="mark{number}" data-text="{escape(chosen)}">{escape(chosen) or NOTHING}</mark>')
        slots.append(_slot(take_id, number, count, part))
    spot = shown.kind == DecisionKind.SPOT_CHECK
    heading = 'Spot-check: the three models agreed. Is this what you said?' if spot else 'Is this what you said?'
    why = f'<p>Why: {escape(", ".join(shown.reasons))}</p>' if shown.reasons else ''
    notice = _refusal(refused) if refused else ''
    return _document('Review', f"""
<header><p>{left} left · {week_line(statistics)} · <a href="/stats">Stats <kbd>s</kbd></a></p></header>
<main>
<h1>{heading}</h1>
{notice}{why}
<p><audio controls preload="auto" id="whole" src="{_audio_url(take_id)}" aria-label="The whole take"></audio>
<kbd>a</kbd></p>
<p class="transcript" lang="{escape(language)}">{' '.join(parts)}</p>
<form method="post" action="{take_url(take_id)}">
<input type="hidden" name="version" value="{shown.version}">
<input type="hidden" name="active" value="{active}">
{''.join(slots)}<p><label for="text">Own text, replaces everything. Leave empty to keep the above.
<kbd>e</kbd> edit, <kbd>Esc</kbd> leave, <kbd>Ctrl</kbd>+<kbd>Enter</kbd> accept</label>
<textarea id="text" name="text" rows="3" lang="{escape(language)}">
{escape(typed)}</textarea></p>
<p><button name="action" value="accept"{'' if slots else ' autofocus'}>Accept <kbd>Enter</kbd></button>
<button name="action" value="empty">Nothing was said <kbd>x</kbd></button>
<button name="action" value="next">Next <kbd>n</kbd></button></p>
</form>
<p><kbd>1</kbd>–<kbd>9</kbd> choose, <kbd>j</kbd> <kbd>k</kbd> next or previous Disputed slot and play it,
<kbd>p</kbd> play this Disputed slot</p>
</main>""")


def _slot(take_id, number, count, slot):
    choices = []
    for index, choice in enumerate(slot.alternatives):
        chosen = ' checked' + (' autofocus' if number == 0 else '') if index == 0 else ''
        text = escape(choice.text) if choice.text else NOTHING + ' (nothing: delete)'
        models = f'{len(choice.models)} model' + ('s' if len(choice.models) != 1 else '')
        choices.append(f'<label><input type="radio" name="slot{number}" value="{index}" '
                       f'data-text="{escape(choice.text)}"{chosen}> <kbd>{index + 1}</kbd> '
                       f'<span>{text}</span> <small>{models}</small></label>\n')
    source = f'{_audio_url(take_id)}?start={slot.start}&amp;end={slot.end}'
    return (f'<fieldset><legend>Disputed {number + 1} of {count}, {slot.start:.1f}–{slot.end:.1f} s</legend>\n'
            f'<audio controls preload="none" src="{source}" aria-label="Disputed slot {number + 1}"></audio>\n'
            f'{"".join(choices)}</fieldset>\n')


def stats_page(statistics, left):
    rows = ''.join(_row(batch, statistics.target_seconds) for batch in statistics.batches)
    back = f'<a href="/" autofocus>Back to review, {left} left <kbd>r</kbd></a>' if left else 'Nothing left to review.'
    return _document('Review stats', f"""
<main>
<h1>Stats</h1>
<p>{back}</p>
<p>{week_line(statistics)}</p>
<table>
<caption>Per batch, one added folder each</caption>
<thead><tr><th scope="col">Batch</th><th scope="col">Takes</th><th scope="col">Review rate</th>
<th scope="col">Spot-check</th><th scope="col">Mistral via OpenRouter</th>
<th scope="col">Local speed (real-time factor)</th><th scope="col">Review time</th></tr></thead>
<tbody>{rows}</tbody>
</table>
<p>Real-time factor: transcription time divided by audio time, lower is faster.
Review time counts while the page is visible, and stops after
{page.IDLE_AFTER_SECONDS} s without a key or pointer event.</p>
</main>""")


def _row(batch, target):
    name = 'not recorded' if batch.name is None else (
        f'{escape(batch.name)}, added {datetime.fromisoformat(batch.added):%Y-%m-%d %H:%M}')
    cells = (str(batch.takes), _rate(batch), _spot_check(batch), _mistral(batch), _speeds(batch),
             f'{clock_time(batch.review_seconds)} of {clock_time(target)} a week')
    return f'<tr><th scope="row">{name}</th>' + ''.join(f'<td>{cell}</td>' for cell in cells) + '</tr>\n'


def _rate(batch):
    share = f' ({batch.needed_owner / batch.voted:.0%})'.replace('%', ' %') if batch.voted else ''
    apart = ((batch.takes - batch.voted - batch.waiting - batch.left_out, 'not voted yet'),
             (batch.waiting, 'waiting for a model to hear the language'),
             (batch.left_out, 'left out for their language'))
    others = ''.join(f', {count} {why}' for count, why in apart if count)
    return f'{batch.needed_owner} of {batch.voted}{share}{others}'


def _spot_check(batch):
    return f'{batch.spot_checked} of {batch.spot_wanted} checked, {batch.spot_wrong} wrong'


def _mistral(batch):
    lines = []
    if batch.mistral_minutes:
        costs = ', '.join(f'{cost:.4f} {escape(currency)}' for currency, cost in batch.mistral_cost.items())
        lines.append(f'{batch.mistral_minutes:.2f} min{", " if costs else ""}{costs}')
    if batch.mistral_unreported_seconds:
        lines.append(f'cost not reported for {batch.mistral_unreported_seconds:.0f} s')
    if batch.mistral_unrecorded:
        lines.append(f'cost not recorded for {batch.mistral_unrecorded}')
    return '<br>'.join(lines) or 'nothing sent'


def _speeds(batch):
    lines = []
    for model, speed in batch.speeds.items():
        factor = 'not recorded' if speed.real_time_factor is None else f'{speed.real_time_factor:.2f}'
        untimed = f', {speed.untimed} not timed' if speed.untimed and speed.real_time_factor is not None else ''
        lines.append(f'{escape(model)}: {factor}{untimed}')
    return '<br>'.join(lines) or 'not recorded'
