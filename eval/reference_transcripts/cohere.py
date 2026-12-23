import difflib
import unicodedata

from reference_transcripts.segment import Word
from reference_transcripts.sherpa import samples

MODEL = 'cohere-transcribe-2.0'
ENVIRONMENT = 'models/reference-venv'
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
            self.array(samples(audio)), language=language, transcript_mode='verbatim'
        ).to(self.model.device, dtype=self.model.dtype)
        outputs = self.model.generate(**inputs, return_alignment_logits=True)
        chunks = inputs['audio_chunk_index']
        texts = self.processor.decode(outputs.sequences, skip_special_tokens=True, audio_chunk_index=chunks)
        [aligned] = self.processor.align_word_timestamps(
            texts, outputs.alignment_logits, inputs['attention_mask'], language=language, audio_chunk_index=chunks)
        return _timed(texts[0].split(), aligned['chunks'])


def load(models):
    folder = models / MODEL
    missing = [str(folder / name) for name in MODEL_FILES if not (folder / name).is_file()]
    if missing:
        raise FileNotFoundError('missing model files: ' + ', '.join(missing))
    import numpy
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    processor = AutoProcessor.from_pretrained(folder, local_files_only=True)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        folder, local_files_only=True, dtype='auto' if device == 'cuda' else torch.float32)
    return Cohere(processor, model.to(device), numpy.asarray)


def _timed(words, aligned):
    matcher = difflib.SequenceMatcher(
        None, [_form(word) for word in words], [_form(chunk['text']) for chunk in aligned], autojunk=False)
    times = {block.a + offset: aligned[block.b + offset]['timestamp']
             for block in matcher.get_matching_blocks() for offset in range(block.size)}
    return [Word(word, *times.get(number, (None, None))) for number, word in enumerate(words)]


def _form(word):
    return unicodedata.normalize('NFKC', word)
