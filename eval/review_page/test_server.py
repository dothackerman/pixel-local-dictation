import http.client
import io
import json
import re
import threading
import urllib.parse
import wave
from datetime import datetime

from owner_corpus.test_store import recorded_writes, wav_bytes
from reference_transcripts.test_run import captured
from reference_transcripts.test_vote import FIRST
from review_page import server
from review_page.test_page import PageWorkspace

NOW = datetime.fromisoformat('2026-12-23T09:00:00+01:00')
HOST = '127.0.0.1:8710'


class ServerWorkspace(PageWorkspace):
    def setUp(self):
        super().setUp()
        self.time = 100.0
        self.app = server.App(self.corpus, 8710, clock=lambda: self.time, now=lambda: NOW)

    def get(self, path, host=HOST):
        return self.app.handle('GET', path, {'Host': host}, b'')

    def post(self, path, form, host=HOST, **headers):
        body = urllib.parse.urlencode(form).encode()
        return self.app.handle('POST', path, {'Host': host, **headers}, body)

    def page(self, path):
        response = self.get(path)
        self.assertEqual(response.status, 200)
        return response.body.decode()

    def hidden(self, path):
        return dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', self.page(path)))

    def submit(self, path, action='accept', wait=0, **form):
        fields = self.hidden(path)
        self.time += wait
        response = self.post(path, {**fields, 'action': action, **form})
        self.assertEqual(response.status, 303)
        return response.headers['Location']

    def disputed(self, *names, said='Open the blue door.', third='open the new door'):
        for name in names:
            self.said(name, said, third=third)


class TakePageTests(ServerWorkspace):
    def test_the_start_page_leads_to_the_first_take_and_to_the_stats_when_none_is_left(self):
        self.disputed('one')
        self.assertEqual(self.get('/').headers['Location'], '/take/one')
        self.assertEqual(self.submit('/take/one'), '/stats')
        self.assertEqual(self.get('/').headers['Location'], '/stats')
        self.assertEqual(self.get('/take/one').headers['Location'], '/')

    def test_the_take_page_marks_the_disputed_words_and_offers_the_majority_first_and_chosen(self):
        self.disputed('one')
        page = self.page('/take/one')
        self.assertIn('<mark id="mark0" data-text="blue">blue</mark>', page)
        self.assertRegex(page, r'name="slot0" value="0" data-text="blue" checked autofocus')
        self.assertRegex(page, r'name="slot0" value="1" data-text="new"')
        self.assertIn('src="/audio/one"', page)
        self.assertIn('src="/audio/one?start=0.0&amp;end=0.25"', page)
        self.assertIn('disputed', page)

    def test_the_accept_button_comes_first_so_that_enter_accepts(self):
        self.disputed('one')
        buttons = re.findall(r'<button[^>]*value="(\w+)"', self.page('/take/one'))
        self.assertEqual(buttons, ['accept', 'next'])

    def test_transcripts_and_take_names_are_shown_as_text_not_as_markup(self):
        self.disputed('a b&c', said='<b>Open</b> the "blue" door.', third='<b>open</b> the <i> door')
        page = self.page('/take/a%20b%26c')
        self.assertNotIn('<b>', page)
        self.assertNotIn('<i>', page)
        self.assertIn('action="/take/a%20b%26c"', page)
        self.submit('/take/a%20b%26c')
        self.assertEqual(self.transcript('a b&c'), '<b>Open</b> the "blue" door.')

    def test_accept_stores_the_choice_and_the_seconds_on_the_page_and_goes_on(self):
        self.disputed('one', 'two')
        self.assertEqual(self.submit('/take/one', wait=7, slot0='1'), '/take/two')
        self.assertEqual(self.transcript('one'), 'Open the new door.')
        [review] = self.corpus.take('one').state.owner_reviews
        self.assertEqual((review['seconds'], review['at']), (7, '2026-12-23T09:00:00+01:00'))

    def test_next_goes_to_the_following_take_and_round_to_the_first(self):
        self.disputed('one', 'two')
        self.assertEqual(self.submit('/take/one', 'next'), '/take/two')
        self.assertEqual(self.submit('/take/two', 'next'), '/take/one')

    def test_a_page_the_vote_has_changed_is_shown_again_with_a_notice(self):
        self.disputed('one')
        response = self.post('/take/one', {'action': 'accept', 'version': 'old', 'shown': '100.0'})
        self.assertEqual(response.headers['Location'], '/take/one?changed')
        self.assertIn('role="alert"', self.page('/take/one?changed'))
        self.assertIsNone(self.transcript())

    def test_a_form_that_is_not_the_page_s_is_refused_and_stores_nothing(self):
        self.disputed('one')
        fields = self.hidden('/take/one')
        for form in ({**fields, 'action': 'accept', 'slot0': '9'}, {**fields, 'action': 'other'},
                     {**fields, 'action': 'accept', 'shown': 'x'}, {'action': 'accept'},
                     {**fields, 'action': 'accept', 'shown': 'nan'}):
            with self.subTest(form):
                self.assertEqual(self.post('/take/one', form).status, 400)
        self.assertIsNone(self.transcript())


