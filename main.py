"""Daitaku Helios inspired wei bot."""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from catalog import list_sounds, load_wei_texts, pick_fresh
from config import Settings, load_settings
from media import ffmpeg_executable, ffmpeg_ready
from timing import voice_cadence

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
    for user_id, state in channel.voice_states.items():
        if user_id == bot_id:
            continue
        member = state.member or channel.guild.get_member(user_id)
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
        self.last_line: str | None = None
        self.last_sound: Path | None = None
        self.last_voice_monotonic = 0.0
        self.announced = False
        self.warned_voice_perms = False
        self._tasks: list[asyncio.Task[None]] = []
        self._emoji_fetch_attempted: set[int] = set()
        self.messages_seen = 0
        self.watched_present = False
        self.message_target = random.randint(settings.message_min, settings.message_max)
        self.ffmpeg = ffmpeg_executable(settings.ffmpeg_path)
        self.tree.add_command(wei_command, guild=discord.Object(id=settings.guild_id))
        self.tree.error(on_tree_error)

    async def setup_hook(self) -> None:
        guild = discord.Object(id=self.settings.guild_id)
        try:
            synced = await self.tree.sync(guild=guild)
            log.info("synced %s command(s)", len(synced))
        except Exception:
            log.exception("command sync failed")
        self._tasks = [
            asyncio.create_task(self.voice_loop(), name="voice-wei"),
        ]

    async def on_ready(self) -> None:
        if self.announced or self.user is None:
            return
        self.announced = True
        await self.change_presence(activity=discord.Game("wei"))
        guild = self.get_guild(self.settings.guild_id)
        sounds = list_sounds(self.settings.sounds_dir)
        channel = self.get_channel(self.settings.text_channel_id)
        channel_name = getattr(channel, "name", None) or str(self.settings.text_channel_id)
        guild_name = guild.name if guild else str(self.settings.guild_id)
        log.info(
            "awake as %s in %s. text #%s after %s messages (each roll is %s-%s). sounds: %s",
            self.user,
            guild_name,
            channel_name,
            self.message_target,
            self.settings.message_min,
            self.current_message_max(),
            len(sounds),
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
        joined = before.channel is None and isinstance(after.channel, discord.VoiceChannel)
        if not joined:
            return
        afk_id = member.guild.afk_channel.id if member.guild.afk_channel else None
        if after.channel.id == afk_id:
            return
        try:
            async with self.voice_lock:
                await self.play_voice_wei(after.channel)
                self.last_voice_monotonic = time.monotonic()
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
            "voice wei every %.0f min, at least %.0f min apart, %.0f%% chance (about %s/hour while people are in voice)",
            cadence.tick_seconds / 60,
            cadence.cooldown_seconds / 60,
            cadence.chance * 100,
            self.settings.weis_per_hour,
        )
        while not self.is_closed():
            try:
                await asyncio.sleep(cadence.tick_seconds)
                if time.monotonic() - self.last_voice_monotonic < cadence.cooldown_seconds:
                    continue
                if random.random() >= cadence.chance:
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
                    if time.monotonic() - self.last_voice_monotonic < cadence.cooldown_seconds:
                        continue
                    await self.play_voice_wei(channel)
                    self.last_voice_monotonic = time.monotonic()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("voice wei failed")
                await asyncio.sleep(60)

    async def post_text_wei(self) -> None:
        async with self.text_lock:
            channel = self.get_channel(self.settings.text_channel_id)
            if channel is None:
                channel = await self.fetch_channel(self.settings.text_channel_id)
            if not isinstance(channel, discord.TextChannel):
                raise RuntimeError(
                    f"TEXT_CHANNEL_ID {self.settings.text_channel_id} is not a server text channel"
                )
            texts = load_wei_texts(self.settings.wei_path)
            if not texts:
                raise RuntimeError("wei.json has no lines")
            content = pick_fresh(texts, self.last_line)
            self.last_line = content
            content = await self.with_custom_emojis(channel.guild, content)
            await channel.send(content=content)
            log.info("text wei in #%s", channel.name)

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
            log.info("voice wei in %s (%s)", channel.name, path.name)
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
        current = member.voice.channel if member and member.voice else None
        if isinstance(current, discord.VoiceChannel):
            target = current
        else:
            channels = occupied_voice_channels(guild)
            target = random.choice(channels) if channels else None
        if target is None:
            await interaction.followup.send("nobody is in a voice channel", ephemeral=True)
            return
        async with client.voice_lock:
            await client.play_voice_wei(target)
            client.last_voice_monotonic = time.monotonic()
        await interaction.followup.send(f"wei in {target.name}", ephemeral=True)
    except Exception:
        log.exception("manual wei failed")
        await interaction.followup.send("wei failed", ephemeral=True)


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
    settings = load_settings()
    HeliosBot(settings).run(settings.token, log_handler=None)


if __name__ == "__main__":
    main()
