import argparse
import math
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from owner_corpus import store
from review_page import page, render, stats

LOOPBACK = '127.0.0.1'
PORT = 8710
LARGEST_FORM = 100_000
ASSETS = {'/review.js': 'text/javascript; charset=utf-8', '/review.css': 'text/css; charset=utf-8'}
SETTLED = 'this take is already settled'
CHANGED = 'the take changed while this page was open, listen again'
TYPED = 'there is text in the box, accept it or clear the box first'
MALFORMED = 'the form was not one of this page'
FOREIGN = 'this form was not sent by the review page'
UNUSABLE = 'the Owner corpus could not be read or written'
HEADERS = {
    'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; media-src 'self'; "
                               "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    'Cache-Control': 'no-store',
    'Cross-Origin-Resource-Policy': 'same-origin',
    'Referrer-Policy': 'same-origin',
    'X-Content-Type-Options': 'nosniff',
}
DESCRIPTION = ('The review page settles the Review queue and the spot-check sample of corpus/owner/ in your browser, '
               f'by keyboard, and shows the stats per batch. It serves {LOOPBACK} only, needs no network and stores '
               'only through the Owner corpus store. Runs until Ctrl+C.')
EXIT_STATUS = 'Exit status: 0 stopped with Ctrl+C; 1 the Owner corpus or the port could not be used; 2 wrong usage.'


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes = b''
    headers: dict = None


def _response(status, body=b'', content_type='text/plain; charset=utf-8', **headers):
    body = body.encode() if isinstance(body, str) else body
    return Response(status, body, {**HEADERS, 'Content-Type': content_type, **headers})


def _page(content, status=200):
    return _response(status, content, 'text/html; charset=utf-8')


def _redirect(location):
    return _response(303, Location=location)


class App:
    def __init__(self, corpus, port, now=lambda: datetime.now().astimezone()):
        self.corpus = corpus
        self.port = port
        self.now = now

    def handle(self, method, path, headers, body):
        hosts = (f'{LOOPBACK}:{self.port}', f'localhost:{self.port}')
        if headers.get('Host') not in hosts:
            return _response(403, 'This page answers on this laptop only.')
        address = urlsplit(path)
        section, slash, name = address.path[1:].partition('/')
        take_id = unquote(name)
        if method == 'POST':
            if headers.get('Origin') not in [f'http://{host}' for host in hosts] \
                    and headers.get('Sec-Fetch-Site') != 'same-origin':
                return self._not_stored(403, FOREIGN, _form(body).get('text', ''))
            return self._decide(take_id, body) if section == 'take' else _response(404, 'No such page.')
        if address.path == '/':
            waiting = page.pending(self.corpus)
            return _redirect(render.take_url(waiting[0].take_id) if waiting else '/stats')
        if address.path == '/stats':
            statistics = stats.statistics(self.corpus, self.now())
            return _page(render.stats_page(statistics, len(page.pending(self.corpus))))
        if address.path in ASSETS:
            return _response(200, Path(__file__).with_name(address.path[1:]).read_bytes(), ASSETS[address.path])
        if section == 'take' and slash:
            return self._take(take_id)
        if section == 'audio' and take_id in self.corpus.take_ids():
            return self._audio(take_id, parse_qs(address.query))
        return _response(404, 'No such page.')

    def _take(self, take_id, refused=None, typed='', active=0):
        waiting = page.pending(self.corpus)
        if all(item.take_id != take_id for item in waiting):
            return _redirect('/') if refused is None else self._not_stored(409, SETTLED, typed)
        language = self.corpus.take(take_id).language or ''
        statistics = stats.statistics(self.corpus, self.now())
        return _page(render.take_page(take_id, page.shown_take(self.corpus, take_id), language,
                                      len(waiting), statistics, active, refused, typed),
                     200 if refused is None else 409)

    def _not_stored(self, status, reason, typed):
        return _page(render.not_stored_page(reason, typed), status)

    def _audio(self, take_id, span):
        audio = self.corpus.take(take_id).audio
        if not span:
            return _response(200, audio.read_bytes(), 'audio/wav')
        try:
            start, end = (_number(span[name][0]) for name in ('start', 'end'))
        except (KeyError, ValueError):
            return _response(400, 'No such span.')
        return _response(200, page.clip(audio, start, end), 'audio/wav')

    def _decide(self, take_id, body):
        form = _form(body)
        typed = form.get('text', '')
        try:
            order = [item.take_id for item in page.pending(self.corpus)]
            seconds = _number(form['active'])
            outcome = page.decide(self.corpus, take_id, form, seconds, self.now().isoformat(timespec='seconds'))
            if outcome == page.Outcome.GONE:
                return self._not_stored(409, SETTLED, typed)
            if outcome != page.Outcome.STORED:
                return self._take(take_id, CHANGED if outcome == page.Outcome.STALE else TYPED, typed, seconds)
        except store.MissingLanguage as error:
            return self._not_stored(409, str(error), typed)
        except store.CorpusError as error:
            return self._not_stored(500, str(error), typed)
        except OSError:
            return self._not_stored(500, UNUSABLE, typed)
        except (KeyError, ValueError):
            return self._not_stored(400, MALFORMED, typed)
        left = {item.take_id for item in page.pending(self.corpus)}
        turn = order.index(take_id) + 1
        following = [other for other in order[turn:] + order[:turn] if other in left]
        return _redirect(render.take_url(following[0]) if following else '/stats')


def _form(body):
    fields = parse_qs(body.decode(errors='replace'), keep_blank_values=True, errors='replace')
    return {name: values[0] for name, values in fields.items()}


def _number(text):
    number = float(text)
    if not math.isfinite(number):
        raise ValueError('not a finite number')
    return number


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._answer(b'')

    def do_POST(self):
        length = self.headers.get('Content-Length', '')
        if not length.isdigit() or int(length) > LARGEST_FORM:
            self.send_error(400)
            return
        self._answer(self.rfile.read(int(length)))

    def _answer(self, body):
        try:
            with self.server.lock:
                response = self.server.app.handle(self.command, self.path, self.headers, body)
        except Exception as error:
            print(f'A request failed: {type(error).__name__}', file=sys.stderr)
            response = _response(500, 'The Owner corpus could not be read or written.')
        self.send_response(response.status)
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.send_header('Content-Length', str(len(response.body)))
        self.end_headers()
        self.wfile.write(response.body)

    def log_message(self, format, *args):
        pass


class ReviewServer(ThreadingHTTPServer):
    def __init__(self, address, app):
        if address[0] != LOOPBACK:
            raise ValueError(f'the review page binds {LOOPBACK} only')
        self.app = app
        self.lock = threading.Lock()
        super().__init__(address, _Handler)


def main(argv=None, corpus=store.CORPUS):
    parser = argparse.ArgumentParser(description=DESCRIPTION, epilog=EXIT_STATUS)
    parser.add_argument('--port', type=int, default=PORT, help=f'port on {LOOPBACK} (default: {PORT})')
    args = parser.parse_args(argv)
    app = App(store.OwnerCorpus(corpus), args.port)
    try:
        page.pending(app.corpus)
    except (OSError, ValueError, KeyError, TypeError):
        print('The review page failed: unreadable Owner corpus.', file=sys.stderr)
        return 1
    try:
        server = ReviewServer((LOOPBACK, args.port), app)
    except (OSError, OverflowError):
        print(f'The review page failed: cannot listen on port {args.port}.', file=sys.stderr)
        return 1
    with server:
        app.port = server.server_address[1]
        print(f'Review page: http://{LOOPBACK}:{app.port}/ (Ctrl+C stops)', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
