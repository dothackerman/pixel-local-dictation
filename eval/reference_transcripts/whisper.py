from owner_corpus.store import RATE
from reference_transcripts.local_model import LocalModel
from reference_transcripts.segment import pcm_to_samples, timed_words

MODEL = 'whisper-large-v3'
MODEL_FILES = ('config.json', 'generation_config.json', 'preprocessor_config.json', 'model.safetensors',
               'tokenizer.json', 'tokenizer_config.json', 'vocab.json', 'merges.txt', 'normalizer.json',
               'added_tokens.json', 'special_tokens_map.json')


class Whisper:
    name = MODEL

    def __init__(self, recognise, array):
        self.recognise = recognise
        self.array = array

    def transcribe(self, audio, language):
        result = self.recognise(
            {'raw': self.array(pcm_to_samples(audio)), 'sampling_rate': RATE}, return_timestamps='word',
            generate_kwargs={'language': language, 'task': 'transcribe', 'num_beams': 1})
        return timed_words(result['text'].split(), _whole_words(result['chunks']), str.strip)


def load(models):
    folder = models / MODEL
    import numpy
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    processor = AutoProcessor.from_pretrained(folder, local_files_only=True)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        folder, local_files_only=True, dtype='auto' if device == 'cuda' else torch.float32)
    return Whisper(pipeline('automatic-speech-recognition', model=model, tokenizer=processor.tokenizer,
                            feature_extractor=processor.feature_extractor, device=device), numpy.asarray)


LOCAL = LocalModel(name=MODEL, lineage='whisper', environment='models/reference-venv',
                   files=tuple(f'{MODEL}/{name}' for name in MODEL_FILES), load=load)


def _whole_words(chunks):
    words = []
    for chunk in chunks:
        text, (start, end) = chunk['text'], chunk['timestamp']
        if words and not text.startswith(' '):
            previous, (start, _) = words.pop()
            text = previous + text
        words.append((text, (start, end)))
    return words
