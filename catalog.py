"""Wei lines and sound files. New files are picked up without a restart."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import TypeVar

TItem = TypeVar("TItem")

AUDIO_SUFFIXES = {".mp3", ".ogg", ".wav", ".m4a", ".flac"}


def list_sounds(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    files = [
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in AUDIO_SUFFIXES
    ]
    return sorted(files, key=lambda path: path.name.lower())


def sound_file(directory: Path, filename: str) -> Path:
    """One audio file in `directory`. Rejects path pieces so the name stays a file name."""
    if not filename or filename in {".", ".."} or "/" in filename or "\\" in filename:
        raise RuntimeError(f"invalid sound name {filename!r}")
    path = directory / filename
    if path.suffix.lower() not in AUDIO_SUFFIXES or not path.is_file():
        raise RuntimeError(f"missing sound {filename}")
    return path


def load_wei_texts(path: Path) -> list[str]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise RuntimeError("wei.json must be a list of strings")
    lines: list[str] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, str):
            continue
        line = item.strip()
        if not line or len(line) > 200 or line in seen:
            continue
        if "@everyone" in line or "@here" in line or "<@" in line:
            continue
        seen.add(line)
        lines.append(line)
    return lines


def pick_fresh(items: list[TItem], previous: TItem | None) -> TItem:
    pool = [item for item in items if item != previous] or items
    return random.choice(pool)
