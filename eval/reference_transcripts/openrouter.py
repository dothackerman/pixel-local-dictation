import base64
import http.client
import io
import json
import math
import os
import urllib.parse
import uuid
import wave
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from owner_corpus.store import RATE, OwnerCorpus
from reference_transcripts.segment import Word

MODEL = 'mistralai/voxtral-small-transcribe-3-1'
LINEAGE = 'whisper'
PROVIDER = 'mistral'
ENDPOINT = 'https://openrouter.ai'
PATH = '/api/v1/audio/transcriptions'
TIMEOUT_SECONDS = 600
ERROR_CODES = ('authentication_error', 'insufficient_credits', 'invalid_request_error', 'not_found_error',
               'permission_error', 'rate_limit_exceeded', 'server_error', 'timeout', 'unsupported_parameter',
               'unsupported_value')
CURRENCY = 'USD'
CONFIG = 'openrouter.json'
KEY_FILE = 'openrouter.key'
KEY_VARIABLE = 'OPENROUTER_API_KEY'
CONFIRMATIONS = ('prompt_logging_off', 'input_use_off')
STOPPING_STATUSES = (401, 402, 404)
TAKE_STATUSES = (400, 403)
TAKE_REFUSALS_THAT_STOP = 2
HELP = (f'also send the speech segments of each take not yet done to Mistral {MODEL} through OpenRouter: that audio '
        'leaves this laptop and goes to OpenRouter (US address), then Mistral. Every request names Mistral as the only '
        'provider with no fallback, demands zero data retention and denies data collection. Needs '
        f'corpus/{CONFIG} with "prompt_logging_off": true and "input_use_off": true, which confirm that both are off '
        f'in the privacy settings of the OpenRouter account, and the API key in {KEY_VARIABLE} or corpus/{KEY_FILE}.')


class Refused(ValueError):
    pass


class CallFailed(Exception):
    pass


class Unreachable(CallFailed):
    pass


class TakeRefused(CallFailed):
    pass


class NotSent(Exception):
    pass


@dataclass(frozen=True)
class CheckedConfig:
    path: Path

    def __post_init__(self):
        _check(self.path)


@dataclass(frozen=True)
class Sent:
    seconds: float
    reported_seconds: float | None
    cost: float | None


@dataclass
class Usage:
    sent: list = field(default_factory=list)
    calls: int = 0
    failures: list = field(default_factory=list)

    @property
    def seconds(self):
        return sum(call.seconds for call in self.sent)

    @property
    def reported_seconds(self):
        return _sum(call.reported_seconds for call in self.sent)

    @property
    def cost(self):
        return _sum(call.cost for call in self.sent)

    def mark(self):
        return len(self.sent)

    def since(self, mark):
        added = self.sent[mark:]
        return Usage(added)._amounts() if added else None

    def _amounts(self):
        return {'audio_minutes': self.seconds / 60, 'reported_seconds': self.reported_seconds, 'cost': self.cost,
                'currency': CURRENCY, 'unreported_seconds': self._unreported()}

    def _unreported(self):
        return sum(call.seconds for call in self.sent if call.cost is None)

    def stored(self):
        return {'calls': self.calls, 'failures': self.failures, **self._amounts()}

    def line(self):
        unreported = self._unreported()
        if self.cost is None:
            cost = 'cost not reported' if unreported else f'cost 0 {CURRENCY}'
        else:
            cost = f'cost {self.cost:.6f} {CURRENCY}'
            if unreported:
                cost += f'; cost not reported for {unreported / 60:.2f} minutes of it'
        line = f'Sent through OpenRouter to Mistral: {self.seconds / 60:.2f} minutes of audio, {cost}.'
        if self.failures:
            line += '\nFailed calls to OpenRouter: ' + ', '.join(sorted(set(self.failures)))
        return line


def _sum(amounts):
    reported = [amount for amount in amounts if amount is not None]
    return sum(reported) if reported else None


