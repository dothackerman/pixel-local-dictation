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


def require_files(models, files):
    missing = [str(models / name) for name in files if not (models / name).is_file()]
    if missing:
        raise FileNotFoundError('missing model files: ' + ', '.join(missing))
