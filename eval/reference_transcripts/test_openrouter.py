import base64
import dataclasses
import functools
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import threading
import traceback
import types
import wave
import weakref
from pathlib import Path
from unittest import mock

from owner_corpus.test_store import Workspace, recorded_writes
from reference_transcripts import openrouter, run
from reference_transcripts.segment import Segment, Word
from reference_transcripts.test_run import (HALVES, CorpusWorkspace, DetectingModel, ReplayModel, captured, run_main,
                                            unused_segmenter)

CONFIG = {'prompt_logging_off': True, 'input_use_off': True}
KEY = 'made-up-key-0123'
UNREACHABLE = 'The hosted Reference model is unreachable through OpenRouter ({})'


class Transport:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, url, headers, body):
        self.requests.append((url, headers, body))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


USAGE = {'cost': 0.25, 'seconds': 30, 'input_tokens': 1, 'output_tokens': 1, 'total_tokens': 2}


def reply(text='made up words', status=200, usage=USAGE):
    if status != 200:
        return status, json.dumps({'error': {'code': status, 'message': text}}).encode()
    answer = {'text': text} if usage is None else {'text': text, 'usage': usage}
    return status, json.dumps(answer).encode()


def sent_wav(body):
    return wave.open(io.BytesIO(base64.b64decode(json.loads(body)['input_audio']['data'], validate=True)))


PCM = b'\x01\x00\r\n\x02\x00' * 4000
HALF_A_MINUTE = bytes(2 * 16000 * 30)


REAL_CONNECT = socket.socket.connect


def refuse_the_network(test):
    refused = mock.patch.object(socket.socket, 'connect', side_effect=AssertionError('network call'))
    refused.start()
    test.addCleanup(refused.stop)


class HostedWorkspace(Workspace):
    def setUp(self):
        super().setUp()
        self.folder.mkdir()
        refuse_the_network(self)

    def configure(self, **changes):
        config = {name: value for name, value in {**CONFIG, **changes}.items() if value is not None}
        (self.folder / 'openrouter.json').write_text(json.dumps(config))

    def open(self, send=None, key=KEY):
        environ = {} if key is None else {'OPENROUTER_API_KEY': key}
        return openrouter.open_model(self.folder, environ=environ, send=send or Transport())

    def hosted_runs(self):
        return [json.loads(path.read_text()) for path in sorted((self.folder / 'owner/hosted_runs').glob('*.json'))]


class GateTests(HostedWorkspace):
    def test_a_config_without_both_confirmations_is_refused(self):
        for name in ('prompt_logging_off', 'input_use_off'):
            for value in (None, False, 'true', 1):
                with self.subTest(name=name, value=value):
                    self.configure(**{name: value})
                    with self.assertRaisesRegex(openrouter.Refused, name):
                        self.open()

    def test_a_missing_or_unreadable_config_is_refused(self):
        with self.assertRaisesRegex(openrouter.Refused, 'openrouter.json'):
            self.open()
        for content in (b'{', b'[]', b'\xff'):
            with self.subTest(content):
                (self.folder / 'openrouter.json').write_bytes(content)
                with self.assertRaisesRegex(openrouter.Refused, 'openrouter.json'):
                    self.open()