def _amount(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


class Voxtral:
    name = MODEL

    def __init__(self, corpus, config, key, send):
        if type(config) is not CheckedConfig:
            raise Refused('the hosted Reference model starts only from a checked config')
        self.usage = Usage()
        self._corpus = corpus
        self._key = key
        self._send = send
        started = datetime.now(timezone.utc)
        self._started = started.isoformat(timespec='seconds')
        self._run_id = f'{started:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}'
        self.stopped = None
        self._refused_in_a_row = 0

    def transcribe(self, audio, language):
        body = _request(audio, language)
        headers = {'Authorization': f'Bearer {self._key}', 'Content-Type': 'application/json'}
        self.usage.calls += 1
        left_the_laptop = True
        reported = {}
        try:
            return self._call(headers, body, reported)
        except NotSent as error:
            left_the_laptop = False
            self.usage.failures.append(f'not sent: {error}')
            raise self._lost(self.usage.failures[-1]) from None
        except CallFailed as failure:
            self.usage.failures.append(str(failure))
            raise
        finally:
            if left_the_laptop:
                self.usage.sent.append(Sent(len(audio) / 2 / RATE, _amount(reported.get('seconds')),
                                            _amount(reported.get('cost'))))
            self._corpus.save_hosted_run_cost(self._run_id, {
                'model': MODEL, 'endpoint': ENDPOINT, 'started': self._started, **self.usage.stored()})

    def _call(self, headers, body, reported):
        try:
            status, content = self._send(ENDPOINT + PATH, headers, body)
        except (NotSent, CallFailed):
            raise
        except TimeoutError as error:
            raise self._lost(type(error).__name__) from None
        except Exception as error:
            raise CallFailed(type(error).__name__) from None
        answer = _object(content)
        usage = answer.get('usage')
        if isinstance(usage, dict):
            reported.update(usage)
        if status != 200 or answer.get('error') is not None:
            raise self._failed(status, _error_code(answer))
        words = [Word(word, None, None) for word in _text(answer).split()]
        self._refused_in_a_row = 0
        return words

    def _failed(self, status, code):
        failure = f'HTTP {status}'
        if code is not None:
            failure += f', error code {code}'
        elif status == 200:
            failure += ', error'
        meant = code if status == 200 and type(code) is int else status
        if meant == 408 or 500 <= meant <= 599:
            return self._lost(failure)
        if meant in STOPPING_STATUSES:
            self.stopped = f'OpenRouter refused the call ({failure})'
        if meant not in TAKE_STATUSES:
            return CallFailed(failure)
        self._refused_in_a_row += 1
        if self._refused_in_a_row == TAKE_REFUSALS_THAT_STOP:
            self.stopped = f'OpenRouter refused two calls in a row ({failure})'
        return TakeRefused(failure)

    def _lost(self, reason):
        self.stopped = f'The hosted Reference model is unreachable through OpenRouter ({reason})'
        return Unreachable(reason)


def _post(url, headers, body):
    address = urllib.parse.urlsplit(url)
    connection = http.client.HTTPSConnection(address.netloc, timeout=TIMEOUT_SECONDS)
    try:
        try:
            connection.connect()
        except Exception as error:
            raise NotSent(type(error).__name__) from None
        try:
            connection.request('POST', address.path, body, headers)
        except OSError as failed:
            try:
                return _answer(connection)
            except (OSError, http.client.HTTPException):
                raise CallFailed(type(failed).__name__) from None
        return _answer(connection)
    finally:
        connection.close()


def _answer(connection):
    answer = connection.getresponse()
    try:
        content = answer.read()
    except (OSError, http.client.HTTPException):
        if answer.status == 200:
            raise
        content = b''
    return answer.status, content


def open_model(corpus, environ=os.environ, send=_post):
    config = CheckedConfig(Path(corpus) / CONFIG)
    return Voxtral(OwnerCorpus(corpus), config, _key(Path(corpus) / KEY_FILE, environ), send)


def _key(path, environ):
    key = environ.get(KEY_VARIABLE, '').strip()
    if not key and path.is_file():
        key = path.read_bytes().decode('latin-1').strip()
    if not key:
        raise Refused(f'no API key: set {KEY_VARIABLE} or write it to {path}')
    if not (key.isascii() and key.isprintable()) or ' ' in key:
        raise Refused(f'the API key in {KEY_VARIABLE} or {path} is not one line of printable characters')
    return key


def _request(audio, language):
    return json.dumps({
        'model': MODEL,
        'language': language,
        'input_audio': {'data': base64.b64encode(_wav(audio)).decode('ascii'), 'format': 'wav'},
        'provider': {'only': [PROVIDER], 'allow_fallbacks': False, 'zdr': True, 'data_collection': 'deny'},
    }).encode()


def _wav(pcm):
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        audio.writeframes(pcm)
    return out.getvalue()


def _object(content):
    try:
        answer = json.loads(content)
    except (ValueError, RecursionError):
        return {}
    return answer if isinstance(answer, dict) else {}


def _error_code(answer):
    error = answer.get('error')
    code = error.get('code') if isinstance(error, dict) else None
    if type(code) is int and 100 <= code <= 599:
        return code
    return code if isinstance(code, str) and code in ERROR_CODES else None


def _text(answer):
    text = answer.get('text')
    if not isinstance(text, str):
        raise CallFailed('no transcript in the answer')
    return text


def _check(path):
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(config, dict):
            raise ValueError
    except (OSError, ValueError):
        raise Refused(f'no readable JSON object in {path}') from None
    for name in CONFIRMATIONS:
        if config.get(name) is not True:
            raise Refused(f'{path.name} must set "{name}" to true')
