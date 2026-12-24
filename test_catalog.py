"""Catalog checks. Run: python test_catalog.py"""

from __future__ import annotations

import json
import re
from pathlib import Path

from catalog import HOLIDAY_TEXT_MAX_LENGTH, WEI67_TEXT_MAX_LENGTH, load_wei_texts
from holidays import EXPECTED_HOLIDAY_IDS, REMOVED_HOLIDAY_IDS, load_holiday_spec

ROOT = Path(__file__).resolve().parent
DISCORD_MESSAGE_LIMIT = 2000
ASCII_LINE_LIMIT = 30
CUSTOM_EMOJI = re.compile(r"(?<!<)(?<!<a):([A-Za-z0-9_]{2,32}):")
# Discord custom emoji markup is longer than the :name: shortcode in wei.json.
EXPANDED_EMOJI = "<:daitaku:123456789012345678>"
# Synthetic dedup counters look unnatural in Discord chat.
SYNTHETIC_TRAILING_ID = re.compile(
    r"(?:·\s*\d+|WEI ASCII #\d+|WEI 67 #\d+)\s*$"
)


def expanded_length(line: str) -> int:
    return len(CUSTOM_EMOJI.sub(EXPANDED_EMOJI, line))


def code_block_body_lines(line: str) -> list[str]:
    assert line.startswith("```"), "ASCII entries must start with a code fence"
    parts = line.split("```")
    assert len(parts) >= 3, "ASCII entries must be wrapped in triple-backtick fences"
    body = parts[1]
    if body.startswith("\n"):
        body = body[1:]
    if body.endswith("\n"):
        body = body[:-1]
    return body.split("\n") if body else []


def assert_safe_line(line: str) -> None:
    assert line == line.strip()
    assert line
    assert "@everyone" not in line
    assert "@here" not in line
    assert "<@" not in line
    assert expanded_length(line) <= DISCORD_MESSAGE_LIMIT


def test_wei_json_loads_cleanly() -> None:
    path = ROOT / "wei.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, list), "wei.json must be a list of strings"
    assert len(raw) == 10000, "wei.json must keep 10,000 entries"
    assert all(isinstance(item, str) for item in raw)

    lines = load_wei_texts(path)
    assert len(lines) == len(raw), "loader dropped lines from wei.json"
    assert len(set(lines)) == len(lines)

    ascii_lines = [line for line in lines if line.startswith("```")]
    assert len(ascii_lines) == 100, "wei.json must include 100 ASCII art entries"

    for line in lines:
        assert_safe_line(line)
        if line.startswith("```"):
            assert len(line) <= DISCORD_MESSAGE_LIMIT
            for art_line in code_block_body_lines(line):
                assert len(art_line) <= ASCII_LINE_LIMIT, art_line
        else:
            assert 1 <= len(line) <= 200


def test_wei67_json_loads_cleanly() -> None:
    path = ROOT / "wei67.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, list), "wei67.json must be a list of strings"
    assert len(raw) == 1000, "wei67.json must contain exactly 1,000 entries"
    assert all(isinstance(item, str) for item in raw)
    assert len(set(raw)) == 1000, "wei67.json entries must be unique"

    lines = load_wei_texts(path, max_length=WEI67_TEXT_MAX_LENGTH)
    assert len(lines) == 1000, "loader dropped lines from wei67.json"
    assert lines == [item.strip() for item in raw]

    wei_lines = set(load_wei_texts(ROOT / "wei.json"))
    assert wei_lines.isdisjoint(lines), "wei67.json must stay exclusive from wei.json"

    walls = [line for line in lines if len(line) >= 300 and not line.startswith("```")]
    ascii_lines = [line for line in lines if line.startswith("```")]
    assert len(walls) == 120, "wei67.json must include 120 chaotic walls"
    assert len(ascii_lines) == 60, "wei67.json must include 60 ASCII art entries"

    for line in lines:
        assert_safe_line(line)
        assert len(line) <= WEI67_TEXT_MAX_LENGTH
        if line.startswith("```"):
            for art_line in code_block_body_lines(line):
                assert len(art_line) <= ASCII_LINE_LIMIT, art_line