class OnlyWayInTests(HostedWorkspace):
    def setUp(self):
        super().setUp()
        self.configure()
        self.path = self.folder / 'openrouter.json'

    def test_the_model_takes_nothing_but_the_config_the_gate_checked(self):
        class Unchecked(openrouter.CheckedConfig):
            def __post_init__(self):
                pass

        for config in (CONFIG, types.SimpleNamespace(path=self.path), Unchecked(self.path), None):
            with self.subTest(type(config).__name__):
                with self.assertRaises(openrouter.Refused):
                    openrouter.Voxtral(self.corpus, config, KEY, Transport())

    def test_a_checked_config_exists_only_for_a_file_that_passes(self):
        for changes in ({'prompt_logging_off': False}, {'input_use_off': False}):
            with self.subTest(changes):
                self.configure(**changes)
                with self.assertRaises(openrouter.Refused):
                    openrouter.CheckedConfig(self.path)

    def test_a_checked_config_cannot_be_pointed_at_another_file(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            openrouter.CheckedConfig(self.path).path = self.folder / 'other.json'


class RequestTests(HostedWorkspace):
    def setUp(self):
        super().setUp()
        self.configure()

    def sent_request(self):
        send = Transport(reply())
        self.open(send).transcribe(PCM, 'de')
        [(url, headers, body)] = send.requests
        return url, headers, json.loads(body)

    def test_the_request_names_the_model(self):
        url, _, sent = self.sent_request()
        self.assertEqual(url, 'https://openrouter.ai/api/v1/audio/transcriptions')
        self.assertEqual(sent['model'], 'mistralai/voxtral-small-transcribe-3-1')

    def test_the_request_demands_mistral_alone_zero_data_retention_and_no_data_collection(self):
        _, _, sent = self.sent_request()
        self.assertEqual(sent['provider'], {'only': ['mistral'], 'allow_fallbacks': False, 'zdr': True,
                                            'data_collection': 'deny'})

    def test_the_request_is_transcription_only_with_a_forced_language_and_no_prompt(self):
        send = Transport(reply())
        self.open(send).transcribe(PCM, 'de')
        [(_, headers, body)] = send.requests
        self.assertEqual(headers, {'Authorization': 'Bearer ' + KEY, 'Content-Type': 'application/json'})
        sent = json.loads(body)
        self.assertEqual(sorted(sent), ['input_audio', 'language', 'model', 'provider'])
        self.assertEqual((sent['language'], sent['input_audio']['format']), ('de', 'wav'))
        with sent_wav(body) as audio:
            self.assertEqual((audio.getframerate(), audio.getnchannels(), audio.getsampwidth()), (16000, 1, 2))
            self.assertEqual(audio.readframes(audio.getnframes()), PCM)

    def test_the_words_of_the_reply_carry_no_times(self):
        model = self.open(Transport(reply(' Twenty five,  done. ')))
        self.assertEqual(model.transcribe(PCM, 'en'),
                         [Word('Twenty', None, None), Word('five,', None, None), Word('done.', None, None)])
        self.assertEqual(model.name, 'mistralai/voxtral-small-transcribe-3-1')

    def test_an_answer_that_is_not_a_transcript_fails_without_repeating_it(self):
        answers = [reply('private words', status=401), (200, b'private words'), (200, b'{"text": null}'),
                   (200, b'[]'), OSError('private words'), ValueError(KEY)]
        for answer in answers:
            with self.subTest(answer):
                with self.assertRaises(openrouter.CallFailed) as failure:
                    self.open(Transport(answer)).transcribe(PCM, 'en')
                printed = ''.join(traceback.format_exception(failure.exception))
                self.assertNotIn('private words', printed)
                self.assertNotIn(KEY, printed)


class KeyTests(HostedWorkspace):
    def setUp(self):
        super().setUp()
        self.configure()

    def sent_key(self, **arguments):
        send = Transport(reply())
        self.open(send, **arguments).transcribe(PCM, 'en')
        return send.requests[0][1]['Authorization']

    def test_the_key_comes_from_the_environment_before_the_key_file(self):
        (self.folder / 'openrouter.key').write_text('key-from-the-file\n')
        self.assertEqual(self.sent_key(key=None), 'Bearer key-from-the-file')
        self.assertEqual(self.sent_key(), 'Bearer ' + KEY)

    def test_the_key_of_the_former_mistral_path_is_never_sent_to_openrouter(self):
        (self.folder / 'mistral.key').write_text('mistral-key\n')
        with self.assertRaises(openrouter.Refused):
            openrouter.open_model(self.folder, environ={'MISTRAL_API_KEY': 'mistral-key'}, send=Transport())

    def test_without_a_key_nothing_is_opened(self):
        for key in (None, '', '  '):
            with self.subTest(key):
                with self.assertRaisesRegex(openrouter.Refused, 'OPENROUTER_API_KEY.*openrouter.key'):
                    self.open(key=key)

    def test_a_malformed_key_is_refused_without_repeating_it(self):
        for key in ('private\nkey', 'private key', 'privaté-key', 'private\x00key'):
            with self.subTest(ascii(key)):
                with self.assertRaises(openrouter.Refused) as refusal:
                    self.open(key=key)
                self.assertNotIn('priva', ''.join(traceback.format_exception(refusal.exception)))
        (self.folder / 'openrouter.key').write_bytes(b'private\xffkey')
        with self.assertRaises(openrouter.Refused) as refusal:
            self.open(key=None)
        self.assertNotIn('priva', ''.join(traceback.format_exception(refusal.exception)))

    def test_the_key_is_not_in_the_printed_form_of_the_model(self):
        model = self.open()
        self.assertNotIn(KEY, repr(model) + str(model))


def _body(failures):
    if 'body' in failures:
        raise failures['body']
    return b'moved'


class SenderTests(HostedWorkspace):
    def setUp(self):
        super().setUp()
        self.configure()

    def test_a_refusal_sent_before_the_body_was_read_is_never_an_outage(self):
        listener = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(listener.close)

        def refuse():
            for _ in range(10):
                connection, _ = listener.accept()
                connection.recv(1024)
                connection.sendall(b'HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                connection.close()

        server = threading.Thread(target=refuse, daemon=True)
        server.start()
        loopback = mock.patch.object(socket.socket, 'connect', REAL_CONNECT)
        loopback.start()
        self.addCleanup(loopback.stop)
        ends = []
        for _ in range(10):
            model = openrouter.open_model(self.folder, environ={'OPENROUTER_API_KEY': KEY})
            with mock.patch.object(openrouter, 'ENDPOINT', f'http://127.0.0.1:{listener.getsockname()[1]}'), \
                    mock.patch('http.client.HTTPSConnection', http.client.HTTPConnection), \
                    self.assertRaises(openrouter.CallFailed) as failure:
                model.transcribe(HALF_A_MINUTE, 'en')
            ends.append((str(failure.exception), model.stopped))
        server.join(5)
        self.assertEqual([stopped for _, stopped in ends if stopped and 'unreachable' in stopped], [])
        self.assertLessEqual({failed for failed, _ in ends}, {'HTTP 401', 'BrokenPipeError', 'ConnectionResetError'})

    def transcribe(self, **failures):
        opened = []

        class Connection:
            def __init__(self, host, **options):
                opened.append([host])

            def connect(self):
                opened[-1].append('connect')
                if 'connect' in failures:
                    raise failures['connect']

            def request(self, method, path, body, headers):
                opened[-1] += [method, path]
                if 'request' in failures:
                    raise failures['request']

            def getresponse(self):
                if 'response' in failures:
                    raise failures['response']
                return mock.Mock(status=failures.get('status', 307), read=functools.partial(_body, failures))

            def close(self):
                opened[-1].append('closed')

        with mock.patch('http.client.HTTPSConnection', Connection):
            model = openrouter.open_model(self.folder, environ={'OPENROUTER_API_KEY': KEY})
            with self.assertRaises(openrouter.CallFailed) as failure:
                model.transcribe(HALF_A_MINUTE, 'en')
        self.stopped = model.stopped
        [record] = self.hosted_runs()
        return str(failure.exception), record['audio_minutes'], opened

    def test_the_default_sender_posts_once_over_https_and_follows_no_redirect(self):
        self.assertEqual(self.transcribe(), ('HTTP 307', 0.5, [
            ['openrouter.ai', 'connect', 'POST', '/api/v1/audio/transcriptions', 'closed']]))

    def test_a_refused_connection_sends_no_request_and_counts_no_audio(self):
        self.assertEqual(self.transcribe(connect=ConnectionRefusedError()), (
            'not sent: ConnectionRefusedError', 0, [['openrouter.ai', 'connect', 'closed']]))

    def ends_as(self, **failures):
        failed, minutes, opened = self.transcribe(**failures)
        self.assertEqual(opened[0][-1], 'closed')
        self.hosted_runs_path().unlink()
        return failed, minutes, self.stopped

    def hosted_runs_path(self):
        [path] = (self.folder / 'owner/hosted_runs').glob('*.json')
        return path

    def test_a_failure_before_any_answer_can_exist_is_an_outage(self):
        for failure in (socket.gaierror(), ConnectionRefusedError(), TimeoutError()):
            with self.subTest(failure):
                name = type(failure).__name__
                reason = f'not sent: {name}'
                self.assertEqual(self.ends_as(connect=failure), (reason, 0, UNREACHABLE.format(reason)))

    def test_a_read_timeout_and_a_5xx_are_outages(self):
        timed_out = ('TimeoutError', 0.5, UNREACHABLE.format('TimeoutError'))
        self.assertEqual(self.ends_as(response=TimeoutError()), timed_out)
        self.assertEqual(self.ends_as(status=200, body=TimeoutError()), timed_out)
        self.assertEqual(self.ends_as(status=503), ('HTTP 503', 0.5, UNREACHABLE.format('HTTP 503')))

    def test_an_answer_that_arrives_although_sending_failed_decides(self):
        for sending in (BrokenPipeError(), ConnectionResetError(), TimeoutError()):
            with self.subTest(sending):
                self.assertEqual(self.ends_as(request=sending, status=401),
                                 ('HTTP 401', 0.5, 'OpenRouter refused the call (HTTP 401)'))
                self.assertEqual(self.ends_as(request=sending, status=502),
                                 ('HTTP 502', 0.5, UNREACHABLE.format('HTTP 502')))

    def test_a_failed_send_with_nothing_to_read_fails_that_call_and_is_no_outage(self):
        for sending in (BrokenPipeError(), ConnectionResetError(), TimeoutError()):
            for reading in (ConnectionResetError(), http.client.RemoteDisconnected(), TimeoutError()):
                with self.subTest(sending=sending, reading=reading):
                    name = type(sending).__name__
                    self.assertEqual(self.ends_as(request=sending, response=reading), (name, 0.5, None))

    def test_a_connection_lost_instead_of_an_answer_fails_that_call_and_is_no_outage(self):
        for reading in (ConnectionResetError(), http.client.RemoteDisconnected(), http.client.BadStatusLine('?')):
            with self.subTest(reading):
                self.assertEqual(self.ends_as(response=reading), (type(reading).__name__, 0.5, None))

    def test_the_status_of_an_answer_decides_even_when_its_body_is_cut_off(self):
        self.assertEqual(self.ends_as(status=401, body=ConnectionResetError()),
                         ('HTTP 401', 0.5, 'OpenRouter refused the call (HTTP 401)'))
        self.assertEqual(self.ends_as(status=200, body=http.client.IncompleteRead(b'')), ('IncompleteRead', 0.5, None))


class CostTests(HostedWorkspace):
    def setUp(self):
        super().setUp()
        self.configure()

    def recorded(self, record):
        return {name: record[name] for name in ('audio_minutes', 'reported_seconds', 'cost', 'currency',
                                                'unreported_seconds')}

    def test_a_hosted_run_records_the_audio_sent_and_what_the_answers_report(self):
        model = self.open(Transport(*[reply(usage={'cost': 0.25, 'seconds': 31})] * 3))
        for _ in range(3):
            model.transcribe(HALF_A_MINUTE, 'en')
        [record] = self.hosted_runs()
        self.assertEqual(self.recorded(record), {'audio_minutes': 1.5, 'reported_seconds': 93, 'cost': 0.75,
                                                 'currency': 'USD', 'unreported_seconds': 0})
        self.assertEqual((record['model'], record['endpoint'], record['calls'], record['failures']),
                         ('mistralai/voxtral-small-transcribe-3-1', 'https://openrouter.ai', 3, []))
        self.assertEqual(model.usage.line(),
                         'Sent through OpenRouter to Mistral: 1.50 minutes of audio, cost 0.750000 USD.')

    def test_an_answer_without_usage_records_the_audio_and_says_cost_not_reported(self):
        model = self.open(Transport(reply(usage=None)))
        model.transcribe(HALF_A_MINUTE, 'en')
        [record] = self.hosted_runs()
        self.assertEqual(self.recorded(record), {'audio_minutes': 0.5, 'reported_seconds': None, 'cost': None,
                                                 'currency': 'USD', 'unreported_seconds': 30})
        self.assertEqual(model.usage.line(),
                         'Sent through OpenRouter to Mistral: 0.50 minutes of audio, cost not reported.')

    def test_a_cost_reported_for_part_of_the_audio_names_the_rest(self):
        model = self.open(Transport(reply(), reply(usage={'seconds': 30})))
        model.transcribe(HALF_A_MINUTE, 'en')
        model.transcribe(HALF_A_MINUTE, 'en')
        [record] = self.hosted_runs()
        self.assertEqual((record['reported_seconds'], record['cost'], record['unreported_seconds']), (60, 0.25, 30))
        self.assertEqual(model.usage.line(), 'Sent through OpenRouter to Mistral: 1.00 minutes of audio, '
                                             'cost 0.250000 USD; cost not reported for 0.50 minutes of it.')

    def test_a_usage_that_is_no_amount_counts_as_not_reported(self):
        for value in ('0.25', True, -1, float('nan'), float('inf'), None, [1]):
            with self.subTest(value):
                model = self.open(Transport(reply(usage={'cost': value, 'seconds': value})))
                model.transcribe(HALF_A_MINUTE, 'en')
                self.assertEqual((model.usage.cost, model.usage.reported_seconds), (None, None))
        model = self.open(Transport(reply(usage=[])))
        model.transcribe(HALF_A_MINUTE, 'en')
        self.assertEqual(model.usage.cost, None)

    def test_an_answer_that_is_no_transcript_still_records_its_cost(self):
        model = self.open(Transport((200, json.dumps({'usage': USAGE}).encode())))
        with self.assertRaises(openrouter.CallFailed):
            model.transcribe(HALF_A_MINUTE, 'en')
        [record] = self.hosted_runs()
        self.assertEqual((record['cost'], record['reported_seconds']), (0.25, 30))

    def test_the_usage_gives_what_was_added_since_a_mark(self):
        model = self.open(Transport(reply(), reply(usage={'cost': 0.5, 'seconds': 29})))
        model.transcribe(HALF_A_MINUTE, 'en')
        mark = model.usage.mark()
        self.assertIsNone(model.usage.since(mark))
        model.transcribe(HALF_A_MINUTE, 'en')
        self.assertEqual(model.usage.since(mark), {'audio_minutes': 0.5, 'reported_seconds': 29, 'cost': 0.5,
                                                   'currency': 'USD', 'unreported_seconds': 0})

    def test_what_was_added_since_a_mark_never_holds_an_earlier_call_again(self):
        model = self.open(Transport(*[reply(usage={'cost': 1, 'seconds': 1})] * 40))
        for number in range(40):
            mark = model.usage.mark()
            model.transcribe(bytes(2 * (1600 + number % 3)), 'en')
            self.assertEqual(model.usage.since(mark)['cost'], 1, number)

    def test_every_hosted_run_has_its_own_cost(self):
        for cost in (0.5, 0.25):
            self.open(Transport(reply(usage={'cost': cost, 'seconds': 30}))).transcribe(HALF_A_MINUTE, 'en')
        self.assertEqual(sorted(record['cost'] for record in self.hosted_runs()), [0.25, 0.5])

    def fail_with(self, answer):
        model = self.open(Transport(answer))
        with self.assertRaises(openrouter.CallFailed):
            model.transcribe(HALF_A_MINUTE, 'en')
        [record] = self.hosted_runs()
        return record['audio_minutes'], record['unreported_seconds'], record['calls'], record['failures']

    def test_a_connection_never_established_sent_nothing_and_is_listed_as_a_failure(self):
        self.assertEqual(self.fail_with(openrouter.NotSent('ConnectionRefusedError')),
                         (0, 0, 1, ['not sent: ConnectionRefusedError']))

    def test_an_error_status_means_the_audio_was_sent_and_counts(self):
        self.assertEqual(self.fail_with(reply(status=404)), (0.5, 30, 1, ['HTTP 404, error code 404']))

    def test_a_failure_after_the_connection_counts_the_audio(self):
        self.assertEqual(self.fail_with(TimeoutError()), (0.5, 30, 1, ['TimeoutError']))

    def test_an_interrupted_call_counts_the_audio(self):
        model = self.open(Transport(KeyboardInterrupt()))
        with self.assertRaises(KeyboardInterrupt):
            model.transcribe(HALF_A_MINUTE, 'en')
        [record] = self.hosted_runs()
        self.assertEqual(record['audio_minutes'], 0.5)

    def test_the_record_stays_inside_the_corpus_and_holds_no_key_or_transcript(self):
        with recorded_writes() as writes:
            self.open(Transport(reply('private words'))).transcribe(HALF_A_MINUTE, 'en')
        inside = self.folder.resolve()
        self.assertTrue(writes)
        self.assertEqual([w for w in writes if not Path(os.fsdecode(w)).resolve().is_relative_to(inside)], [])
        [path] = (self.folder / 'owner/hosted_runs').iterdir()
        self.assertNotIn(KEY, path.read_text())
        self.assertNotIn('private', path.read_text())


class RunTests(CorpusWorkspace):
    def setUp(self):
        super().setUp()
        refuse_the_network(self)
        self.add_takes('one', record={'language': 'de'})
        (self.folder / 'openrouter.json').write_text(json.dumps(CONFIG))

    def open(self, send):
        return openrouter.open_model(self.folder, environ={'OPENROUTER_API_KEY': KEY}, send=send)

    def sent_frames(self, send):
        frames = []
        for _, _, body in send.requests:
            with sent_wav(body) as sent:
                frames.append(sent.getnframes())
        return frames

    def sent(self):
        [take] = self.corpus.takes()
        return take.state.hosted_costs

    def test_each_take_records_what_was_sent_for_it_and_its_cost(self):
        whole = [Segment(0, 8000)]
        self.add_takes('two', record={'language': 'de'})
        run.run_corpus(self.corpus, lambda pcm: whole, self.open(Transport(reply(), reply())))
        for take in self.corpus.takes():
            [cost] = take.state.hosted_costs
            self.assertEqual((cost['currency'], cost['cost'], cost['reported_seconds']), ('USD', 0.25, 30))
            self.assertAlmostEqual(cost['audio_minutes'], 0.5 / 60)
            self.assertNotIn('run_seconds', take.state.model_outputs[openrouter.MODEL])

    def test_audio_sent_by_a_failed_call_stays_on_the_take_beside_the_retry(self):
        run.run_corpus(self.corpus, lambda pcm: HALVES, self.open(Transport(reply(status=500))))
        run.run_corpus(self.corpus, lambda pcm: HALVES, self.open(Transport(reply(), reply())))
        self.assertEqual([round(cost['audio_minutes'] * 60, 6) for cost in self.sent()], [0.25, 0.5])

    def test_a_call_that_sent_nothing_adds_no_cost_to_the_take(self):
        run.run_corpus(self.corpus, lambda pcm: HALVES, self.open(Transport(openrouter.NotSent('refused'))))
        self.assertEqual(self.sent(), [])

    def test_each_segment_goes_in_its_own_call_like_the_local_models(self):
        send = Transport(reply('Zwanzig'), reply('Uhr.'))
        run.run_corpus(self.corpus, lambda pcm: [Segment(0, 2000), Segment(4000, 8000)], self.open(send))
        self.assertEqual(self.sent_frames(send), [2000, 4000])
        [take] = self.corpus.takes()
        output = take.state.model_outputs['mistralai/voxtral-small-transcribe-3-1']
        self.assertEqual(output['language'], 'de')
        self.assertEqual(output['raw'], [{'text': 'Zwanzig', 'start': None, 'end': None, 'segment': 0},
                                         {'text': 'Uhr.', 'start': None, 'end': None, 'segment': 1}])

    def test_a_take_without_segments_sends_nothing(self):
        send = Transport()
        summary = run.run_corpus(self.corpus, lambda pcm: [], self.open(send))
        self.assertEqual((send.requests, summary.transcribed, summary.failed), ([], 1, ()))

    def test_no_audio_is_sent_to_find_a_language_and_a_found_one_is_sent_along(self):
        self.add_takes('unnamed', record=None)
        send = Transport(reply(), reply())
        waited = run.run_corpus(self.corpus, lambda pcm: HALVES, self.open(send))
        self.assertEqual((waited.waiting, len(send.requests)), (('unnamed',), 2))
        local = DetectingModel('en', [], [], [], [])
        run.run_corpus(self.corpus, lambda pcm: HALVES, local)
        send = Transport(reply(), reply())
        run.run_corpus(self.corpus, unused_segmenter, self.open(send))
        self.assertEqual([json.loads(body)['language'] for _, _, body in send.requests], ['en', 'en'])

    def test_a_rerun_sends_nothing_again(self):
        run.run_corpus(self.corpus, lambda pcm: HALVES, self.open(Transport(reply(), reply())))
        send = Transport()
        summary = run.run_corpus(self.corpus, unused_segmenter, self.open(send))
        self.assertEqual((summary.done, send.requests), (1, []))


def replaying(name):
    def build():
        model = ReplayModel(*[[('made', None, None)] for _ in range(8)])
        model.name = name
        return model

    return build


a_local_model, a_fallback_model = replaying('replayed-model'), replaying('Voxtral-Mini-3B-2507')
FALLEN_BACK = ['replayed-model', 'Voxtral-Mini-3B-2507']
ANSWERED = ['replayed-model', openrouter.MODEL]


def unloadable():
    raise ImportError('No module named made_up')


class CommandTests(CorpusWorkspace):
    def setUp(self):
        super().setUp()
        refuse_the_network(self)
        self.add_takes('one')

    def configure(self, **changes):
        (self.folder / 'openrouter.json').write_text(json.dumps({**CONFIG, **changes}))

    def run_command(self, send, *arguments):
        hosted = functools.partial(openrouter.open_model, environ={'OPENROUTER_API_KEY': KEY}, send=send)
        local = ReplayModel([('local', None, None)], [])
        return run_main(self.folder, local, *arguments, open_hosted=hosted)

    def outputs(self):
        return list(self.corpus.takes()[0].state.model_outputs)

    def test_nothing_is_sent_unless_the_run_asks_for_mistral(self):
        self.configure()
        send = Transport()
        status, output, _ = self.run_command(send)
        self.assertEqual((status, send.requests, self.outputs()), (0, [], ['replayed-model']))
        self.assertNotIn('voxtral', output)

    def test_the_run_also_sends_each_take_and_prints_the_minutes_and_cost(self):
        self.configure()
        status, output, _ = self.run_command(Transport(reply('private words'), reply()), '--openrouter')
        self.assertEqual(status, 0)
        self.assertEqual(self.outputs(), ['replayed-model', 'mistralai/voxtral-small-transcribe-3-1'])
        self.assertIn('The reference run with mistralai/voxtral-small-transcribe-3-1: 1 transcribed', output)
        self.assertIn('Sent through OpenRouter to Mistral: 0.01 minutes of audio, cost 0.500000 USD.', output)
        self.assertNotIn('private', output)

    def test_a_refused_gate_stops_the_run_before_any_model_or_take(self):
        self.configure(prompt_logging_off=False)
        send = Transport()
        status, output, loaded = self.run_command(send, '--openrouter')
        self.assertEqual((status, send.requests, loaded, self.outputs()), (1, [], [], []))
        self.assertIn('The reference run failed: openrouter.json must set "prompt_logging_off" to true', output)

    def test_a_failed_call_is_named_with_its_status_and_without_the_key_or_answer(self):
        self.configure()
        status, output, _ = self.run_command(Transport(reply('private ' + KEY, status=401)), '--openrouter')
        self.assertEqual((status, self.outputs()), (1, ['replayed-model']))
        self.assertIn('Failed, rerun to retry: one (CallFailed)', output)
        self.assertIn('Failed calls to OpenRouter: HTTP 401, error code 401', output)
        self.assertNotIn(KEY, output)
        self.assertNotIn('private', output)

    def run_with_an_outage(self, send, *arguments, fallback=None, local=None):
        self.loaded = []
        first = arguments[arguments.index('--model') + 1] if '--model' in arguments else 'cohere'

        def load(name, folder):
            self.loaded.append(name)
            build = local or a_local_model if name == first else fallback or unloadable
            return lambda pcm: HALVES, build()

        hosted = functools.partial(openrouter.open_model, environ={'OPENROUTER_API_KEY': KEY}, send=send)
        return captured(run.main, ['--openrouter', *arguments], corpus=self.folder, load=load, open_hosted=hosted)

    def test_an_unreachable_mistral_is_called_no_more_and_the_fallback_fills_the_hosted_slot(self):
        self.configure()
        self.add_takes('two')
        outages = [openrouter.NotSent('ConnectionRefusedError'), TimeoutError(), reply(status=500),
                   reply(status=503), reply(status=599),
                   reply(status=408), reply(status=504), reply(status=524)]
        for outage in outages:
            with self.subTest(outage):
                self.forget_outputs()
                send = Transport(outage)
                status, output = self.run_with_an_outage(send, fallback=a_fallback_model)
                self.assertEqual((status, len(send.requests), self.loaded), (0, 1, ['cohere', 'voxtral-mini']))
                self.assertEqual([list(take.state.model_outputs) for take in self.corpus.takes()],
                                 [['replayed-model', 'Voxtral-Mini-3B-2507']] * 2)
                self.assertIn('The hosted Reference model is unreachable through OpenRouter', output)
                self.assertIn('Filling the hosted Voter slot with Voxtral-Mini-3B-2507 on this laptop', output)
                self.assertIn('The reference run with Voxtral-Mini-3B-2507: 2 transcribed', output)

    def test_an_answer_that_fails_one_call_is_neither_a_refusal_nor_an_outage(self):
        self.configure()
        self.add_takes('two')
        for answer in (reply(status=413), reply(status=429), reply(status=600), (200, b'no transcript'),
                       ValueError('made up'), BrokenPipeError(), ConnectionResetError(),
                       http.client.RemoteDisconnected(), http.client.IncompleteRead(b'')):
            with self.subTest(answer):
                self.forget_outputs()
                send = Transport(answer, answer)
                status, output = self.run_with_an_outage(send)
                self.assertEqual((status, len(send.requests), self.loaded), (1, 2, ['cohere']))
                self.assertNotIn('unreachable', output)
                self.assertNotIn('refused the call', output)

    def test_a_401_402_or_404_ends_the_hosted_calls_and_the_fallback_fills_the_hosted_slot(self):
        self.configure()
        self.add_takes('two')
        for refused in (401, 402, 404):
            with self.subTest(refused):
                self.forget_outputs()
                send = Transport(reply(status=refused))
                status, output = self.run_with_an_outage(send, fallback=a_fallback_model)
                self.assertEqual((status, len(send.requests), self.loaded), (1, 1, ['cohere', 'voxtral-mini']))
                self.assertEqual(self.voices(), {'one': FALLEN_BACK, 'two': FALLEN_BACK})
                self.assertIn(f'OpenRouter refused the call (HTTP {refused}, error code {refused}): no further calls '
                              'in this run. Takes left without its output: 2.', output)
                self.assertNotIn('unreachable', output)

    def voices(self):
        return {take.id: list(take.state.model_outputs) for take in self.corpus.takes()}

    def test_a_400_or_403_fails_that_take_alone_and_only_its_hosted_slot_goes_to_the_fallback(self):
        self.configure()
        self.add_takes('three', 'two')
        for refused in (400, 403):
            with self.subTest(refused):
                self.forget_outputs()
                send = Transport(reply(status=refused), reply(status=429), reply(), reply())
                status, output = self.run_with_an_outage(send, fallback=a_fallback_model)
                self.assertEqual((status, len(send.requests), self.loaded), (1, 4, ['cohere', 'voxtral-mini']))
                self.assertEqual(self.voices(), {'one': FALLEN_BACK, 'three': ['replayed-model'], 'two': ANSWERED})
                self.assertIn('Failed, rerun to retry: one (TakeRefused), three (CallFailed)', output)
                self.assertNotIn('no further calls', output)

    def test_two_refusals_in_a_row_end_the_hosted_calls(self):
        self.configure()
        self.add_takes('three', 'two')
        send = Transport(reply(status=400), reply(status=403))
        status, output = self.run_with_an_outage(send, fallback=a_fallback_model)
        self.assertEqual((status, len(send.requests)), (1, 2))
        self.assertEqual(self.voices(), {'one': FALLEN_BACK, 'three': FALLEN_BACK, 'two': FALLEN_BACK})
        self.assertIn('OpenRouter refused two calls in a row (HTTP 403, error code 403): no further calls in this '
                      'run. Takes left without its output: 3.', output)

    def test_a_success_between_two_refusals_keeps_the_run_going(self):
        self.configure()
        self.add_takes('three', 'two')
        send = Transport(reply(status=400), reply(), reply(status=400), reply(), reply())
        _, output = self.run_with_an_outage(send, fallback=a_fallback_model)
        self.assertEqual(len(send.requests), 5)
        self.assertEqual(self.voices(), {'one': FALLEN_BACK, 'three': FALLEN_BACK, 'two': ANSWERED})
        self.assertNotIn('no further calls', output)

    def refused_twice_at_the_front(self):
        self.configure()
        self.add_takes('aaa', 'bbb', 'zzz')
        self.run_with_an_outage(Transport(reply(status=400), reply(status=400)), fallback=a_fallback_model)

    def test_takes_refused_before_do_not_block_the_others_on_a_rerun(self):
        self.refused_twice_at_the_front()
        send = Transport(*[reply()] * 4, reply(status=400), reply(status=400))
        self.run_with_an_outage(send, fallback=a_fallback_model)
        self.assertEqual(self.voices(), {'aaa': FALLEN_BACK, 'bbb': FALLEN_BACK,
                                         'one': [*FALLEN_BACK, openrouter.MODEL],
                                         'zzz': [*FALLEN_BACK, openrouter.MODEL]})

    def test_the_takes_tried_least_often_are_sent_first(self):
        self.refused_twice_at_the_front()
        self.run_with_an_outage(
            Transport(reply(status=429), reply(status=429), reply(status=400), reply(status=400)),
            fallback=a_fallback_model)
        self.run_with_an_outage(Transport(*[reply()] * 4, reply(status=400), reply(status=400)),
                                fallback=a_fallback_model)
        self.assertEqual([name for name, voices in self.voices().items() if openrouter.MODEL in voices],
                         ['one', 'zzz'])

    def test_a_refusal_is_never_read_as_an_outage(self):
        self.configure()
        model = self.open_hosted(Transport(reply(status=402)))
        with self.assertRaises(openrouter.CallFailed):
            model.transcribe(PCM, 'en')
        self.assertEqual(model.stopped, 'OpenRouter refused the call (HTTP 402, error code 402)')

    def failed_on(self, status, error):
        model = self.open_hosted(Transport((status, json.dumps({'error': error}).encode())))
        with self.assertRaises(openrouter.CallFailed) as failure:
            model.transcribe(PCM, 'en')
        return type(failure.exception), str(failure.exception), model.stopped

    def test_a_200_that_holds_an_error_is_handled_as_that_error(self):
        self.configure()
        self.assertEqual(self.failed_on(200, {'code': 402}), (
            openrouter.CallFailed, 'HTTP 200, error code 402',
            'OpenRouter refused the call (HTTP 200, error code 402)'))
        self.assertEqual(self.failed_on(200, {'code': 502}), (
            openrouter.Unreachable, 'HTTP 200, error code 502', UNREACHABLE.format('HTTP 200, error code 502')))
        self.assertEqual(self.failed_on(200, {'code': 400}),
                         (openrouter.TakeRefused, 'HTTP 200, error code 400', None))
        for error in ({'message': 'private words'}, 'private words', {'code': '402'}):
            with self.subTest(error):
                self.assertEqual(self.failed_on(200, error), (openrouter.CallFailed, 'HTTP 200, error', None))

    def test_only_an_integer_code_or_a_listed_one_is_repeated(self):
        self.configure()
        cases = [('unsupported_parameter', ', error code unsupported_parameter'), (404, ', error code 404')]
        cases += [(code, '') for code in ('words', 'private words', KEY, KEY[:8], '404', True, 10 ** 30, 4.5,
                                          [404], {'a': KEY}, None)]
        for code, shown in cases:
            with self.subTest(code):
                self.assertEqual(self.failed_on(429, {'code': code, 'message': 'private words'})[1],
                                 'HTTP 429' + shown)
        stored = [failure for record in self.hosted_runs() for failure in record['failures']]
        self.assertEqual(set(stored), {'HTTP 429', 'HTTP 429, error code unsupported_parameter',
                                       'HTTP 429, error code 404'})

    def hosted_runs(self):
        return [json.loads(path.read_text()) for path in (self.folder / 'owner/hosted_runs').glob('*.json')]

    def test_a_refused_run_asks_again_only_with_the_same_demand_and_language(self):
        self.configure()
        sent = []
        for _ in range(2):
            send = Transport(reply(status=400))
            self.run_with_an_outage(send)
            [(_, _, body)] = send.requests
            sent.append(json.loads(body))
        for request in sent:
            self.assertEqual((request['language'], request['provider']['zdr'], request['provider']['data_collection'],
                              request['provider']['only'], request['provider']['allow_fallbacks']),
                             ('en', True, 'deny', ['mistral'], False))

    def open_hosted(self, send):
        return openrouter.open_model(self.folder, environ={'OPENROUTER_API_KEY': KEY}, send=send)

    def test_the_fallback_leaves_alone_the_takes_mistral_had_already_answered(self):
        self.configure()
        self.add_takes('two')
        status, output = self.run_with_an_outage(Transport(reply(), reply(), reply(status=503)),
                                                 fallback=a_fallback_model)
        self.assertEqual(status, 0)
        self.assertEqual([list(take.state.model_outputs) for take in self.corpus.takes()],
                         [['replayed-model', openrouter.MODEL], ['replayed-model', 'Voxtral-Mini-3B-2507']])
        self.assertIn('Takes left without its output: 1.', output)

    def test_the_printed_command_transcribes_only_the_takes_the_fill_would_have(self):
        self.configure()
        self.add_takes('two')
        status, output = self.run_with_an_outage(Transport(reply(), reply(), reply(status=503)))
        self.assertEqual(status, 1)
        self.assertIn('--model voxtral-mini', output)
        status, output, _ = run_main(self.folder, a_fallback_model(), '--model', 'voxtral-mini')
        self.assertEqual(status, 0)
        self.assertEqual([list(take.state.model_outputs) for take in self.corpus.takes()],
                         [['replayed-model', openrouter.MODEL], ['replayed-model', 'Voxtral-Mini-3B-2507']])
        self.assertIn('Not transcribed, Voxtral-Mini-3B-2507 would not vote on them: 1.', output)

    def without_the_local_model(self, send, *arguments):
        self.loaded = []

        def load(name, folder):
            self.loaded.append(name)
            if name:
                unloadable()
            return lambda pcm: HALVES, None

        hosted = functools.partial(openrouter.open_model, environ={'OPENROUTER_API_KEY': KEY}, send=send)
        return captured(run.main, list(arguments), corpus=self.folder, load=load, open_hosted=hosted)

    def test_a_local_model_that_cannot_be_loaded_does_not_keep_the_takes_from_mistral(self):
        self.configure()
        status, output = self.without_the_local_model(Transport(reply(), reply()), '--openrouter')
        self.assertEqual((status, self.loaded, self.outputs()), (1, ['cohere', None], [openrouter.MODEL]))
        self.assertIn('The local model cohere cannot be loaded: No module named made_up', output)
        self.assertIn('Sent through OpenRouter to Mistral:', output)

    def test_without_mistral_a_local_model_that_cannot_be_loaded_ends_the_run(self):
        status, output = self.without_the_local_model(Transport())
        self.assertEqual((status, self.loaded, self.outputs()), (1, ['cohere'], []))
        self.assertIn('The reference run failed: No module named made_up', output)

    def test_the_run_without_a_local_model_still_needs_the_voice_activity_model(self):
        self.configure()
        models = self.root / 'models'
        hosted = functools.partial(openrouter.open_model, environ={'OPENROUTER_API_KEY': KEY}, send=Transport())
        status, output = captured(run.main, ['--openrouter', '--models', str(models)], corpus=self.folder,
                                  open_hosted=hosted)
        self.assertEqual((status, self.outputs()), (1, []))
        self.assertIn(f'The reference run failed: missing model files: {models / "silero_vad.onnx"}\n', output)

    def test_an_outage_is_filled_by_the_fallback_the_config_puts_in_the_hosted_voter_slot(self):
        self.configure()
        (self.folder / 'voters.json').write_text('{"mistral": "whisper"}')
        status, output = self.run_with_an_outage(Transport(TimeoutError()),
                                                 fallback=replaying('whisper-large-v3'))
        self.assertEqual((status, self.loaded, self.outputs()),
                         (0, ['cohere', 'whisper'], ['replayed-model', 'whisper-large-v3']))
        self.assertIn('Filling the hosted Voter slot with whisper-large-v3 on this laptop', output)

    def test_the_first_local_model_is_out_of_memory_before_the_fallback_is_loaded(self):
        self.configure()
        held, alive = [], []

        def local():
            model = a_local_model()
            held.append(weakref.ref(model))
            return model

        def fallback():
            alive.extend(reference() for reference in held)
            return a_fallback_model()

        status, _ = self.run_with_an_outage(Transport(TimeoutError()), local=local, fallback=fallback)
        self.assertEqual((status, alive), (0, [None]))

    def test_a_python_that_cannot_load_the_fallback_names_the_command_that_fills_the_slot(self):
        self.configure()
        status, output = self.run_with_an_outage(Transport(TimeoutError()), '--models', 'some where')
        self.assertEqual((status, self.outputs()), (1, ['replayed-model']))
        self.assertIn('The hosted Reference model is unreachable through OpenRouter (TimeoutError)', output)
        self.assertIn('this Python cannot load Voxtral-Mini-3B-2507: No module named made_up', output)
        repository = Path(run.__file__).resolve().parents[2]
        self.assertIn(f'To fill it, run: {repository}/models/reference-venv/bin/python '
                      f"{repository}/eval/reference_transcripts/run.py --model voxtral-mini --models 'some where'\n",
                      output)

    def test_an_outage_with_nothing_left_to_fill_loads_no_fallback(self):
        self.configure()
        status, output = self.run_with_an_outage(
            Transport(TimeoutError()), '--model', 'voxtral-mini', local=a_fallback_model)
        self.assertEqual((status, self.loaded), (0, ['voxtral-mini']))
        self.assertIn('No take is left for Voxtral-Mini-3B-2507 to fill in', output)

    def forget_outputs(self):
        for name in self.corpus.take_ids():
            (self.folder / 'owner/takes' / name / 'take.json').write_text('{}')

    def help_text(self):
        result = subprocess.run([sys.executable, run.__file__, '--help'], capture_output=True, text=True)
        return ' '.join(result.stdout.split())

    def test_help_states_the_config_and_where_the_audio_goes(self):
        text = self.help_text()
        for stated in ('--openrouter', 'corpus/openrouter.json', 'OPENROUTER_API_KEY', 'corpus/openrouter.key',
                       '"prompt_logging_off": true', '"input_use_off": true', 'OpenRouter (US address), then Mistral',
                       'zero data retention'):
            self.assertIn(stated, text)
        for gone in ('--mistral', 'EU', 'price_per_minute', 'MISTRAL_API_KEY'):
            self.assertNotIn(gone, text)
        readme = (run.REPOSITORY / 'README.md').read_text(encoding='utf-8')
        self.assertIn('OpenRouter (US address), then Mistral', readme)
        self.assertIn('denies data collection. The tool cannot check', readme)
