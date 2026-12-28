from owner_corpus.store import RATE
from reference_transcripts.local_model import LocalModel
from reference_transcripts.segment import Word, pcm_to_samples

MODEL = 'Voxtral-Mini-3B-2507'
MODEL_FILES = ('config.json', 'generation_config.json', 'preprocessor_config.json', 'tekken.json',
               'model.safetensors.index.json', 'model-00001-of-00002.safetensors', 'model-00002-of-00002.safetensors')
NEW_TOKENS = 500


class VoxtralMini:
    name = MODEL

    def __init__(self, processor, model, array):
        self.processor = processor
        self.model = model
        self.array = array

    def transcribe(self, audio, language):
        inputs = self.processor.apply_transcription_request(
            audio=[self.array(pcm_to_samples(audio))], model_id=MODEL, language=language, sampling_rate=RATE,
            format=['wav']
        ).to(self.model.device, dtype=self.model.dtype)
        outputs = self.model.generate(**inputs, max_new_tokens=NEW_TOKENS, do_sample=False)
        [text] = self.processor.batch_decode(outputs[:, inputs['input_ids'].shape[1]:], skip_special_tokens=True)
        return [Word(word, None, None) for word in text.split()]


def load(models):
    folder = models / MODEL
    import mistral_common
    import numpy
    import soundfile
    import torch
    from transformers import AutoProcessor, VoxtralForConditionalGeneration
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    processor = AutoProcessor.from_pretrained(folder, local_files_only=True)
    model = VoxtralForConditionalGeneration.from_pretrained(folder, local_files_only=True, dtype='auto')
    return VoxtralMini(processor, model.to(device), numpy.asarray)


LOCAL = LocalModel(name=MODEL, lineage='whisper', environment='models/reference-venv',
                   files=tuple(f'{MODEL}/{name}' for name in MODEL_FILES), load=load)
