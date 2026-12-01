from pathlib import Path


def generations(path) -> list[Path]:
    path = Path(path)
    previous = path.with_name(f"{path.stem}.prev{path.suffix}")
    return [previous, path] if previous.is_file() else [path]
