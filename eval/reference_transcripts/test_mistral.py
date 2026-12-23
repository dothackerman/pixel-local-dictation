import contextlib
import email
import functools
import io
import json
import os
import socket
import subprocess
import sys
import traceback
import wave
from pathlib import Path
from unittest import mock

from owner_corpus.test_store import Workspace, recorded_writes
from reference_transcripts import mistral, run
from reference_transcripts.segment import Word
from reference_transcripts.test_run import HALVES, CorpusWorkspace, ReplayModel, unused_segmenter

CONFIG = {'training_opt_out': True, 'zero_data_retention_requested': True,
          'endpoint': 'https://api.eu.mistral.ai', 'price_per_minute': 0.5, 'currency': 'USD'}
KEY = 'made-up-key-0123'


class Transport:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, url, headers, body):
        self.requests.append((url, headers, body))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def reply(text='made up words', status=200):
    return status, json.dumps({'model': 'voxtral-small-transcribe-3-0', 'text': text, 'language': None,
                               'segments': [], 'usage': {'prompt_audio_seconds': 1}}).encode()


def fields(headers, body):
    message = email.message_from_bytes(b'Content-Type: ' + headers['Content-Type'].encode() + b'\r\n\r\n' + body)
    return [(part.get_param('name', header='content-disposition'), part.get_filename(), part.get_payload(decode=True))
            for part in message.get_payload()]


PCM = b'\x01\x00\r\n\x02\x00' * 4000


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
        (self.folder / 'mistral.json').write_text(json.dumps(config))

    def open(self, send=None, key=KEY):
        environ = {} if key is None else {'MISTRAL_API_KEY': key}
        return mistral.open_model(self.folder, environ=environ, send=send or Transport())


class GateTests(HostedWorkspace):
    def test_a_config_without_both_confirmations_is_refused(self):
        for name in ('training_opt_out', 'zero_data_retention_requested'):
            for value in (None, False, 'true', 1):
                with self.subTest(name=name, value=value):
                    self.configure(**{name: value})
                    with self.assertRaisesRegex(mistral.Refused, name):
                        self.open()

    def test_a_config_naming_anything_but_the_eu_endpoint_is_refused(self):
        for endpoint in (None, 'https://api.mistral.ai', 'https://api.us.mistral.ai', 'http://api.eu.mistral.ai',
                         'https://api.eu.mistral.ai.example.com', 'https://api.eu.mistral.ai@example.com'):
            with self.subTest(endpoint):
                self.configure(endpoint=endpoint)
                with self.assertRaisesRegex(mistral.Refused, 'https://api.eu.mistral.ai'):
                    self.open()

    def test_a_missing_or_unreadable_config_is_refused(self):
        with self.assertRaisesRegex(mistral.Refused, 'mistral.json'):
            self.open()
        for content in (b'{', b'[]', b'\xff'):
            with self.subTest(content):
                (self.folder / 'mistral.json').write_bytes(content)
                with self.assertRaisesRegex(mistral.Refused, 'mistral.json'):
                    self.open()

    def test_a_config_without_a_usable_price_and_currency_is_refused(self):
        cases = [('price_per_minute', value) for value in (None, '0.5', True, -1, float('nan'), float('inf'))]
        cases += [('currency', value) for value in (None, '', 5)]
        for name, value in cases:
            with self.subTest(name=name, value=value):
                self.configure(**{name: value})
                with self.assertRaisesRegex(mistral.Refused, name):
                    self.open()


