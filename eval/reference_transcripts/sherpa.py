import array

from owner_corpus.store import RATE
from reference_transcripts.segment import Segment

LONGEST_SEGMENT = 30 * RATE
def samples(pcm):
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
        heard = samples(pcm)
        detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=len(heard) / RATE + 10)
        window = config.silero_vad.window_size
        segments = []
        for offset in range(0, len(heard), window):
            detector.accept_waveform(heard[offset:offset + window])
            _drain(detector, segments, len(heard))
        detector.flush()
        _drain(detector, segments, len(heard))
        return segments

    return cut


def _drain(detector, segments, total):
    while not detector.empty():
        start = detector.front.start
        end = min(start + len(detector.front.samples), total)
        segments += [Segment(piece, min(piece + LONGEST_SEGMENT, end))
                     for piece in range(start, end, LONGEST_SEGMENT)]
        detector.pop()


def load(models):
    vad_model = models / 'silero_vad.onnx'
    if not vad_model.is_file():
        raise FileNotFoundError(f'missing model files: {vad_model}')
    import sherpa_onnx
    return segmenter(sherpa_onnx, vad_model)
