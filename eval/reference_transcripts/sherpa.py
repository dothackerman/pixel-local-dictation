import array
import os
from pathlib import Path

from owner_corpus.store import RATE
from reference_transcripts.run import Word

LONGEST_SEGMENT = 30 * RATE
MODEL = 'sherpa-onnx-cohere-transcribe-14-lang-int8-2026-04-01'
MODEL_FILES = ('encoder.int8.onnx', 'encoder.int8.onnx.data', 'decoder.int8.onnx', 'tokens.txt')


class Cohere:
    name = 'cohere-transcribe-03-2026-int8'

    def __init__(self, recognizer):
        self.recognizer = recognizer

    def transcribe(self, segments, language):
        return [self._decode(segment.pcm, language) for segment in segments]

    def _decode(self, pcm, language):
        stream = self.recognizer.create_stream()
        stream.set_option('language', language)
        stream.accept_waveform(RATE, _samples(pcm))
        self.recognizer.decode_stream(stream)
        return [Word(text, None, None) for text in stream.result.text.split()]


def _samples(pcm):
    return array.array('f', (value / 32768 for value in array.array('h', pcm)))


def segmenter(sherpa_onnx, vad_model):
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = str(vad_model)
    config.silero_vad.threshold = 0.5
    config.silero_vad.min_silence_duration = 0.5
    config.silero_vad.min_speech_duration = 0.25
    config.silero_vad.max_speech_duration = 20
    config.sample_rate = RATE

    def cut(pcm):
        samples = _samples(pcm)
        detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=len(samples) / RATE + 10)
        window = config.silero_vad.window_size
        spans = []
        for offset in range(0, len(samples), window):
            detector.accept_waveform(samples[offset:offset + window])
            _drain(detector, spans, len(samples))
        detector.flush()
        _drain(detector, spans, len(samples))
        return spans

    return cut


def _drain(detector, spans, total):
    while not detector.empty():
        start = detector.front.start
        end = min(start + len(detector.front.samples), total)
        spans += [(cut, min(cut + LONGEST_SEGMENT, end)) for cut in range(start, end, LONGEST_SEGMENT)]
        detector.pop()


def load(models):
    vad_model, folder = models / 'silero_vad.onnx', models / MODEL
    missing = [str(path) for path in (vad_model, *(folder / name for name in MODEL_FILES)) if not path.is_file()]
    if missing:
        raise FileNotFoundError('missing model files: ' + ', '.join(missing))
    import sherpa_onnx
    recognizer = sherpa_onnx.OfflineRecognizer.from_cohere_transcribe(
        encoder=str(folder / 'encoder.int8.onnx'), decoder=str(folder / 'decoder.int8.onnx'),
        tokens=str(folder / 'tokens.txt'), num_threads=os.cpu_count(), use_punct=True, use_itn=True,
        provider='cuda' if Path('/dev/nvidia0').exists() else 'cpu')
    return segmenter(sherpa_onnx, vad_model), Cohere(recognizer)