class RequestTests(HostedWorkspace):
    def setUp(self):
        super().setUp()
        self.configure()

    def test_the_request_is_transcription_only_with_a_forced_language_and_no_prompt(self):
        send = Transport(reply())
        self.open(send).transcribe(PCM, 'de')
        [(url, headers, body)] = send.requests
        self.assertEqual(url, 'https://api.eu.mistral.ai/v1/audio/transcriptions')
        self.assertEqual(sorted(headers), ['Authorization', 'Content-Type'])
        self.assertEqual(headers['Authorization'], 'Bearer ' + KEY)
        sent = fields(headers, body)
        self.assertEqual([name for name, _, _ in sent], ['model', 'language', 'file'])
        self.assertEqual(sent[0][2], b'voxtral-small-transcribe-3-0')
        self.assertEqual(sent[1][2], b'de')
        self.assertEqual(sent[2][1], 'take.wav')
        with wave.open(io.BytesIO(sent[2][2])) as audio:
            self.assertEqual((audio.getframerate(), audio.getnchannels(), audio.getsampwidth()), (16000, 1, 2))
            self.assertEqual(audio.readframes(audio.getnframes()), PCM)

    def test_the_words_of_the_reply_carry_no_times(self):
        model = self.open(Transport(reply(' Twenty five,  done. ')))
        self.assertEqual(model.transcribe(PCM, 'en'),
                         [Word('Twenty', None, None), Word('five,', None, None), Word('done.', None, None)])
        self.assertEqual(model.name, 'voxtral-small-transcribe-3-0')

    def test_an_answer_that_is_not_a_transcript_fails_without_repeating_it(self):
        answers = [reply('private words', status=401), (200, b'private words'), (200, b'{"text": null}'),
                   (200, b'[]'), OSError('private words'), ValueError(KEY)]
        for answer in answers:
            with self.subTest(answer):
                with self.assertRaises(mistral.CallFailed) as failure:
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
        (self.folder / 'mistral.key').write_text('key-from-the-file\n')
        self.assertEqual(self.sent_key(key=None), 'Bearer key-from-the-file')
        self.assertEqual(self.sent_key(), 'Bearer ' + KEY)

    def test_without_a_key_nothing_is_opened(self):
        for key in (None, '', '  '):
            with self.subTest(key):
                with self.assertRaisesRegex(mistral.Refused, 'MISTRAL_API_KEY.*mistral.key'):
                    self.open(key=key)

    def test_a_malformed_key_is_refused_without_repeating_it(self):
        for key in ('private\nkey', 'private key', 'privaté-key', 'private\x00key'):
            with self.subTest(ascii(key)):
                with self.assertRaises(mistral.Refused) as refusal:
                    self.open(key=key)
                self.assertNotIn('priva', ''.join(traceback.format_exception(refusal.exception)))
        (self.folder / 'mistral.key').write_bytes(b'private\xffkey')
        with self.assertRaises(mistral.Refused) as refusal:
            self.open(key=None)
        self.assertNotIn('priva', ''.join(traceback.format_exception(refusal.exception)))

    def test_the_key_is_not_in_the_printed_form_of_the_model(self):
        model = self.open()
        self.assertNotIn(KEY, repr(model) + str(model))


class SenderTests(HostedWorkspace):
    def test_the_default_sender_posts_once_over_https_and_follows_no_redirect(self):
        opened = []

        class Connection:
            def __init__(self, host, **options):
                opened.append([host])

            def request(self, method, path, body, headers):
                opened[-1] += [method, path, body, headers]

            def getresponse(self):
                return mock.Mock(status=307, read=lambda: b'moved')

            def close(self):
                opened[-1].append('closed')

        with mock.patch('http.client.HTTPSConnection', Connection):
            answer = mistral.post('https://api.eu.mistral.ai/v1/audio/transcriptions', {'A': 'b'}, b'sound')
        self.assertEqual(answer, (307, b'moved'))
        self.assertEqual(opened, [['api.eu.mistral.ai', 'POST', '/v1/audio/transcriptions', b'sound', {'A': 'b'},
                                   'closed']])


HALF_A_MINUTE = bytes(2 * 16000 * 30)


class CostTests(HostedWorkspace):
    def setUp(self):
        super().setUp()
        self.configure()

    def test_a_batch_records_the_minutes_sent_and_their_cost_at_the_configured_price(self):
        model = self.open(Transport(reply(), reply(), reply()))
        for _ in range(3):
            model.transcribe(HALF_A_MINUTE, 'en')
        [record] = self.corpus.batch_records()
        self.assertEqual((record['audio_minutes'], record['cost'], record['currency'], record['price_per_minute']),
                         (1.5, 0.75, 'USD', 0.5))
        self.assertEqual((record['model'], record['endpoint'], record['calls'], record['failures']),
                         ('voxtral-small-transcribe-3-0', 'https://api.eu.mistral.ai', 3, []))
        self.assertEqual((model.minutes, model.cost, model.currency), (1.5, 0.75, 'USD'))

    def test_every_batch_has_its_own_record(self):
        for price in (0.5, 0.25):
            self.configure(price_per_minute=price)
            self.open(Transport(reply())).transcribe(HALF_A_MINUTE, 'en')
        self.assertEqual(sorted(record['cost'] for record in self.corpus.batch_records()), [0.125, 0.25])

    def test_audio_counts_as_sent_before_the_call_and_stays_counted_when_it_fails(self):
        seen = []

        def send(url, headers, body):
            seen.extend(record['audio_minutes'] for record in self.corpus.batch_records())
            return reply(status=404)

        model = self.open(send)
        with self.assertRaises(mistral.CallFailed):
            model.transcribe(HALF_A_MINUTE, 'en')
        [record] = self.corpus.batch_records()
        self.assertEqual((seen, record['audio_minutes'], record['cost'], record['failures']),
                         ([0.5], 0.5, 0.25, ['HTTP 404']))

    def test_the_record_stays_inside_the_corpus_and_holds_no_key_or_transcript(self):
        with recorded_writes() as writes:
            self.open(Transport(reply('private words'))).transcribe(HALF_A_MINUTE, 'en')
        inside = self.folder.resolve()
        self.assertTrue(writes)
        self.assertEqual([w for w in writes if not Path(os.fsdecode(w)).resolve().is_relative_to(inside)], [])
        [path] = (self.folder / 'owner/batches').iterdir()
        self.assertNotIn(KEY, path.read_text())
        self.assertNotIn('private', path.read_text())


