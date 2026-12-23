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

MODEL = 'voxtral-small-transcribe-3-0'
LINEAGE = 'whisper'
ENDPOINT = 'https://api.eu.mistral.ai'
PATH = '/v1/audio/transcriptions'
TIMEOUT_SECONDS = 600
CONFIG = 'mistral.json'
KEY_FILE = 'mistral.key'
KEY_VARIABLE = 'MISTRAL_API_KEY'
CONFIRMATIONS = ('training_opt_out', 'zero_data_retention_requested')
HELP = (f'also send the speech segments of each take not yet done to Mistral {MODEL} through {ENDPOINT}: '
        f'that audio leaves this laptop. Needs corpus/{CONFIG} with "training_opt_out": true, '
        f'"zero_data_retention_requested": true, "endpoint": "{ENDPOINT}", "price_per_minute": a number (with any '
        f'EU upcharge) and "currency", and the API key in {KEY_VARIABLE} or corpus/{KEY_FILE}. Per the Mistral '
        'documentation, zero data retention does not cover Public Preview models, and this model is one.')


class Refused(ValueError):
    pass


class CallFailed(Exception):
    pass


class NotSent(Exception):
    pass


@dataclass(frozen=True)
class CheckedConfig:
    path: Path
    price_per_minute: float = field(init=False)
    currency: str = field(init=False)

    def __post_init__(self):
        config = _checked(self.path)
        object.__setattr__(self, 'price_per_minute', config['price_per_minute'])
        object.__setattr__(self, 'currency', config['currency'])


@dataclass
class Usage:
    price_per_minute: float
    currency: str
    calls: int = 0
    seconds: float = 0
    failures: list = field(default_factory=list)

    @property
    def minutes(self):
        return self.seconds / 60

    @property
    def cost(self):
        return self.minutes * self.price_per_minute

    def since(self, seconds):
        added = Usage(self.price_per_minute, self.currency, seconds=self.seconds - seconds)
        if not added.seconds:
            return None
        return {'audio_minutes': added.minutes, 'cost': added.cost, 'currency': added.currency}

    def stored(self):
        return {'calls': self.calls, 'failures': self.failures, 'audio_minutes': self.minutes,
                'price_per_minute': self.price_per_minute, 'currency': self.currency, 'cost': self.cost}

    def line(self):
        line = f'Sent to Mistral: {self.minutes:.2f} minutes of audio, {self.cost:.4f} {self.currency}.'
        if self.failures:
            line += '\nFailed calls to Mistral: ' + ', '.join(sorted(set(self.failures)))
        return line


class Voxtral:
    name = MODEL

    def __init__(self, corpus, config, key, send):
        if type(config) is not CheckedConfig:
            raise Refused('the hosted Reference model starts only from a checked config')
        self.usage = Usage(config.price_per_minute, config.currency)
        self._corpus = corpus
        self._key = key
        self._send = send
        started = datetime.now(timezone.utc)
        self._started = started.isoformat(timespec='seconds')
        self._run_id = f'{started:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}'
        self.outage = None

    def transcribe(self, audio, language):
        content_type, body = _multipart({'model': MODEL, 'language': language}, _wav(audio))
        headers = {'Authorization': f'Bearer {self._key}', 'Content-Type': content_type}
        self.usage.calls += 1
        left_the_laptop = True
        try:
            return self._call(headers, body)
        except NotSent as error:
            left_the_laptop = False
            self.usage.failures.append(f'not sent: {error}')
            raise self._lost(self.usage.failures[-1]) from None
        except CallFailed as failure:
            self.usage.failures.append(str(failure))
            raise
        finally:
            if left_the_laptop:
                self.usage.seconds += len(audio) / 2 / RATE
            self._corpus.save_hosted_run_cost(self._run_id, {
                'model': MODEL, 'endpoint': ENDPOINT, 'started': self._started, **self.usage.stored()})

    def _call(self, headers, body):
        try:
            status, content = self._send(ENDPOINT + PATH, headers, body)
        except (NotSent, CallFailed):
            raise
        except TimeoutError as error:
            raise self._lost(type(error).__name__) from None
        except Exception as error:
            raise CallFailed(type(error).__name__) from None
        if 500 <= status <= 599:
            raise self._lost(f'HTTP {status}')
        if status != 200:
            raise CallFailed(f'HTTP {status}')
        return [Word(word, None, None) for word in _text(content).split()]

    def _lost(self, reason):
        self.outage = reason
        return CallFailed(reason)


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


def _multipart(fields, audio):
    boundary = uuid.uuid4().hex
    parts = [(f'name="{name}"', value.encode()) for name, value in fields.items()]
    parts.append(('name="file"; filename="take.wav"\r\nContent-Type: audio/wav', audio))
    body = b''.join(f'--{boundary}\r\nContent-Disposition: form-data; {head}\r\n\r\n'.encode() + content + b'\r\n'
                    for head, content in parts)
    return f'multipart/form-data; boundary={boundary}', body + f'--{boundary}--\r\n'.encode()


def _wav(pcm):
    out = io.BytesIO()
    with wave.open(out, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        audio.writeframes(pcm)
    return out.getvalue()


def _text(content):
    try:
        text = json.loads(content)['text']
        if not isinstance(text, str):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise CallFailed('no transcript in the answer') from None
    return text


def _checked(path):
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(config, dict):
            raise ValueError
    except (OSError, ValueError):
        raise Refused(f'no readable JSON object in {path}') from None
    for name in CONFIRMATIONS:
        if config.get(name) is not True:
            raise Refused(f'{path.name} must set "{name}" to true')
    if config.get('endpoint') != ENDPOINT:
        raise Refused(f'{path.name} must set "endpoint" to {ENDPOINT}')
    price = config.get('price_per_minute')
    if type(price) not in (int, float) or not math.isfinite(price) or price < 0:
        raise Refused(f'{path.name} must set "price_per_minute" to a number of at least 0')
    if not isinstance(config.get('currency'), str) or not config['currency']:
        raise Refused(f'{path.name} must name the "currency" of the price')
    return config
