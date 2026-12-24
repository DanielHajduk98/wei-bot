"""Settings from .env next to this file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing {name}. Copy .env.example to .env and fill it in.")
    return value


def _required_int(name: str) -> int:
    raw = _required(name)
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be an integer, got {raw!r}") from None


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be an integer, got {raw!r}") from None


def _id_list_env(name: str) -> frozenset[int]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return frozenset()
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        item = part.strip()
        if not item:
            continue
        try:
            ids.add(int(item))
        except ValueError:
            raise SystemExit(f"{name} must be a comma-separated list of user ids, got {item!r}") from None
    return frozenset(ids)


def _timezone_name() -> str:
    name = os.environ.get("TIMEZONE", "").strip() or "Europe/Warsaw"
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        raise SystemExit(f"TIMEZONE must be a timezone name, got {name!r}") from None
    return name


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a number, got {raw!r}") from None


@dataclass(frozen=True)
class Settings:
    token: str
    guild_id: int
    text_channel_id: int
    message_min: int
    message_max: int
    watched_user_ids: frozenset[int]
    watched_message_max: int
    weis_per_hour: float
    timezone: str
    sounds_dir: Path
    wei_path: Path
    wei67_path: Path
    holidays_path: Path
    ffmpeg_path: str | None


def load_settings() -> Settings:
    message_min = _int_env("MESSAGE_MIN", 5)
    message_max = _int_env("MESSAGE_MAX", 50)
    if message_min < 1 or message_max < message_min:
        raise SystemExit("MESSAGE_MIN must be at least 1 and MESSAGE_MAX must be >= MESSAGE_MIN")

    watched_message_max = _int_env("WATCHED_MESSAGE_MAX", 20)
    if watched_message_max < message_min:
        raise SystemExit("WATCHED_MESSAGE_MAX must be >= MESSAGE_MIN")

    weis_per_hour = _float_env("WEIS_PER_HOUR", 2)
    if not 0 < weis_per_hour <= 30:
        raise SystemExit("WEIS_PER_HOUR must be between 0 and 30")

    ffmpeg = os.environ.get("FFMPEG_PATH", "").strip() or None
    return Settings(
        token=_required("DISCORD_TOKEN"),
        guild_id=_required_int("GUILD_ID"),
        text_channel_id=_required_int("TEXT_CHANNEL_ID"),
        message_min=message_min,
        message_max=message_max,
        watched_user_ids=_id_list_env("WATCHED_USER_IDS"),
        watched_message_max=watched_message_max,
        weis_per_hour=weis_per_hour,
        timezone=_timezone_name(),
        sounds_dir=ROOT / "sounds",
        wei_path=ROOT / "wei.json",
        wei67_path=ROOT / "wei67.json",
        holidays_path=ROOT / "wei_holidays.json",
        ffmpeg_path=ffmpeg,
    )
