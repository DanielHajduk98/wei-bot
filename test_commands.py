"""Command and settings checks. Run: python test_commands.py"""

import os
import tempfile
import time
from pathlib import Path

import discord
from discord.ext import commands

from catalog import sound_file
from config import Settings, load_settings
from main import HeliosBot, guild_slash_commands, sad_wei_command
from timing import SCHEDULED_SAD_TRIGGER, SCHEDULED_SAD_WEI_FILE, voice_cadence

ROOT = Path(__file__).resolve().parent


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "token": "test-token",
        "guild_id": 123,
        "text_channel_id": 456,
        "message_min": 5,
        "message_max": 50,
        "watched_user_ids": frozenset(),
        "watched_message_max": 20,
        "weis_per_hour": 2,
        "timezone": "Europe/Warsaw",
        "sounds_dir": ROOT / "sounds",
        "wei_path": ROOT / "wei.json",
        "ffmpeg_path": None,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_sad_wei_command_and_asset() -> None:
    names = [command.name for command in guild_slash_commands()]
    assert names == ["wei", "sad-wei"]
    assert sad_wei_command.name == "sad-wei"
    assert sad_wei_command.description == "Play the sad wei in voice"
    path = sound_file(ROOT / "sounds", SCHEDULED_SAD_WEI_FILE)
    assert path.name == "from-1m04.mp3"
    assert path.is_file()
    assert path.stat().st_size > 0
    try:
        sound_file(ROOT / "sounds", "../wei.json")
        raise AssertionError("path traversal must fail")
    except RuntimeError:
        pass
    try:
        sound_file(ROOT / "sounds", "from1m04.mp3")
        raise AssertionError("missing alternate filename must fail")
    except RuntimeError:
        pass
    with tempfile.TemporaryDirectory() as tmp:
        try:
            sound_file(Path(tmp), SCHEDULED_SAD_WEI_FILE)
            raise AssertionError("missing file must fail")
        except RuntimeError:
            pass


def test_sad_wei_is_registered() -> None:
    bot = HeliosBot(_settings())
    guild = discord.Object(id=123)
    names = sorted(command.name for command in bot.tree.get_commands(guild=guild))
    assert names == ["sad-wei", "wei"]
    global_names = [command.name for command in bot.tree.get_commands()]
    assert "sad-wei" not in global_names


def test_scheduled_play_does_not_spend_hourly_limit() -> None:
    bot = HeliosBot(_settings())
    cadence = voice_cadence(2)
    bot.last_voice_monotonic = time.monotonic()
    spent = bot.last_voice_monotonic
    assert not bot._random_voice_due(cadence, roll=0.0)
    bot.note_voice_play(SCHEDULED_SAD_TRIGGER)
    assert bot.last_voice_monotonic == spent
    assert not bot._random_voice_due(cadence, roll=0.0)

    bot.last_voice_monotonic = time.monotonic() - cadence.cooldown_seconds
    assert bot._random_voice_due(cadence, roll=0.0)
    bot.note_voice_play("sad-wei")
    assert not bot._random_voice_due(cadence, roll=0.0)
    kept = bot.last_voice_monotonic
    bot.note_voice_play(SCHEDULED_SAD_TRIGGER)
    assert bot.last_voice_monotonic == kept


def test_voice_due_with_no_hour_gate() -> None:
    bot = HeliosBot(_settings())
    cadence = voice_cadence(bot.settings.weis_per_hour)
    bot.last_voice_monotonic = time.monotonic() - cadence.cooldown_seconds
    assert bot._random_voice_due(cadence, roll=0.0)
    bot.last_voice_monotonic = time.monotonic()
    assert not bot._random_voice_due(cadence, roll=0.0)


def test_settings_ignore_active_hours() -> None:
    os.environ["DISCORD_TOKEN"] = "test-token"
    os.environ["GUILD_ID"] = "1"
    os.environ["TEXT_CHANNEL_ID"] = "2"
    os.environ["TEXT_WINDOW_START"] = "17"
    os.environ["TEXT_WINDOW_END"] = "23"
    os.environ["TIMEZONE"] = "Europe/Warsaw"
    settings = load_settings()
    assert settings.timezone == "Europe/Warsaw"
    assert settings.weis_per_hour == 2
    assert "text_window_start" not in Settings.__dataclass_fields__
    assert "text_window_end" not in Settings.__dataclass_fields__

    os.environ["TIMEZONE"] = "Not/AZone"
    try:
        load_settings()
    except SystemExit:
        pass
    else:
        raise AssertionError("invalid TIMEZONE must fail")
    finally:
        os.environ["TIMEZONE"] = "Europe/Warsaw"

    os.environ.pop("TIMEZONE", None)
    settings = load_settings()
    assert settings.timezone == "Europe/Warsaw"


def test_bot_constructor_accepts_intents() -> None:
    bot = HeliosBot(_settings(timezone="Europe/Warsaw"))
    assert isinstance(bot, commands.Bot)
    assert bot.settings.timezone == "Europe/Warsaw"


if __name__ == "__main__":
    test_sad_wei_command_and_asset()
    test_sad_wei_is_registered()
    test_scheduled_play_does_not_spend_hourly_limit()
    test_voice_due_with_no_hour_gate()
    test_settings_ignore_active_hours()
    test_bot_constructor_accepts_intents()
    print("commands ok")
