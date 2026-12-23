import unicodedata

from reference_transcripts.local_model import LocalModel
from reference_transcripts.segment import Word, pcm_to_samples

MODEL = 'cohere-transcribe-2.0'
MODEL_FILES = ('config.json', 'model.safetensors', 'processor_config.json', 'tokenizer.json', 'tokenizer_config.json',
               'chat_template.jinja', 'alignment_tokenizer/tokenizer.json')


class Cohere:
    name = MODEL

    def __init__(self, processor, model, array):
        self.processor = processor
        self.model = model
        self.array = array

    def transcribe(self, audio, language):
        inputs = self.processor.apply_transcription_request(
            self.array(pcm_to_samples(audio)), language=language, transcript_mode='verbatim'
        ).to(self.model.device, dtype=self.model.dtype)
        outputs = self.model.generate(**inputs, return_alignment_logits=True)
        chunks = inputs['audio_chunk_index']
        texts = self.processor.decode(outputs.sequences, skip_special_tokens=True, audio_chunk_index=chunks)
        [aligned] = self.processor.align_word_timestamps(
            texts, outputs.alignment_logits, inputs['attention_mask'], language=language, audio_chunk_index=chunks)
        return _timed(texts[0].split(), aligned['chunks'])


def load(models):
    folder = models / MODEL
    import numpy
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    processor = AutoProcessor.from_pretrained(folder, local_files_only=True)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        folder, local_files_only=True, dtype='auto' if device == 'cuda' else torch.float32)
    return Cohere(processor, model.to(device), numpy.asarray)


LOCAL = LocalModel(name=MODEL, environment='models/reference-venv',
                   files=tuple(f'{MODEL}/{name}' for name in MODEL_FILES), load=load)


def _timed(words, aligned):
    forms = [_form(word) for word in words]
    times, reached = {}, 0
    for chunk in aligned:
        if (form := _form(chunk['text'])) in forms[reached:]:
            number = forms.index(form, reached)
            times[number], reached = chunk['timestamp'], number + 1
    return [Word(word, *times.get(number, (None, None))) for number, word in enumerate(words)]


def _form(word):
    return unicodedata.normalize('NFKC', word)