class RunTests(CorpusWorkspace):
    def setUp(self):
        super().setUp()
        refuse_the_network(self)
        self.add_takes('one', record={'language': 'de'})
        (self.folder / 'mistral.json').write_text(json.dumps(CONFIG))

    def open(self, send):
        return mistral.open_model(self.folder, environ={'MISTRAL_API_KEY': KEY}, send=send)

    def test_the_whole_take_goes_in_one_call_and_its_words_belong_to_no_segment(self):
        send = Transport(reply('Zwanzig Uhr.'))
        run.run_corpus(self.corpus, lambda pcm: HALVES, self.open(send))
        [(_, headers, body)] = send.requests
        with wave.open(io.BytesIO(fields(headers, body)[2][2])) as sent:
            self.assertEqual(sent.getnframes(), 8000)
        [take] = self.corpus.takes()
        output = take.state.model_outputs['voxtral-small-transcribe-3-0']
        self.assertEqual(output['language'], 'de')
        self.assertEqual(output['raw'], [{'text': 'Zwanzig', 'start': None, 'end': None, 'segment': None},
                                         {'text': 'Uhr.', 'start': None, 'end': None, 'segment': None}])
        self.assertEqual([word['segment'] for word in output['normalised']], [None] * len(output['normalised']))
        self.assertEqual(take.state.segments, [{'start': 0.0, 'end': 0.25}, {'start': 0.25, 'end': 0.5}])

    def test_a_rerun_sends_nothing_again(self):
        run.run_corpus(self.corpus, lambda pcm: HALVES, self.open(Transport(reply())))
        send = Transport()
        summary = run.run_corpus(self.corpus, unused_segmenter, self.open(send))
        self.assertEqual((summary.done, send.requests), (1, []))


class CommandTests(CorpusWorkspace):
    def setUp(self):
        super().setUp()
        refuse_the_network(self)
        self.add_takes('one')

    def configure(self, **changes):
        (self.folder / 'mistral.json').write_text(json.dumps({**CONFIG, **changes}))

    def run_command(self, send, *arguments, local=None):
        output, errors = io.StringIO(), io.StringIO()
        local = local or ReplayModel([('local', None, None)], [])
        loaded = []

        def load(models):
            loaded.append(models)
            return lambda pcm: HALVES, local

        hosted = functools.partial(mistral.open_model, environ={'MISTRAL_API_KEY': KEY}, send=send)
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = run.main(list(arguments), corpus=self.folder, load=load, hosted=hosted)
        return status, output.getvalue() + errors.getvalue(), loaded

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
        status, output, _ = self.run_command(Transport(reply('private words')), '--mistral')
        self.assertEqual(status, 0)
        self.assertEqual(self.outputs(), ['replayed-model', 'voxtral-small-transcribe-3-0'])
        self.assertIn('The reference run with voxtral-small-transcribe-3-0: 1 transcribed', output)
        self.assertIn('Sent to Mistral: 0.01 minutes of audio, 0.0042 USD.', output)
        self.assertNotIn('private', output)

    def test_a_refused_gate_stops_the_run_before_any_model_or_take(self):
        self.configure(training_opt_out=False)
        send = Transport()
        status, output, loaded = self.run_command(send, '--mistral')
        self.assertEqual((status, send.requests, loaded, self.outputs()), (1, [], [], []))
        self.assertIn('The reference run failed: mistral.json must set "training_opt_out" to true', output)

    def test_a_failed_call_is_named_with_its_status_and_without_the_key_or_answer(self):
        self.configure()
        status, output, _ = self.run_command(Transport(reply('private ' + KEY, status=401)), '--mistral')
        self.assertEqual((status, self.outputs()), (1, ['replayed-model']))
        self.assertIn('Failed, rerun to retry: one (CallFailed)', output)
        self.assertIn('Failed calls to Mistral: HTTP 401', output)
        self.assertNotIn(KEY, output)
        self.assertNotIn('private', output)

    def test_help_states_the_config_and_what_zero_data_retention_does_not_cover(self):
        result = subprocess.run([sys.executable, run.__file__, '--help'], capture_output=True, text=True)
        text = ' '.join(result.stdout.split())
        for stated in ('--mistral', 'corpus/mistral.json', 'MISTRAL_API_KEY', 'training_opt_out',
                       'zero_data_retention_requested', 'price_per_minute', 'Public Preview'):
            self.assertIn(stated, text)
