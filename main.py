"""Daitaku Helios inspired wei bot."""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands

from catalog import (
    WEI67_TEXT_MAX_LENGTH,
    list_sounds,
    load_wei_texts,
    pick_distinct,
    pick_fresh,
    sound_file,
)
from config import Settings, load_settings
from holidays import HolidaySpec, holiday_for_day, load_holiday_spec, pick_text_wei_line
from media import ffmpeg_executable, ffmpeg_ready
from timing import (
    SCHEDULED_SAD_GRACE_SECONDS,
    SCHEDULED_SAD_HOUR,
    SCHEDULED_SAD_MINUTE,
    SCHEDULED_SAD_TRIGGER,
    SCHEDULED_SAD_WEI_FILE,
    VoiceCadence,
    random_voice_due,
    scheduled_play_counts_toward_limit,
    seconds_until_clock,
    should_fire_scheduled_sad_wei,
    voice_cadence,
    voice_marker_after_play,
)

log = logging.getLogger("helios")


async def wait_for_voice_encryption(voice: discord.VoiceClient, timeout: float = 8.0) -> bool:
    """Discord drops audio sent before the DAVE handshake finishes."""
    connection = voice._connection
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if voice.is_connected() and connection.can_encrypt:
            return True
        await asyncio.sleep(0.1)
    return bool(voice.is_connected() and connection.can_encrypt)

CUSTOM_EMOJI = re.compile(r"(?<!<)(?<!<a):([A-Za-z0-9_]{2,32}):")
_missing_emojis: set[str] = set()

WEI67_SEND_MIN = 5
WEI67_SEND_MAX = 7
WEI67_DELAY_MIN = 0.6
WEI67_DELAY_MAX = 1.0
WEI67_COOLDOWN_SECONDS = 1800.0


def format_wei67_cooldown(remaining: float) -> str:
    seconds_left = max(1, int(remaining + 0.999))
    minutes, seconds = divmod(seconds_left, 60)
    parts: list[str] = []
    if minutes:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    if seconds or not parts:
        parts.append(f"{seconds} second" + ("s" if seconds != 1 else ""))
    return " ".join(parts) + " left"


WEI67_THREAD_TYPES = {
    discord.ChannelType.public_thread,
    discord.ChannelType.private_thread,
    discord.ChannelType.news_thread,
}
WEI67_TEXT_CHANNEL_TYPES = {
    discord.ChannelType.text,
    discord.ChannelType.news,
}


def wei67_is_thread(channel: object) -> bool:
    if isinstance(channel, discord.Thread):
        return True
    return getattr(channel, "type", None) in WEI67_THREAD_TYPES


def wei67_channel_supported(channel: object) -> bool:
    if isinstance(channel, (discord.TextChannel, discord.Thread)):
        return True
    channel_type = getattr(channel, "type", None)
    return channel_type in WEI67_TEXT_CHANNEL_TYPES or channel_type in WEI67_THREAD_TYPES


def wei67_permission_error(channel: object, me: object) -> str | None:
    perms = channel.permissions_for(me)  # type: ignore[attr-defined]
    if not perms.view_channel:
        return "I need View Channel in this channel to run /67"
    if wei67_is_thread(channel):
        if not perms.send_messages_in_threads:
            return "I need Send Messages in Threads to run /67 here"
        return None
    if not perms.send_messages:
        return "I need Send Messages in this channel to run /67"
    return None


