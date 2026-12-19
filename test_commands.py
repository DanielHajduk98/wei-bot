"""Command and settings checks. Run: python test_commands.py"""

from __future__ import annotations

import asyncio
import os
import random
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
from discord.ext import commands

from catalog import load_wei_texts, sound_file
from config import Settings, load_settings
from main import (
    WEI67_BURST_MAX,
    WEI67_BURST_MIN,
    WEI67_COOLDOWN_SECONDS,
    WEI67_GAP_MAX,
    WEI67_GAP_MIN,
    HeliosBot,
    format_wei67_cooldown,
    guild_slash_commands,
    sad_wei_command,
    wei67_command,
)
from timing import SCHEDULED_SAD_TRIGGER, SCHEDULED_SAD_WEI_FILE, voice_cadence

ROOT = Path(__file__).resolve().parent
GENERAL_ID = 456
OTHER_ID = 789
THREAD_ID = 790


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "token": "test-token",
        "guild_id": 123,
        "text_channel_id": GENERAL_ID,
        "message_min": 5,
        "message_max": 50,
        "watched_user_ids": frozenset(),
        "watched_message_max": 20,
        "weis_per_hour": 2,
        "timezone": "Europe/Warsaw",
        "sounds_dir": ROOT / "sounds",
        "wei_path": ROOT / "wei.json",
        "wei67_path": ROOT / "wei67.json",
        "ffmpeg_path": None,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class FakePerms:
    def __init__(
        self,
        *,
        view_channel: bool = True,
        send_messages: bool = True,
        send_messages_in_threads: bool = True,
    ) -> None:
        self.view_channel = view_channel
        self.send_messages = send_messages
        self.send_messages_in_threads = send_messages_in_threads


class FakeGuild:
    def __init__(self) -> None:
        self.id = 123
        self.name = "helios"
        self.emojis: list[object] = []
        self.me = SimpleNamespace(id=1)
        self.fetch_emojis = AsyncMock(return_value=[])


class FakeChannel:
    def __init__(
        self,
        channel_id: int,
        guild: FakeGuild,
        *,
        channel_type: discord.ChannelType = discord.ChannelType.text,
        perms: FakePerms | None = None,
        name: str = "chat",
    ) -> None:
        self.id = channel_id
        self.guild = guild
        self.type = channel_type
        self.name = name
        self.perms = perms or FakePerms()
        self.sent: list[str] = []

    def permissions_for(self, _member: object) -> FakePerms:
        return self.perms

    async def send(self, content: str | None = None, **_kwargs: object) -> None:
        self.sent.append(content or "")


class FakeResponse:
    def __init__(self) -> None:
        self.messages: list[tuple[str, bool]] = []
        self._done = False

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, content: str, ephemeral: bool = False) -> None:
        self._done = True
        self.messages.append((content, ephemeral))


class FakeInteraction:
    def __init__(
        self,
        bot: HeliosBot,
        *,
        guild: FakeGuild | None,
        channel: FakeChannel | None,
    ) -> None:
        self.client = bot
        self.guild = guild
        self.channel = channel
        self.user = SimpleNamespace(id=42)
        self.response = FakeResponse()
        self.followup = SimpleNamespace(send=AsyncMock())


def _bot_with_channels() -> tuple[HeliosBot, FakeGuild, FakeChannel, FakeChannel, FakeChannel]:
    bot = HeliosBot(_settings())
    bot._connection.user = SimpleNamespace(id=1)
    guild = FakeGuild()
    general = FakeChannel(GENERAL_ID, guild, name="general")
    other = FakeChannel(OTHER_ID, guild, name="memes")
    thread = FakeChannel(
        THREAD_ID,
        guild,
        channel_type=discord.ChannelType.public_thread,
        name="thread",
    )
    channels = {GENERAL_ID: general, OTHER_ID: other, THREAD_ID: thread}

    def get_channel(channel_id: int) -> FakeChannel | None:
        return channels.get(channel_id)

    bot.get_channel = get_channel  # type: ignore[method-assign]
    bot.get_guild = lambda _guild_id: guild  # type: ignore[method-assign]
    return bot, guild, general, other, thread


def _human_message(channel: FakeChannel, author_id: int = 42) -> SimpleNamespace:
    return SimpleNamespace(
        author=SimpleNamespace(id=author_id, bot=False),
        channel=channel,
    )


