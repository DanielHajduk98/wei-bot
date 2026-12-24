"""Command and settings checks. Run: python test_commands.py"""

from __future__ import annotations

import asyncio
import os
import random
import tempfile
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands

from catalog import load_wei_texts, sound_file
from config import Settings, load_settings
from holidays import Holiday, HolidaySpec, holiday_for_day, load_holiday_spec
from main import (
    WEI67_COOLDOWN_SECONDS,
    WEI67_DELAY_MAX,
    WEI67_DELAY_MIN,
    WEI67_SEND_MAX,
    WEI67_SEND_MIN,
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
        "holidays_path": ROOT / "wei_holidays.json",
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


class FakeFollowup:
    def __init__(self) -> None:
        self.messages: list[str] = []

    async def send(self, content: str, ephemeral: bool = False, **_kwargs: object) -> None:
        self.messages.append(content)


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
        self.followup = FakeFollowup()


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

    async def _no_sleep(_seconds: float) -> None:
        return None

    bot.sleep = _no_sleep  # type: ignore[method-assign]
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
    assert settings.holidays_path == ROOT / "wei_holidays.json"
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


def _wei67_posted(interaction: FakeInteraction, channel: FakeChannel) -> list[str]:
    first = interaction.response.messages[0][0]
    return [first, *channel.sent, *interaction.followup.messages]


def test_wei67_sends_five_to_seven_immediately() -> None:
    async def run() -> None:
        bot, guild, _general, other, _thread = _bot_with_channels()
        delays: list[float] = []

        async def capture_sleep(seconds: float) -> None:
            delays.append(seconds)

        bot.sleep = capture_sleep  # type: ignore[method-assign]
        bot.rng = random.Random(67)
        interaction = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(interaction)
        posted = _wei67_posted(interaction, other)
        catalog67 = set(load_wei_texts(ROOT / "wei67.json", max_length=2000))
        assert WEI67_SEND_MIN <= len(posted) <= WEI67_SEND_MAX
        assert len(posted) == len(set(posted))
        assert all(line in catalog67 for line in posted)
        assert interaction.response.messages[0][1] is False
        assert other.sent == posted[1:]
        assert interaction.followup.messages == []
        assert len(delays) == len(posted) - 1
        assert all(WEI67_DELAY_MIN <= delay <= WEI67_DELAY_MAX for delay in delays)
        assert bot.wei67_cooldown_remaining() > WEI67_COOLDOWN_SECONDS - 5

        later_messages = 3
        for _ in range(later_messages):
            await bot.on_message(_human_message(other))
        assert other.sent == posted[1:]

    asyncio.run(run())


def test_wei67_leaves_normal_counter_untouched() -> None:
    async def run() -> None:
        bot, guild, general, other, _thread = _bot_with_channels()
        bot.messages_seen = 7
        bot.message_target = 12
        interaction = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(interaction)
        assert bot.messages_seen == 7
        assert bot.message_target == 12
        await bot.on_message(_human_message(general))
        assert bot.messages_seen == 8
        await bot.on_message(_human_message(other))
        assert bot.messages_seen == 8

        general_bot, general_guild, general_channel, _other, _thread = _bot_with_channels()
        general_bot.messages_seen = 9
        general_bot.message_target = 10
        posted_normal: list[str] = []

        async def fake_post_text_wei() -> None:
            posted_normal.append("wei")

        general_bot.post_text_wei = fake_post_text_wei  # type: ignore[method-assign]
        in_general = FakeInteraction(general_bot, guild=general_guild, channel=general_channel)
        await wei67_command.callback(in_general)
        assert general_bot.messages_seen == 9
        await general_bot.on_message(_human_message(general_channel))
        assert general_bot.messages_seen == 0
        assert posted_normal == ["wei"]

    asyncio.run(run())


def test_wei67_falls_back_to_followup_when_channel_send_fails() -> None:
    async def run() -> None:
        bot, guild, _general, other, _thread = _bot_with_channels()

        async def boom(content: str | None = None, **_kwargs: object) -> None:
            raise RuntimeError("channel send failed")

        other.send = boom  # type: ignore[method-assign]
        interaction = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(interaction)
        posted = [interaction.response.messages[0][0], *interaction.followup.messages]
        assert WEI67_SEND_MIN <= len(posted) <= WEI67_SEND_MAX
        catalog67 = set(load_wei_texts(ROOT / "wei67.json", max_length=2000))
        assert all(line in catalog67 for line in posted)

    asyncio.run(run())


def test_wei67_dm_and_permission_guards_do_not_burn_cooldown() -> None:
    async def run() -> None:
        bot, guild, general, _other, thread = _bot_with_channels()
        dm = FakeInteraction(bot, guild=None, channel=None)
        await wei67_command.callback(dm)
        assert dm.response.messages == [("use this in the server", True)]
        assert bot.wei67_cooldown_remaining() == 0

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

    asyncio.run(run())


def test_wei67_cooldown_reports_remaining_time() -> None:
    async def run() -> None:
        bot, guild, _general, other, _thread = _bot_with_channels()
        first = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(first)
        assert first.response.messages
        assert first.response.messages[0][1] is False
        first_count = 1 + len(other.sent)
        bot.wei67_cooldown_until = time.monotonic() + 125
        second = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(second)
        text, ephemeral = second.response.messages[0]
        assert ephemeral is True
        assert "cooling down" in text
        assert "minute" in text
        assert "second" in text
        assert 1 + len(other.sent) == first_count

    asyncio.run(run())


def test_wei67_can_run_again_after_cooldown() -> None:
    async def run() -> None:
        bot, guild, _general, other, _thread = _bot_with_channels()
        first = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(first)
        first_posted = _wei67_posted(first, other)
        assert WEI67_SEND_MIN <= len(first_posted) <= WEI67_SEND_MAX
        bot.wei67_cooldown_until = time.monotonic() - 1
        other.sent.clear()
        second = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(second)
        assert second.response.messages[0][1] is False
        second_posted = _wei67_posted(second, other)
        assert WEI67_SEND_MIN <= len(second_posted) <= WEI67_SEND_MAX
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
        posted = _wei67_posted(interaction, other)
        assert WEI67_SEND_MIN <= len(posted) <= WEI67_SEND_MAX

    asyncio.run(run())


def test_holiday_date_resolution() -> None:
    spec = load_holiday_spec(ROOT / "wei_holidays.json", root=ROOT)
    christmas = holiday_for_day(spec, "2026-12-24", timezone="Europe/Warsaw")
    assert christmas is not None
    assert christmas.id == "christmas"
    assert christmas.recommended_mix == 0.7
    assert holiday_for_day(spec, "2026-12-23", timezone="Europe/Warsaw") is None
    assert holiday_for_day(spec, "2026-11-01", timezone="Europe/Warsaw") is None
    warsaw = ZoneInfo("Europe/Warsaw")
    wigilia_morning = datetime(2026, 12, 24, 0, 0, tzinfo=warsaw)
    wigilia_night = datetime(2026, 12, 24, 23, 59, tzinfo=warsaw)
    assert holiday_for_day(spec, wigilia_morning, timezone="Europe/Warsaw") is not None
    assert holiday_for_day(spec, wigilia_night, timezone="Europe/Warsaw").id == "christmas"  # type: ignore[union-attr]
    utc_evening = datetime(2026, 12, 23, 23, 30, tzinfo=ZoneInfo("UTC"))
    assert holiday_for_day(spec, utc_evening, timezone="Europe/Warsaw").id == "christmas"  # type: ignore[union-attr]


def test_holiday_priority_wins_on_shared_date() -> None:
    low = Holiday(
        id="low",
        file="low.json",
        entries=1,
        recommended_mix=0.5,
        priority=10,
        dates=frozenset({"2026-12-24"}),
    )
    high = Holiday(
        id="high",
        file="high.json",
        entries=1,
        recommended_mix=0.5,
        priority=90,
        dates=frozenset({"2026-12-24"}),
    )
    spec = HolidaySpec(
        timezone="Europe/Warsaw",
        holidays=(low, high),
        calendar={"2026-12-24": "low"},
        catalogs={"low": ["low wei"], "high": ["high wei"]},
    )
    winner = holiday_for_day(spec, "2026-12-24")
    assert winner is not None
    assert winner.id == "high"


class ScriptedRng:
    def __init__(self, rolls: list[float], inner: random.Random | None = None) -> None:
        self.rolls = list(rolls)
        self.inner = inner or random.Random(1)

    def random(self) -> float:
        return self.rolls.pop(0)

    def choice(self, seq: list[str]) -> str:
        return self.inner.choice(seq)

    def sample(self, seq: list[str], k: int) -> list[str]:
        return self.inner.sample(seq, k)

    def randint(self, a: int, b: int) -> int:
        return self.inner.randint(a, b)

    def uniform(self, a: float, b: float) -> float:
        return self.inner.uniform(a, b)


def test_holiday_mix_routes_between_catalogs() -> None:
    bot, _guild, _general, _other, _thread = _bot_with_channels()
    warsaw = ZoneInfo("Europe/Warsaw")
    bot.now_override = datetime(2026, 12, 24, 12, 0, tzinfo=warsaw)
    christmas = set(load_wei_texts(ROOT / "wei_christmas.json", max_length=2000))
    wei_lines = set(load_wei_texts(ROOT / "wei.json"))

    bot.rng = ScriptedRng([0.0])  # type: ignore[assignment]
    holiday_line, catalog_id = bot.choose_normal_text_wei()
    assert catalog_id == "christmas"
    assert holiday_line in christmas

    bot.rng = ScriptedRng([0.99])  # type: ignore[assignment]
    normal_line, catalog_id = bot.choose_normal_text_wei()
    assert catalog_id == "wei"
    assert normal_line in wei_lines

    bot.now_override = datetime(2026, 12, 23, 12, 0, tzinfo=warsaw)
    bot.rng = ScriptedRng([0.0])  # type: ignore[assignment]
    off_line, catalog_id = bot.choose_normal_text_wei()
    assert catalog_id == "wei"
    assert off_line in wei_lines


def test_wei67_ignores_holiday_mode() -> None:
    async def run() -> None:
        bot, guild, _general, other, _thread = _bot_with_channels()
        bot.now_override = datetime(2026, 12, 24, 18, 0, tzinfo=ZoneInfo("Europe/Warsaw"))
        interaction = FakeInteraction(bot, guild=guild, channel=other)
        await wei67_command.callback(interaction)
        posted = _wei67_posted(interaction, other)
        catalog67 = set(load_wei_texts(ROOT / "wei67.json", max_length=2000))
        christmas = set(load_wei_texts(ROOT / "wei_christmas.json", max_length=2000))
        wei_lines = set(load_wei_texts(ROOT / "wei.json"))
        assert WEI67_SEND_MIN <= len(posted) <= WEI67_SEND_MAX
        assert all(line in catalog67 for line in posted)
        assert christmas.isdisjoint(posted)
        assert wei_lines.isdisjoint(posted)

    asyncio.run(run())


def test_holiday_text_wei_posts_from_active_catalog() -> None:
    async def run() -> None:
        bot, _guild, general, _other, _thread = _bot_with_channels()
        bot.now_override = datetime(2026, 12, 24, 12, 0, tzinfo=ZoneInfo("Europe/Warsaw"))
        bot.rng = ScriptedRng([0.0])  # type: ignore[assignment]
        await bot.post_text_wei()
        christmas = set(load_wei_texts(ROOT / "wei_christmas.json", max_length=2000))
        assert general.sent
        assert general.sent[-1] in christmas

    asyncio.run(run())


if __name__ == "__main__":
    test_sad_wei_command_and_asset()
    test_sad_wei_is_registered()
    test_scheduled_play_does_not_spend_hourly_limit()
    test_voice_due_with_no_hour_gate()
    test_settings_ignore_active_hours()
    test_bot_constructor_accepts_intents()
    test_wei67_cooldown_format()
    test_wei67_sends_five_to_seven_immediately()
    test_wei67_leaves_normal_counter_untouched()
    test_wei67_falls_back_to_followup_when_channel_send_fails()
    test_wei67_dm_and_permission_guards_do_not_burn_cooldown()
    test_wei67_cooldown_reports_remaining_time()
    test_wei67_can_run_again_after_cooldown()
    test_wei67_first_message_is_public_reply()
    test_holiday_date_resolution()
    test_holiday_priority_wins_on_shared_date()
    test_holiday_mix_routes_between_catalogs()
    test_wei67_ignores_holiday_mode()
    test_holiday_text_wei_posts_from_active_catalog()
    print("commands ok")
