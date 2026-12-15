"""When Helios is allowed to wei, and how long to wait between weis."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta


def in_text_window(now: datetime, start_hour: int, end_hour: int) -> bool:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    minutes = now.hour * 60 + now.minute
    return start_hour * 60 <= minutes < end_hour * 60


def seconds_until_text_window(now: datetime, start_hour: int, end_hour: int) -> float:
    if in_text_window(now, start_hour, end_hour):
        return 0
    start = now.replace(hour=start_hour, minute=0, second=0, microsecond=0)
    if start <= now:
        start += timedelta(days=1)
    return (start - now).total_seconds()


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