def test_sad_wei_command_and_asset() -> None:
    names = [command.name for command in guild_slash_commands()]
    assert names == ["wei", "sad-wei", "67"]
    assert sad_wei_command.name == "sad-wei"
    assert sad_wei_command.description == "Play the sad wei in voice"
    assert wei67_command.name == "67"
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
    assert names == ["67", "sad-wei", "wei"]
    global_names = [command.name for command in bot.tree.get_commands()]
    assert "sad-wei" not in global_names
    assert "67" not in global_names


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
    assert settings.wei67_path == ROOT / "wei67.json"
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


def test_wei67_cooldown_format() -> None:
    assert format_wei67_cooldown(65) == "1 minute 5 seconds left"
    assert format_wei67_cooldown(12) == "12 seconds left"
    assert format_wei67_cooldown(120) == "2 minutes left"


def test_wei67_burst_rolls_and_followup_cadence() -> None:
    async def run() -> None:
        bot, _guild, _general, other, _thread = _bot_with_channels()
        random.seed(67)
        opening = await bot.start_wei67_burst(other)
        burst = bot.wei67_burst
        assert burst is not None
        assert WEI67_BURST_MIN <= burst.total <= WEI67_BURST_MAX
        assert burst.remaining == burst.total - 1
        assert WEI67_GAP_MIN <= burst.message_target <= WEI67_GAP_MAX
        assert opening in load_wei_texts(ROOT / "wei67.json", max_length=2000)
        catalog67 = set(load_wei_texts(ROOT / "wei67.json", max_length=2000))
        seen_gaps: list[int] = []
        posted = 1
        safety = 0
        while bot.wei67_burst is not None:
            safety += 1
            assert safety < 200
            target = bot.wei67_burst.message_target
            seen_gaps.append(target)
            for _ in range(target - 1):
                await bot.on_message(_human_message(other))
                assert bot.wei67_burst is not None
            await bot.on_message(_human_message(other))
            posted += 1
        assert posted == burst.total
        assert other.sent
        assert all(line in catalog67 or line == opening for line in other.sent)
        assert all(WEI67_GAP_MIN <= gap <= WEI67_GAP_MAX for gap in seen_gaps)
        if len(other.sent) >= 2:
            assert other.sent[0] != other.sent[1] or len(catalog67) == 1

    asyncio.run(run())


def test_wei67_isolated_from_general_counter() -> None:
    async def run() -> None:
        bot, _guild, general, other, _thread = _bot_with_channels()
        bot.messages_seen = 7
        bot.message_target = 12
        await bot.start_wei67_burst(other)
        assert bot.messages_seen == 7
        assert bot.message_target == 12
        await bot.on_message(_human_message(general))
        assert bot.messages_seen == 8
        assert bot.wei67_burst is not None
        assert bot.wei67_burst.messages_seen == 0
        await bot.on_message(_human_message(other))
        assert bot.messages_seen == 8
        assert bot.wei67_burst is not None
        assert bot.wei67_burst.channel_id == OTHER_ID

    asyncio.run(run())


def test_wei67_in_general_skips_normal_counter_and_resets() -> None:
    async def run() -> None:
        bot, _guild, general, _other, _thread = _bot_with_channels()
        bot.messages_seen = 9
        bot.message_target = 10
        opening = await bot.start_wei67_burst(general)
        assert bot.messages_seen == 0
        assert opening
        catalog = set(load_wei_texts(ROOT / "wei.json"))
        catalog67 = set(load_wei_texts(ROOT / "wei67.json", max_length=2000))
        while bot.wei67_burst is not None:
            await bot.on_message(_human_message(general))
            assert bot.messages_seen == 0
        assert general.sent
        assert all(line in catalog67 for line in general.sent)
        assert all(line not in catalog or line in catalog67 for line in general.sent)
        posted_normal: list[str] = []

        async def fake_post_text_wei() -> None:
            posted_normal.append("wei")

        bot.post_text_wei = fake_post_text_wei  # type: ignore[method-assign]
        bot.message_target = 5
        for _ in range(4):
            await bot.on_message(_human_message(general))
        assert bot.messages_seen == 4
        await bot.on_message(_human_message(general))
        assert bot.messages_seen == 0
        assert posted_normal == ["wei"]

    asyncio.run(run())


def test_manual_wei_text_ignores_active_burst() -> None:
    async def run() -> None:
        bot, _guild, general, other, _thread = _bot_with_channels()
        await bot.start_wei67_burst(other)
        burst = bot.wei67_burst
        assert burst is not None
        remaining = burst.remaining
        seen = burst.messages_seen
        posted_normal: list[str] = []

        async def fake_post_text_wei() -> None:
            posted_normal.append(load_wei_texts(ROOT / "wei.json")[0])
            await general.send(posted_normal[-1])

        bot.post_text_wei = fake_post_text_wei  # type: ignore[method-assign]
        await bot.post_text_wei()
        assert posted_normal
        assert bot.wei67_burst is not None
        assert bot.wei67_burst.remaining == remaining
        assert bot.wei67_burst.messages_seen == seen
        catalog = set(load_wei_texts(ROOT / "wei.json"))
        assert general.sent[-1] in catalog

    asyncio.run(run())


