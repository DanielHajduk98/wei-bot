"""Catalog checks. Run: python test_catalog.py"""

from __future__ import annotations

import json
import re
from pathlib import Path

from catalog import load_wei_texts

ROOT = Path(__file__).resolve().parent
DISCORD_MESSAGE_LIMIT = 2000
CUSTOM_EMOJI = re.compile(r"(?<!<)(?<!<a):([A-Za-z0-9_]{2,32}):")
# Discord custom emoji markup is longer than the :name: shortcode in wei.json.
EXPANDED_EMOJI = "<:daitaku:123456789012345678>"


def test_wei_json_loads_cleanly() -> None:
    path = ROOT / "wei.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, list), "wei.json must be a list of strings"
    assert raw, "wei.json must not be empty"
    assert all(isinstance(item, str) for item in raw)

    lines = load_wei_texts(path)
    assert len(lines) == len(raw), "loader dropped lines from wei.json"
    assert len(set(lines)) == len(lines)

    for line in lines:
        assert line == line.strip()
        assert 1 <= len(line) <= 200
        assert "@everyone" not in line
        assert "@here" not in line
        assert "<@" not in line
        expanded = CUSTOM_EMOJI.sub(EXPANDED_EMOJI, line)
        assert len(expanded) <= DISCORD_MESSAGE_LIMIT


if __name__ == "__main__":
    test_wei_json_loads_cleanly()
    print("catalog ok")