def _assert_catalog_lines(path: Path, expected: int, *, max_length: int) -> list[str]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(raw, list), f"{path.name} must be a list of strings"
    assert len(raw) == expected, f"{path.name} must contain exactly {expected} entries"
    assert all(isinstance(item, str) for item in raw)
    assert len(set(raw)) == expected, f"{path.name} entries must be unique"

    lines = load_wei_texts(path, max_length=max_length)
    assert len(lines) == expected, f"loader dropped lines from {path.name}"
    assert lines == [item.strip() for item in raw]

    for line in lines:
        assert_safe_line(line)
        assert not SYNTHETIC_TRAILING_ID.search(line), line
        if line.startswith("```"):
            for art_line in code_block_body_lines(line):
                assert len(art_line) <= ASCII_LINE_LIMIT, art_line
        else:
            assert len(line) <= max_length
    return lines


def test_holiday_catalogs_load_cleanly() -> None:
    spec_path = ROOT / "wei_holidays.json"
    raw = json.loads(spec_path.read_text(encoding="utf-8"))
    holiday_ids = [item["id"] for item in raw["holidays"]]
    calendar_ids = set(raw["calendar"].values())
    for banned in REMOVED_HOLIDAY_IDS:
        assert banned not in holiday_ids
        assert banned not in calendar_ids
    assert holiday_ids == list(EXPECTED_HOLIDAY_IDS)
    assert calendar_ids == set(EXPECTED_HOLIDAY_IDS)

    spec = load_holiday_spec(spec_path, root=ROOT)
    assert len(spec.holidays) == 7
    assert len(spec.catalogs) == 7

    wei_lines = set(load_wei_texts(ROOT / "wei.json"))
    wei67_lines = set(load_wei_texts(ROOT / "wei67.json", max_length=WEI67_TEXT_MAX_LENGTH))
    expected_counts = {item["id"]: item["entries"] for item in raw["holidays"]}

    for holiday in spec.holidays:
        path = ROOT / holiday.file
        assert path.is_file(), holiday.file
        lines = _assert_catalog_lines(
            path,
            expected_counts[holiday.id],
            max_length=HOLIDAY_TEXT_MAX_LENGTH,
        )
        assert spec.catalogs[holiday.id] == lines
        assert wei_lines.isdisjoint(lines), f"{holiday.file} must stay exclusive from wei.json"
        assert wei67_lines.isdisjoint(lines), f"{holiday.file} must stay exclusive from wei67.json"
        assert holiday.entries == expected_counts[holiday.id]


def test_no_synthetic_trailing_ids() -> None:
    wei67 = json.loads((ROOT / "wei67.json").read_text(encoding="utf-8"))
    wei = json.loads((ROOT / "wei.json").read_text(encoding="utf-8"))
    for line in wei67:
        assert not SYNTHETIC_TRAILING_ID.search(line), line
    for line in wei:
        if line.startswith("```"):
            assert not SYNTHETIC_TRAILING_ID.search(line), line
    for name in (
        "wei_christmas.json",
        "wei_newyear.json",
        "wei_halloween.json",
        "wei_easter.json",
        "wei_dyngus.json",
        "wei_fatthursday.json",
        "wei_mikolajki.json",
    ):
        for line in json.loads((ROOT / name).read_text(encoding="utf-8")):
            assert not SYNTHETIC_TRAILING_ID.search(line), line


if __name__ == "__main__":
    test_wei_json_loads_cleanly()
    test_wei67_json_loads_cleanly()
    test_holiday_catalogs_load_cleanly()
    test_no_synthetic_trailing_ids()
    print("catalog ok")
