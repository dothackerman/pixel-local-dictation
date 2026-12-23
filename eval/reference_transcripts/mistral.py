import http.client
import io
import json
import math
import os
import urllib.parse
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path

from owner_corpus.store import RATE, OwnerCorpus
from reference_transcripts.segment import Word

MODEL = 'voxtral-small-transcribe-3-0'
ENDPOINT = 'https://api.eu.mistral.ai'
PATH = '/v1/audio/transcriptions'
TIMEOUT_SECONDS = 600
CONFIG = 'mistral.json'
KEY_FILE = 'mistral.key'
KEY_VARIABLE = 'MISTRAL_API_KEY'
CONFIRMATIONS = ('training_opt_out', 'zero_data_retention_requested')
HELP = (f'also send each take not yet done, whole, to Mistral {MODEL} through {ENDPOINT}: its audio leaves this '
        f'laptop. Needs corpus/{CONFIG} with "training_opt_out": true, "zero_data_retention_requested": true, '
        f'"endpoint": "{ENDPOINT}", "price_per_minute": a number (with any EU upcharge) and "currency", and the '
        f'API key in {KEY_VARIABLE} or corpus/{KEY_FILE}. Per the Mistral documentation, zero data retention does '
        'not cover Public Preview models, and this model is one.')


class Refused(ValueError):
    pass


class CallFailed(Exception):
    pass


class Voxtral:
    name = MODEL
    whole_take = True

    def __init__(self, corpus, config, key, send):
        self.currency = config['currency']
        self.failures = []
        self.calls = 0
        self._seconds = 0
        self._price = config['price_per_minute']
        self._corpus = corpus
        self._key = key
        self._send = send
        started = datetime.now(timezone.utc)
        self._started = started.isoformat(timespec='seconds')
        self._batch = f'{started:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}'

    @property
    def minutes(self):
        return self._seconds / 60

    @property
    def cost(self):
        return self.minutes * self._price

    def sent(self):
        line = f'Sent to Mistral: {self.minutes:.2f} minutes of audio, {self.cost:.4f} {self.currency}.'
        if self.failures:
            line += '\nFailed calls to Mistral: ' + ', '.join(sorted(set(self.failures)))
        return line

    def transcribe(self, audio, language):
        content_type, body = _multipart({'model': MODEL, 'language': language}, _wav(audio))
        headers = {'Authorization': f'Bearer {self._key}', 'Content-Type': content_type}
        self.calls += 1
        self._seconds += len(audio) / 2 / RATE
        self._record()
        try:
            return self._call(headers, body)
        except CallFailed as failure:
            self.failures.append(str(failure))
            self._record()
            raise

    def _call(self, headers, body):
        try:
            status, content = self._send(ENDPOINT + PATH, headers, body)
        except Exception as error:
            raise CallFailed(type(error).__name__) from None
        if status != 200:
            raise CallFailed(f'HTTP {status}')
        return [Word(word, None, None) for word in _text(content).split()]

    def _record(self):
        self._corpus.save_batch_record(self._batch, {
            'model': MODEL, 'endpoint': ENDPOINT, 'started': self._started, 'calls': self.calls,
            'failures': self.failures, 'audio_minutes': self.minutes, 'price_per_minute': self._price,
            'currency': self.currency, 'cost': self.cost})


def post(url, headers, body):
    address = urllib.parse.urlsplit(url)
    connection = http.client.HTTPSConnection(address.netloc, timeout=TIMEOUT_SECONDS)
    try:
        connection.request('POST', address.path, body, headers)
        answer = connection.getresponse()
        return answer.status, answer.read()
    finally:
        connection.close()


def open_model(corpus, environ=os.environ, send=post):
    config = _config(Path(corpus) / CONFIG)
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


def _config(path):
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
