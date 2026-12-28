import unicodedata

from owner_corpus.store import RATE
from reference_transcripts.local_model import LocalModel
from reference_transcripts.segment import pcm_to_samples, timed_words

MODEL = 'Qwen3-ASR-1.7B'
ALIGNER = 'Qwen3-ForcedAligner-0.6B'
SHARED_FILES = ('config.json', 'preprocessor_config.json', 'tokenizer_config.json', 'chat_template.json',
                'vocab.json', 'merges.txt')
MODEL_FILES = (*SHARED_FILES, 'model.safetensors.index.json', 'model-00001-of-00002.safetensors',
               'model-00002-of-00002.safetensors')
ALIGNER_FILES = (*SHARED_FILES, 'model.safetensors')
LANGUAGE_NAMES = {'de': 'German', 'en': 'English'}
LANGUAGE_CODES = {name: code for code, name in LANGUAGE_NAMES.items()}
DETECTION_TOKENS = 4


class Qwen:
    name = MODEL
    detects_language = True

    def __init__(self, model, array):
        self.model = model
        self.array = array

    def detect_language(self, audio):
        bound, self.model.max_new_tokens = self.model.max_new_tokens, DETECTION_TOKENS
        try:
            [result] = self.model.transcribe(self._waveform(audio), language=None)
        finally:
            self.model.max_new_tokens = bound
        return LANGUAGE_CODES.get(result.language, result.language) or None

    def _waveform(self, audio):
        return self.array(pcm_to_samples(audio)), RATE

    def transcribe(self, audio, language):
        [result] = self.model.transcribe(
            self._waveform(audio), language=LANGUAGE_NAMES[language], return_time_stamps=True)
        aligned = [(item.text, (item.start_time, item.end_time)) for item in result.time_stamps or []]
        return timed_words(result.text.split(), aligned, _form)


def load(models):
    import numpy
    import torch
    from qwen_asr import Qwen3ASRModel
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    options = {'dtype': 'auto' if device == 'cuda' else torch.float32, 'device_map': device, 'local_files_only': True}
    model = Qwen3ASRModel.from_pretrained(
        str(models / MODEL), forced_aligner=str(models / ALIGNER), forced_aligner_kwargs=dict(options), **options)
    return Qwen(model, numpy.asarray)


LOCAL = LocalModel(name=MODEL, lineage='qwen', environment='models/qwen-venv',
                   files=(*(f'{MODEL}/{name}' for name in MODEL_FILES), *(f'{ALIGNER}/{name}' for name in ALIGNER_FILES)),
                   load=load, detects_language=Qwen.detects_language)


def _form(word):
    return ''.join(letter for letter in word if letter == "'" or unicodedata.category(letter)[0] in 'LN')