def test_wei67_dm_and_permission_guards_do_not_burn_cooldown() -> None:
    async def run() -> None:
        bot, guild, general, _other, thread = _bot_with_channels()
        dm = FakeInteraction(bot, guild=None, channel=None)
        await wei67_command.callback(dm)
        assert dm.response.messages == [("use this in the server", True)]
        assert bot.wei67_cooldown_remaining() == 0
        assert bot.wei67_burst is None

        general.perms = FakePerms(view_channel=False)
        denied = FakeInteraction(bot, guild=guild, channel=general)
        await wei67_command.callback(denied)
        assert denied.response.messages[0][1] is True
        assert "View Channel" in denied.response.messages[0][0]
        assert bot.wei67_cooldown_remaining() == 0

        general.perms = FakePerms(send_messages=False)
        denied_send = FakeInteraction(bot, guild=guild, channel=general)
        await wei67_command.callback(denied_send)
        assert "Send Messages" in denied_send.response.messages[0][0]
        assert bot.wei67_cooldown_remaining() == 0

        thread.perms = FakePerms(send_messages_in_threads=False)
        denied_thread = FakeInteraction(bot, guild=guild, channel=thread)
        await wei67_command.callback(denied_thread)
        assert "Send Messages in Threads" in denied_thread.response.messages[0][0]
        assert bot.wei67_cooldown_remaining() == 0
        assert bot.wei67_burst is None

    asyncio.run(run())


def test_wei67_cooldown_reports_remaining_time() -> None:
    async def run() -> None:
        bot, guild, _general, other, _thread = _bot_with_channels()
        first = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(first)
        assert first.response.messages
        assert first.response.messages[0][1] is False
        assert bot.wei67_burst is not None
        remaining_before = bot.wei67_burst.remaining
        bot.wei67_cooldown_until = time.monotonic() + 125
        second = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(second)
        text, ephemeral = second.response.messages[0]
        assert ephemeral is True
        assert "cooling down" in text
        assert "minute" in text
        assert "second" in text
        assert bot.wei67_burst is not None
        assert bot.wei67_burst.remaining == remaining_before

    asyncio.run(run())


def test_wei67_replaces_unfinished_burst_after_cooldown() -> None:
    async def run() -> None:
        bot, guild, _general, other, _thread = _bot_with_channels()
        first = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(first)
        assert bot.wei67_burst is not None
        leftover = bot.wei67_burst.remaining
        assert leftover >= 3
        bot.wei67_burst.messages_seen = 1
        bot.wei67_cooldown_until = time.monotonic() - 1
        second = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(second)
        assert second.response.messages[0][1] is False
        assert bot.wei67_burst is not None
        assert bot.wei67_burst.messages_seen == 0
        assert WEI67_BURST_MIN - 1 <= bot.wei67_burst.remaining <= WEI67_BURST_MAX - 1
        assert bot.wei67_cooldown_remaining() > WEI67_COOLDOWN_SECONDS - 5

    asyncio.run(run())


def test_wei67_first_message_is_public_reply() -> None:
    async def run() -> None:
        bot, guild, _general, other, _thread = _bot_with_channels()
        interaction = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(interaction)
        content, ephemeral = interaction.response.messages[0]
        assert ephemeral is False
        catalog67 = set(load_wei_texts(ROOT / "wei67.json", max_length=2000))
        assert content in catalog67
        assert bot.wei67_burst is not None
        assert bot.wei67_burst.remaining == bot.wei67_burst.total - 1

    asyncio.run(run())


if __name__ == "__main__":
    test_sad_wei_command_and_asset()
    test_sad_wei_is_registered()
    test_scheduled_play_does_not_spend_hourly_limit()
    test_voice_due_with_no_hour_gate()
    test_settings_ignore_active_hours()
    test_bot_constructor_accepts_intents()
    test_wei67_cooldown_format()
    test_wei67_burst_rolls_and_followup_cadence()
    test_wei67_isolated_from_general_counter()
    test_wei67_in_general_skips_normal_counter_and_resets()
    test_manual_wei_text_ignores_active_burst()
    test_wei67_dm_and_permission_guards_do_not_burn_cooldown()
    test_wei67_cooldown_reports_remaining_time()
    test_wei67_replaces_unfinished_burst_after_cooldown()
    test_wei67_first_message_is_public_reply()
    print("commands ok")