def render_custom_emojis(text: str, emojis: dict[str, discord.Emoji]) -> str:
    """Turn :daitaku: into <:daitaku:id> so Discord shows the emoji."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        emoji = emojis.get(name)
        if emoji is None:
            if name not in _missing_emojis:
                _missing_emojis.add(name)
                log.warning("no custom emoji :%s: on this server, leaving the shortcode", name)
            return match.group(0)
        return str(emoji)

    return CUSTOM_EMOJI.sub(replace, text)


def voice_target_for(member: discord.Member | None, guild: discord.Guild) -> discord.VoiceChannel | None:
    current = member.voice.channel if member and member.voice else None
    if isinstance(current, discord.VoiceChannel):
        return current
    channels = occupied_voice_channels(guild)
    if not channels:
        return None
    return random.choice(channels)


def occupied_voice_channels(guild: discord.Guild) -> list[discord.VoiceChannel]:
    me = guild.me
    if me is None:
        return []
    afk_id = guild.afk_channel.id if guild.afk_channel else None
    found: list[discord.VoiceChannel] = []
    for channel in guild.voice_channels:
        if channel.id == afk_id:
            continue
        if _human_count(channel, me.id) <= 0:
            continue
        perms = channel.permissions_for(me)
        if perms.connect and perms.speak:
            found.append(channel)
    return found


def _human_count(channel: discord.VoiceChannel, bot_id: int) -> int:
    humans = 0
    for user_id in channel.voice_states:
        if user_id == bot_id:
            continue
        member = channel.guild.get_member(user_id)
        if member is not None and member.bot:
            continue
        humans += 1
    return humans


def _blocked_voice(guild: discord.Guild) -> bool:
    me = guild.me
    if me is None:
        return False
    for channel in guild.voice_channels:
        if _human_count(channel, me.id) <= 0:
            continue
        perms = channel.permissions_for(me)
        if not (perms.connect and perms.speak):
            return True
    return False


class HeliosBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        intents.voice_states = True
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.settings = settings
        self.voice_lock = asyncio.Lock()
        self.text_lock = asyncio.Lock()
        self.wei67_lock = asyncio.Lock()
        self.last_line: str | None = None
        self.last_wei67_line: str | None = None
        self.last_sound: Path | None = None
        self.last_voice_monotonic = 0.0
        self.announced = False
        self.warned_voice_perms = False
        self._tasks: list[asyncio.Task[None]] = []
        self._emoji_fetch_attempted: set[int] = set()
        self.messages_seen = 0
        self.watched_present = False
        self.message_target = random.randint(settings.message_min, settings.message_max)
        self.wei67_cooldown_until = 0.0
        self.ffmpeg = ffmpeg_executable(settings.ffmpeg_path)
        self.rng = random.Random()
        self.sleep = asyncio.sleep
        self.now_override: datetime | None = None
        self.holiday_spec = self._load_holidays()
        register_guild_commands(self.tree, settings.guild_id)
        self.tree.error(on_tree_error)

    def _load_holidays(self) -> HolidaySpec:
        try:
            spec = load_holiday_spec(
                self.settings.holidays_path,
                root=self.settings.holidays_path.parent,
            )
        except Exception:
            log.exception("wei_holidays.json failed to load")
            return HolidaySpec(timezone=self.settings.timezone, holidays=(), calendar={}, catalogs={})
        loaded = sum(1 for lines in spec.catalogs.values() if lines)
        log.info("holiday catalogs loaded: %s", loaded)
        return spec

    async def setup_hook(self) -> None:
        guild = discord.Object(id=self.settings.guild_id)
        try:
            synced = await self.tree.sync(guild=guild)
            names = ", ".join(sorted(command.name for command in synced))
            log.info("synced %s command(s): %s", len(synced), names)
        except Exception:
            log.exception("command sync failed")
        self._tasks = [
            asyncio.create_task(self.voice_loop(), name="voice-wei"),
            asyncio.create_task(self.sad_wei_loop(), name="sad-wei"),
        ]

    async def on_ready(self) -> None:
        if self.announced or self.user is None:
            return
        self.announced = True
        await self.change_presence(activity=discord.Game("wei"))
        guild = self.get_guild(self.settings.guild_id)
        sounds = list_sounds(self.settings.sounds_dir)
        try:
            wei_lines = load_wei_texts(self.settings.wei_path)
        except Exception:
            log.exception("wei.json failed to load")
            wei_lines = []
        try:
            wei67_lines = load_wei_texts(
                self.settings.wei67_path,
                max_length=WEI67_TEXT_MAX_LENGTH,
            )
        except Exception:
            log.exception("wei67.json failed to load")
            wei67_lines = []
        channel = self.get_channel(self.settings.text_channel_id)
        channel_name = getattr(channel, "name", None) or str(self.settings.text_channel_id)
        guild_name = guild.name if guild else str(self.settings.guild_id)
        log.info(
            "awake as %s in %s. text #%s after %s messages (each roll is %s-%s). sounds: %s. wei.json lines: %s. wei67.json lines: %s",
            self.user,
            guild_name,
            channel_name,
            self.message_target,
            self.settings.message_min,
            self.current_message_max(),
            len(sounds),
            len(wei_lines),
            len(wei67_lines),
        )
        if not wei_lines:
            log.error("wei.json has no usable lines")
        if not wei67_lines:
            log.error("wei67.json has no usable lines")
        loaded_holidays = sum(1 for lines in self.holiday_spec.catalogs.values() if lines)
        today = self._clock()
        active = holiday_for_day(
            self.holiday_spec,
            today,
            timezone=self.settings.timezone,
        )
        if active is None:
            log.info(
                "holiday catalogs loaded: %s. no holiday active for %s",
                loaded_holidays,
                today.date().isoformat(),
            )
        else:
            log.info(
                "holiday catalogs loaded: %s. holiday active for %s: %s",
                loaded_holidays,
                today.date().isoformat(),
                active.id,
            )
        if ffmpeg_ready(self.ffmpeg):
            log.info("ffmpeg ok: %s", self.ffmpeg)
        else:
            log.error("voice wei will fail until ffmpeg works")
        self.sync_watched_presence(guild)

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        await super().close()

    def current_message_max(self) -> int:
        cap = self.settings.message_max
        if self.watched_present:
            cap = min(cap, self.settings.watched_message_max)
        return max(cap, self.settings.message_min)

    def _watched_user_present(self, guild: discord.Guild) -> bool:
        watched = self.settings.watched_user_ids
        if not watched:
            return False
        for channel in guild.voice_channels:
            if watched & channel.voice_states.keys():
                return True
        return any(
            (member := guild.get_member(user_id)) is not None and member.status is not discord.Status.offline
            for user_id in watched
        )

    def sync_watched_presence(self, guild: discord.Guild | None) -> None:
        present = guild is not None and self._watched_user_present(guild)
        if present == self.watched_present:
            self._clamp_message_target()
            return
        self.watched_present = present
        self._clamp_message_target()
        log.info(
            "watched user %s, text wei max is %s",
            "here" if present else "away",
            self.current_message_max(),
        )

    def _clamp_message_target(self) -> None:
        cap = self.current_message_max()
        if self.message_target > cap:
            self.message_target = cap
            log.info("text wei target lowered to %s", self.message_target)

    def roll_message_target(self) -> None:
        cap = self.current_message_max()
        self.message_target = random.randint(self.settings.message_min, cap)

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        if member.id not in self.settings.watched_user_ids:
            return
        self.sync_watched_presence(member.guild)
        channel = after.channel
        joined = before.channel is None and isinstance(channel, discord.VoiceChannel)
        if not joined or not isinstance(channel, discord.VoiceChannel):
            return
        afk_id = member.guild.afk_channel.id if member.guild.afk_channel else None
        if channel.id == afk_id:
            return
        try:
            async with self.voice_lock:
                await self.play_voice_wei(channel)
        except Exception:
            log.exception("welcome wei failed")

    async def on_presence_update(self, before: discord.Member, after: discord.Member) -> None:
        if after.id not in self.settings.watched_user_ids:
            return
        self.sync_watched_presence(after.guild)

    async def on_message(self, message: discord.Message) -> None:
        if self.user is None or message.author.id == self.user.id:
            return
        if message.channel.id != self.settings.text_channel_id:
            return
        if message.author.id in self.settings.watched_user_ids:
            if not self.watched_present:
                self.watched_present = True
                log.info("watched user here, text wei max is %s", self.current_message_max())
            self._clamp_message_target()
        should_send = False
        async with self.text_lock:
            self.messages_seen += 1
            if self.messages_seen >= self.message_target:
                self.messages_seen = 0
                self.roll_message_target()
                should_send = True
                log.info("next text wei after %s messages", self.message_target)
        if should_send:
            try:
                await self.post_text_wei()
            except Exception:
                log.exception("text wei failed")

    async def voice_loop(self) -> None:
        await self.wait_until_ready()
        cadence = voice_cadence(self.settings.weis_per_hour)
        log.info(
            "voice wei every %.0f min at any hour, at least %.0f min apart, %.0f%% chance (about %s/hour while people are in voice)",
            cadence.tick_seconds / 60,
            cadence.cooldown_seconds / 60,
            cadence.chance * 100,
            self.settings.weis_per_hour,
        )
        while not self.is_closed():
            try:
                await asyncio.sleep(cadence.tick_seconds)
                if not self._random_voice_due(cadence, roll=random.random()):
                    continue
                guild = self.get_guild(self.settings.guild_id)
                if guild is None:
                    log.warning("guild %s is not visible", self.settings.guild_id)
                    continue
                channels = occupied_voice_channels(guild)
                if not channels:
                    if not self.warned_voice_perms and _blocked_voice(guild):
                        self.warned_voice_perms = True
                        log.warning("people are in voice, but Helios cannot connect and speak")
                    continue
                channel = random.choice(channels)
                async with self.voice_lock:
                    if not self._random_voice_due(cadence, roll=0.0):
                        continue
                    await self.play_voice_wei(channel)
                    self.note_voice_play("voice-wei")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("voice wei failed")
                await asyncio.sleep(60)

    def _clock(self) -> datetime:
        if self.now_override is not None:
            return self.now_override
        return datetime.now(ZoneInfo(self.settings.timezone))

    def note_voice_play(self, trigger: str) -> None:
        """Move the hourly cooldown marker. The 23:00 sad wei leaves it alone."""
        self.last_voice_monotonic = voice_marker_after_play(
            self.last_voice_monotonic,
            time.monotonic(),
            counts_toward_limit=scheduled_play_counts_toward_limit(trigger),
        )

    def _random_voice_due(self, cadence: VoiceCadence, roll: float) -> bool:
        return random_voice_due(
            self._clock(),
            since_last=time.monotonic() - self.last_voice_monotonic,
            cadence=cadence,
            roll=roll,
        )

    async def sad_wei_loop(self) -> None:
        """Play from-1m04.mp3 at 23:00. This play is outside the hourly voice budget."""
        await self.wait_until_ready()
        log.info(
            "sad wei at %02d:%02d %s plays %s and does not count toward the %s/hour limit",
            SCHEDULED_SAD_HOUR,
            SCHEDULED_SAD_MINUTE,
            self.settings.timezone,
            SCHEDULED_SAD_WEI_FILE,
            self.settings.weis_per_hour,
        )
        while not self.is_closed():
            try:
                now = self._clock()
                if should_fire_scheduled_sad_wei(
                    now,
                    since_last=time.monotonic() - self.last_voice_monotonic,
                    cadence=voice_cadence(self.settings.weis_per_hour),
                ):
                    await self.play_scheduled_sad_wei()
                    await asyncio.sleep(SCHEDULED_SAD_GRACE_SECONDS + 1)
                    continue
                delay = seconds_until_clock(now, SCHEDULED_SAD_HOUR, SCHEDULED_SAD_MINUTE)
                log.info("next sad wei in %.0f min", delay / 60)
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("sad wei schedule failed")
                await asyncio.sleep(SCHEDULED_SAD_GRACE_SECONDS + 1)

    async def play_scheduled_sad_wei(self) -> None:
        guild = self.get_guild(self.settings.guild_id)
        if guild is None:
            log.warning("guild %s is not visible; skipped 23:00 sad wei", self.settings.guild_id)
            return
        channels = occupied_voice_channels(guild)
        if not channels:
            log.info("23:00 sad wei skipped; nobody is in voice")
            return
        path = sound_file(self.settings.sounds_dir, SCHEDULED_SAD_WEI_FILE)
        channel = random.choice(channels)
        async with self.voice_lock:
            await self.play_voice_file(channel, path, label="scheduled sad wei")
            self.note_voice_play(SCHEDULED_SAD_TRIGGER)

    def wei67_cooldown_remaining(self, now: float | None = None) -> float:
        current = time.monotonic() if now is None else now
        return max(0.0, self.wei67_cooldown_until - current)

    def load_wei67_texts(self) -> list[str]:
        return load_wei_texts(self.settings.wei67_path, max_length=WEI67_TEXT_MAX_LENGTH)

    async def resolve_wei67_channel(
        self,
        channel: discord.abc.Messageable,
    ) -> discord.TextChannel | discord.Thread:
        if wei67_channel_supported(channel):
            return channel  # type: ignore[return-value]
        channel_id = getattr(channel, "id", None)
        if channel_id is None:
            raise RuntimeError("67 channel is missing")
        resolved = self.get_channel(channel_id)
        if resolved is None:
            resolved = await self.fetch_channel(channel_id)
        if not wei67_channel_supported(resolved):
            raise RuntimeError("67 can only post in a server text channel or thread")
        return resolved  # type: ignore[return-value]

    def wei67_inter_message_delay(self) -> float:
        return self.rng.uniform(WEI67_DELAY_MIN, WEI67_DELAY_MAX)

    async def claim_wei67_lines(self, guild: discord.Guild) -> list[str]:
        """Take the cooldown and return 5-7 distinct rendered wei67 lines."""
        async with self.wei67_lock:
            remaining_cooldown = self.wei67_cooldown_remaining()
            if remaining_cooldown > 0:
                raise RuntimeError(
                    f"/67 is cooling down, {format_wei67_cooldown(remaining_cooldown)}"
                )
            texts = self.load_wei67_texts()
            if not texts:
                raise RuntimeError("wei67.json has no lines")
            count = self.rng.randint(WEI67_SEND_MIN, WEI67_SEND_MAX)
            picked = pick_distinct(texts, count, rng=self.rng)
            rendered: list[str] = []
            for line in picked:
                rendered.append(await self.with_custom_emojis(guild, line))
            self.last_wei67_line = picked[-1]
            self.wei67_cooldown_until = time.monotonic() + WEI67_COOLDOWN_SECONDS
        log.info("67 sent %s lines", len(rendered))
        return rendered

    async def send_wei67_rest(
        self,
        interaction: discord.Interaction,
        channel: discord.abc.Messageable,
        lines: list[str],
    ) -> None:
        target = await self.resolve_wei67_channel(channel)
        for line in lines:
            await self.sleep(self.wei67_inter_message_delay())
            try:
                await target.send(content=line)
            except Exception:
                log.exception("67 channel send failed, falling back to followup")
                await interaction.followup.send(line)

    def choose_normal_text_wei(self) -> tuple[str, str]:
        """One automatic or `/wei text` line, with holiday mix when a holiday is active."""
        wei_lines = load_wei_texts(self.settings.wei_path)
        if not wei_lines:
            raise RuntimeError("wei.json has no lines")
        return pick_text_wei_line(
            spec=self.holiday_spec,
            wei_lines=wei_lines,
            previous=self.last_line,
            when=self._clock(),
            timezone=self.settings.timezone,
            rng=self.rng,
        )

    async def post_text_wei(self) -> None:
        async with self.text_lock:
            channel = self.get_channel(self.settings.text_channel_id)
            if channel is None:
                channel = await self.fetch_channel(self.settings.text_channel_id)
            guild = getattr(channel, "guild", None)
            if guild is None or not hasattr(channel, "send"):
                raise RuntimeError(
                    f"TEXT_CHANNEL_ID {self.settings.text_channel_id} is not a server text channel"
                )
            content, catalog_id = self.choose_normal_text_wei()
            self.last_line = content
            content = await self.with_custom_emojis(guild, content)
            await channel.send(content=content)
            log.info("text wei in #%s from %s", getattr(channel, "name", channel.id), catalog_id)

    async def with_custom_emojis(self, guild: discord.Guild, text: str) -> str:
        if ":" not in text:
            return text
        names = set(CUSTOM_EMOJI.findall(text))
        if not names:
            return text
        emojis = {emoji.name: emoji for emoji in guild.emojis}
        if not names.issubset(emojis) and guild.id not in self._emoji_fetch_attempted:
            self._emoji_fetch_attempted.add(guild.id)
            try:
                emojis = {emoji.name: emoji for emoji in await guild.fetch_emojis()}
            except discord.HTTPException:
                log.warning("could not fetch custom emojis for %s", guild.name)
        return render_custom_emojis(text, emojis)

    async def play_voice_wei(self, channel: discord.VoiceChannel) -> None:
        sounds = list_sounds(self.settings.sounds_dir)
        if not sounds:
            raise RuntimeError("no audio files in sounds/")
        path = pick_fresh(sounds, self.last_sound)
        await self.play_voice_file(channel, path, label="voice wei")

    async def play_voice_file(self, channel: discord.VoiceChannel, path: Path, *, label: str) -> None:
        self.last_sound = path
        existing = channel.guild.voice_client
        voice: discord.VoiceClient | None = (
            existing if isinstance(existing, discord.VoiceClient) and existing.is_connected() else None
        )
        try:
            if voice is None:
                voice = await channel.connect(self_deaf=False, timeout=30)
            elif voice.channel is None or voice.channel.id != channel.id:
                await voice.move_to(channel)
            encrypted = await wait_for_voice_encryption(voice)
            if not encrypted:
                log.warning("voice encryption was not ready in %s; the clip may be silent", channel.name)
            source = discord.FFmpegPCMAudio(str(path), executable=self.ffmpeg)
            finished = asyncio.Event()
            loop = asyncio.get_running_loop()
            errors: list[BaseException] = []

            def after(err: BaseException | None) -> None:
                if err is not None:
                    errors.append(err)
                loop.call_soon_threadsafe(finished.set)

            voice.play(source, after=after)
            await asyncio.wait_for(finished.wait(), timeout=180)
            await asyncio.sleep(0.6)
            if errors:
                raise errors[0]
            log.info("%s in %s (%s)", label, channel.name, path.name)
        finally:
            if voice is not None:
                try:
                    if voice.is_playing():
                        voice.stop()
                    if voice.is_connected():
                        await voice.disconnect(force=True)
                except Exception:
                    log.exception("leaving voice failed")


@app_commands.command(name="wei", description="Wei right now")
@app_commands.describe(where="Text channel or voice")
@app_commands.choices(
    where=[
        app_commands.Choice(name="text", value="text"),
        app_commands.Choice(name="voice", value="voice"),
    ]
)
@app_commands.checks.cooldown(1, 20.0, key=lambda interaction: interaction.guild_id)
async def wei_command(interaction: discord.Interaction, where: str) -> None:
    client = interaction.client
    if not isinstance(client, HeliosBot):
        await interaction.response.send_message("wei failed", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    try:
        if where == "text":
            await client.post_text_wei()
            await interaction.followup.send("wei posted", ephemeral=True)
            return
        guild = interaction.guild
        if guild is None:
            await interaction.followup.send("use this in the server", ephemeral=True)
            return
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        target = voice_target_for(member, guild)
        if target is None:
            await interaction.followup.send("nobody is in a voice channel", ephemeral=True)
            return
        async with client.voice_lock:
            await client.play_voice_wei(target)
            client.note_voice_play("voice-wei")
        await interaction.followup.send(f"wei in {target.name}", ephemeral=True)
    except Exception:
        log.exception("manual wei failed")
        await interaction.followup.send("wei failed", ephemeral=True)


@app_commands.command(name="67", description="Drop a handful of 67 weis in this channel")
async def wei67_command(interaction: discord.Interaction) -> None:
    client = interaction.client
    if not isinstance(client, HeliosBot):
        await interaction.response.send_message("67 failed", ephemeral=True)
        return
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("use this in the server", ephemeral=True)
        return
    channel = interaction.channel
    if not wei67_channel_supported(channel):
        await interaction.response.send_message(
            "use /67 in a server text channel or thread",
            ephemeral=True,
        )
        return
    me = guild.me
    if me is None:
        await interaction.response.send_message("67 failed", ephemeral=True)
        return
    missing = wei67_permission_error(channel, me)
    if missing:
        await interaction.response.send_message(missing, ephemeral=True)
        return
    remaining = client.wei67_cooldown_remaining()
    if remaining > 0:
        await interaction.response.send_message(
            f"/67 is cooling down, {format_wei67_cooldown(remaining)}",
            ephemeral=True,
        )
        return
    try:
        lines = await client.claim_wei67_lines(guild)
    except Exception:
        log.exception("67 failed to start")
        if not interaction.response.is_done():
            await interaction.response.send_message("67 failed", ephemeral=True)
        return
    await interaction.response.send_message(lines[0])
    try:
        await client.send_wei67_rest(interaction, channel, lines[1:])  # type: ignore[arg-type]
    except Exception:
        log.exception("67 follow-up send failed")


def guild_slash_commands() -> tuple[app_commands.Command, ...]:
    return (wei_command, sad_wei_command, wei67_command)


def register_guild_commands(tree: app_commands.CommandTree, guild_id: int) -> None:
    guild = discord.Object(id=guild_id)
    for command in guild_slash_commands():
        tree.add_command(command, guild=guild)


@app_commands.command(name="sad-wei", description="Play the sad wei in voice")
@app_commands.checks.cooldown(1, 20.0, key=lambda interaction: interaction.guild_id)
async def sad_wei_command(interaction: discord.Interaction) -> None:
    client = interaction.client
    if not isinstance(client, HeliosBot):
        await interaction.response.send_message("sad wei failed", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    try:
        guild = interaction.guild
        if guild is None:
            await interaction.followup.send("use this in the server", ephemeral=True)
            return
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        target = voice_target_for(member, guild)
        if target is None:
            await interaction.followup.send("nobody is in a voice channel", ephemeral=True)
            return
        path = sound_file(client.settings.sounds_dir, SCHEDULED_SAD_WEI_FILE)
        async with client.voice_lock:
            await client.play_voice_file(target, path, label="sad wei")
            client.note_voice_play("sad-wei")
        await interaction.followup.send(f"sad wei in {target.name}", ephemeral=True)
    except Exception:
        log.exception("manual sad wei failed")
        await interaction.followup.send("sad wei failed", ephemeral=True)


async def on_tree_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    if isinstance(error, app_commands.CommandOnCooldown):
        if not interaction.response.is_done():
            await interaction.response.send_message("wei is cooling down", ephemeral=True)
        return
    log.exception("command failed", exc_info=error)
    if interaction.response.is_done():
        await interaction.followup.send("wei failed", ephemeral=True)
    else:
        await interaction.response.send_message("wei failed", ephemeral=True)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("discord").setLevel(logging.WARNING)
    if os.environ.get("TEXT_WINDOW_START", "").strip() or os.environ.get("TEXT_WINDOW_END", "").strip():
        log.info("TEXT_WINDOW_START and TEXT_WINDOW_END are ignored; Helios is active every hour")
    settings = load_settings()
    log.info("timezone %s; voice wei is active every hour", settings.timezone)
    HeliosBot(settings).run(settings.token, log_handler=None)


if __name__ == "__main__":
    main()
