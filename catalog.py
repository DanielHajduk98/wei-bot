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


WEI_TEXT_MAX_LENGTH = 200
WEI67_TEXT_MAX_LENGTH = 2000
DISCORD_MESSAGE_LIMIT = 2000


def wei_line_limit(line: str, max_length: int) -> int:
    """ASCII code-block entries may use the full Discord message budget."""
    if line.startswith("```"):
        return max(max_length, DISCORD_MESSAGE_LIMIT)
    return max_length


def load_wei_texts(path: Path, *, max_length: int = WEI_TEXT_MAX_LENGTH) -> list[str]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise RuntimeError(f"{path.name} must be a list of strings")
    lines: list[str] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, str):
            continue
        line = item.strip()
        if not line or len(line) > wei_line_limit(line, max_length) or line in seen:
            continue
        if "@everyone" in line or "@here" in line or "<@" in line:
            continue
        seen.add(line)
        lines.append(line)
    return lines


def pick_fresh(items: list[TItem], previous: TItem | None) -> TItem:
    pool = [item for item in items if item != previous] or items
    return random.choice(pool)
