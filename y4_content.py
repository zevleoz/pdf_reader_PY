"""Read private course files only from the server's configured directory."""
import os
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent / "training" / "y4"


class ContentUnavailable(Exception):
    pass


def read(name):
    directory = Path(os.environ.get("Y4_TRAINING_DIR") or DEFAULT_DIR)
    try:
        text = (directory / name).read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ContentUnavailable from exc
    if not text.strip():
        raise ContentUnavailable
    return text
