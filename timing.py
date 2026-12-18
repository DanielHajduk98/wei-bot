"""When Helios is allowed to wei, and how long to wait between weis."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta

SCHEDULED_SAD_WEI_FILE = "from-1m04.mp3"
SCHEDULED_SAD_HOUR = 23
SCHEDULED_SAD_MINUTE = 0
SCHEDULED_SAD_GRACE_SECONDS = 30.0
SCHEDULED_SAD_TRIGGER = "scheduled-sad-wei"


def voice_allowed(now: datetime) -> bool:
    """Voice wei has no active-hours window. Any timezone-aware moment is allowed."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return True


def text_gap_seconds(weis_per_hour: float) -> float:
    """Uniform wait centered on the target rate. Mean gap is one hour / rate."""
    mean = 3600 / weis_per_hour
    return random.uniform(mean * 0.5, mean * 1.5)


@dataclass(frozen=True)
class VoiceCadence:
    tick_seconds: float
    cooldown_seconds: float
    chance: float


def voice_cadence(weis_per_hour: float) -> VoiceCadence:
    """Occasional voice wei while people are in a channel.

    Checks every few minutes, stays quiet for half a mean gap after a play,
    then rolls a chance. The mean gap lands on one hour / rate.
    """
    mean_gap = 3600 / weis_per_hour
    cooldown = mean_gap / 2
    tick = min(300.0, cooldown)
    chance = tick / (mean_gap - cooldown)
    return VoiceCadence(tick_seconds=tick, cooldown_seconds=cooldown, chance=min(1.0, chance))


def random_voice_due(
    now: datetime,
    *,
    since_last: float,
    cadence: VoiceCadence,
    roll: float,
) -> bool:
    """Whether a random voice wei should play. The hour is not a gate."""
    if not voice_allowed(now):
        return False
    if since_last < cadence.cooldown_seconds:
        return False
    return roll < cadence.chance


def next_daily_clock(now: datetime, hour: int, minute: int = 0) -> datetime:
    """Next `hour:minute` in `now`'s timezone. Returns `now` when it is exact."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError("invalid clock time")
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target < now:
        target += timedelta(days=1)
    return target


def seconds_until_clock(now: datetime, hour: int, minute: int = 0) -> float:
    return (next_daily_clock(now, hour, minute) - now).total_seconds()


def scheduled_sad_wei_due(
    now: datetime,
    *,
    grace_seconds: float = SCHEDULED_SAD_GRACE_SECONDS,
) -> bool:
    """True from 23:00:00 through the grace window, in `now`'s timezone."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    target = now.replace(
        hour=SCHEDULED_SAD_HOUR,
        minute=SCHEDULED_SAD_MINUTE,
        second=0,
        microsecond=0,
    )
    late = (now - target).total_seconds()
    return 0 <= late <= grace_seconds


def should_fire_scheduled_sad_wei(
    now: datetime,
    *,
    since_last: float,
    cadence: VoiceCadence,
) -> bool:
    """23:00 sad wei fires even when the hourly voice budget is already used."""
    _ = (since_last, cadence)
    return scheduled_sad_wei_due(now)


def scheduled_play_counts_toward_limit(trigger: str) -> bool:
    """The 23:00 sad wei is outside the 2-per-hour voice budget."""
    return trigger != SCHEDULED_SAD_TRIGGER


def voice_marker_after_play(previous: float, played_at: float, *, counts_toward_limit: bool) -> float:
    """Cooldown marker. Plays that do not count leave the previous marker in place."""
    if counts_toward_limit:
        return played_at
    return previous