class AudioTests(ServerWorkspace):
    def test_a_span_is_served_as_its_own_recording_with_a_fifth_of_a_second_around_it(self):
        samples = b''.join(bytes([second, 0]) * 16000 for second in (1, 2, 3))
        self.add_takes('one', audio=wav_bytes(3)[:-len(samples)] + samples)
        whole = self.get('/audio/one')
        self.assertEqual((whole.status, whole.headers['Content-Type']), (200, 'audio/wav'))
        self.assertEqual(whole.body, self.corpus.take('one').audio.read_bytes())
        with wave.open(io.BytesIO(self.get('/audio/one?start=1.2&end=1.8').body)) as clip:
            self.assertEqual(clip.readframes(clip.getnframes()), bytes([2, 0]) * 16000)
        with wave.open(io.BytesIO(self.get('/audio/one?start=0&end=9').body)) as clip:
            self.assertEqual(clip.readframes(clip.getnframes()), samples)

    def test_only_takes_of_the_corpus_have_audio(self):
        self.add_takes('one')
        for path in ('/audio/none', '/audio/..%2F..%2Findex.json', '/audio/', '/take/..%2Fone', '/anything',
                     '/audio/one?start=x&end=1', '/audio/one?start=nan&end=1'):
            with self.subTest(path):
                self.assertIn(self.get(path).status, (303, 400, 404))
                self.assertNotIn(b'RIFF', self.get(path).body)


class StatsPageTests(ServerWorkspace):
    def test_the_stats_page_shows_each_batch_and_the_week_against_the_target(self):
        self.disputed('one')
        cost = {'audio_minutes': 1.5, 'cost': 0.006, 'currency': 'USD'}
        self.corpus.add_hosted_take_cost('one', cost)
        self.corpus.save_model_output('one', 'local', {'run_seconds': 3.0, 'audio_seconds': 4.0, 'normalised': []})
        self.submit('/take/one', wait=65)
        page = self.page('/stats')
        for shown in ('batch', '1 of 1 (100 %)', '1.50 min', '0.0060 USD', 'local: 0.75', '1:05 of 10:00'):
            self.assertIn(shown, page)

    def test_what_was_never_recorded_is_said_not_guessed(self):
        self.disputed('one')
        output = self.corpus.take('one').state.model_outputs[FIRST]
        self.corpus.save_model_output('one', FIRST, {name: output[name] for name in ('language', 'raw', 'normalised')})
        page = self.page('/stats')
        self.assertIn(FIRST + ': not recorded', page)
        self.assertIn('nothing sent', page)
        self.assertIn('0 of 0', page)


class LocalOnlyTests(ServerWorkspace):
    def test_the_server_refuses_to_bind_anything_but_the_loopback_address(self):
        for address in ('0.0.0.0', '', '192.168.1.10', 'localhost', '127.0.0.2', '::1'):
            with self.subTest(address), self.assertRaisesRegex(ValueError, '127.0.0.1'):
                server.ReviewServer((address, 0), self.app)

    def test_a_request_for_another_host_name_is_refused(self):
        self.disputed('one')
        self.assertEqual(self.get('/take/one', host='localhost:8710').status, 200)
        for host in ('example.com:8710', '127.0.0.1:1', '', '127.0.0.1.example.com:8710'):
            with self.subTest(host):
                self.assertEqual(self.get('/take/one', host=host).status, 403)

    def test_a_form_sent_by_another_site_is_refused(self):
        self.disputed('one')
        form = {**self.hidden('/take/one'), 'action': 'accept'}
        for origin in ('https://example.com', 'null', 'http://127.0.0.1:1'):
            with self.subTest(origin):
                self.assertEqual(self.post('/take/one', form, Origin=origin).status, 403)
        self.assertIsNone(self.transcript())
        self.assertEqual(self.post('/take/one', form, Origin='http://127.0.0.1:8710').status, 303)

    def test_no_page_refers_to_anything_outside_the_server(self):
        self.disputed('one')
        for path in ('/take/one', '/stats', '/review.js', '/review.css'):
            with self.subTest(path):
                response = self.get(path)
                self.assertEqual(response.status, 200)
                self.assertNotRegex(response.body.decode(), r'https?:|//\w|@import|url\(')
                self.assertIn("default-src 'none'", response.headers['Content-Security-Policy'])
                self.assertEqual(response.headers['Cache-Control'], 'no-store')

    def test_a_running_server_answers_on_the_loopback_address(self):
        self.disputed('one')
        with server.ReviewServer(('127.0.0.1', 0), self.app) as running:
            thread = threading.Thread(target=running.serve_forever)
            thread.start()
            try:
                port = running.server_address[1]
                self.app.port = port
                connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                connection.request('GET', '/take/one')
                answer = connection.getresponse()
                self.assertEqual(answer.status, 200)
                self.assertIn(b'<mark', answer.read())
                connection.close()
            finally:
                running.shutdown()
                thread.join()

    def test_reviewing_writes_nothing_outside_the_corpus_folder(self):
        self.disputed('one')
        with recorded_writes() as writes:
            self.submit('/take/one')
        inside = self.folder.resolve()
        self.assertTrue(writes)
        self.assertEqual([w for w in writes if not str(w).startswith(str(inside))], [])


class CommandTests(ServerWorkspace):
    def test_help_states_the_address_and_the_exit_statuses(self):
        with self.assertRaises(SystemExit) as stop:
            captured(server.main, ['--help'], corpus=self.folder)
        self.assertEqual(stop.exception.code, 0)
        self.assertIn('127.0.0.1', server.DESCRIPTION)
        self.assertIn('Exit status', server.EXIT_STATUS)

    def test_an_unreadable_corpus_exits_one_without_serving(self):
        self.folder.joinpath('owner').mkdir(parents=True)
        self.folder.joinpath('owner/index.json').write_text('private')
        status, output = captured(server.main, ['--port', '0'], corpus=self.folder)
        self.assertEqual(status, 1)
        self.assertNotIn('private', output)
