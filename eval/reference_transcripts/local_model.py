from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LocalModel:
    name: str
    lineage: str
    environment: str
    files: tuple[str, ...]
    load: Callable[[Path], object]
    detects_language: bool = False


def load_speech_model(folder):
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    processor = AutoProcessor.from_pretrained(folder, local_files_only=True)
    model = AutoModelForSpeechSeq2Seq.from_pretrained(
        folder, local_files_only=True, dtype='auto' if device == 'cuda' else torch.float32)
    return processor, model, device


def require_files(models, files):
    missing = [str(models / name) for name in files if not (models / name).is_file()]
    if missing:
        raise FileNotFoundError('missing model files: ' + ', '.join(missing))
