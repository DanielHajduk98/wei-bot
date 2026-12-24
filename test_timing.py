"""Schedule checks. Run: python test_timing.py"""

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from holidays import holiday_for_day, load_holiday_spec
import timing
from timing import (
    SCHEDULED_SAD_TRIGGER,
    SCHEDULED_SAD_WEI_FILE,
    random_voice_due,
    scheduled_play_counts_toward_limit,
    scheduled_sad_wei_due,
    seconds_until_clock,
    should_fire_scheduled_sad_wei,
    text_gap_seconds,
    voice_allowed,
    voice_cadence,
    voice_marker_after_play,
)

WARSAW = ZoneInfo("Europe/Warsaw")


def test_active_hours_removed() -> None:
    assert not hasattr(timing, "in_text_window")
    assert not hasattr(timing, "seconds_until_text_window")
    cadence = voice_cadence(2)
    for hour in range(24):
        moment = datetime(2026, 12, 18, hour, 30, tzinfo=WARSAW)
        assert voice_allowed(moment)
        assert random_voice_due(
            moment,
            since_last=cadence.cooldown_seconds,
            cadence=cadence,
            roll=0.0,
        )
    summer = datetime(2026, 7, 13, 3, 0, tzinfo=WARSAW)
    winter_edge = datetime(2026, 12, 13, 16, 59, tzinfo=WARSAW)
    after_old_window = datetime(2026, 12, 13, 23, 30, tzinfo=WARSAW)
    assert voice_allowed(summer)
    assert voice_allowed(winter_edge)
    assert voice_allowed(after_old_window)
    try:
        voice_allowed(datetime(2026, 12, 18, 12, 0))
    except ValueError:
        pass
    else:
        raise AssertionError("naive datetimes must be rejected")


def test_rates() -> None:
    gaps = [text_gap_seconds(2) for _ in range(400)]
    assert all(15 * 60 <= gap <= 45 * 60 for gap in gaps)
    assert 25 * 60 < sum(gaps) / len(gaps) < 35 * 60

    cadence = voice_cadence(2)
    assert cadence.tick_seconds == 300
    assert cadence.cooldown_seconds == 900
    assert abs(cadence.chance - (1 / 3)) < 1e-9
    mean = cadence.cooldown_seconds + cadence.tick_seconds / cadence.chance
    assert abs(mean - 1800) < 1e-6


def test_sad_wei_clock() -> None:
    evening = datetime(2026, 12, 18, 22, 0, tzinfo=WARSAW)
    assert seconds_until_clock(evening, 23, 0) == 3600

    exact = datetime(2026, 12, 18, 23, 0, tzinfo=WARSAW)
    assert seconds_until_clock(exact, 23, 0) == 0
    assert scheduled_sad_wei_due(exact)

    just_after = exact + timedelta(seconds=30)
    assert scheduled_sad_wei_due(just_after)
    assert not scheduled_sad_wei_due(exact + timedelta(seconds=31))

    later = datetime(2026, 12, 18, 23, 30, tzinfo=WARSAW)
    assert not scheduled_sad_wei_due(later)
    next_day = datetime(2026, 12, 19, 23, 0, tzinfo=WARSAW)
    assert seconds_until_clock(later, 23, 0) == (next_day - later).total_seconds()

    before_grace = datetime(2026, 12, 18, 22, 59, 59, tzinfo=WARSAW)
    assert not scheduled_sad_wei_due(before_grace)
    assert seconds_until_clock(before_grace, 23, 0) == 1

    spring = datetime(2026, 3, 28, 23, 30, tzinfo=WARSAW)
    spring_target = datetime(2026, 3, 29, 23, 0, tzinfo=WARSAW)
    assert seconds_until_clock(spring, 23, 0) == (spring_target - spring).total_seconds()


def test_scheduled_sad_wei_skips_hourly_limit() -> None:
    cadence = voice_cadence(2)
    moment = datetime(2026, 12, 18, 23, 0, 10, tzinfo=WARSAW)
    assert not random_voice_due(moment, since_last=1, cadence=cadence, roll=0.0)
    assert should_fire_scheduled_sad_wei(moment, since_last=1, cadence=cadence)
    assert scheduled_sad_wei_due(moment)
    assert not scheduled_play_counts_toward_limit(SCHEDULED_SAD_TRIGGER)
    assert scheduled_play_counts_toward_limit("voice-wei")
    assert scheduled_play_counts_toward_limit("sad-wei")

    previous = 1000.0
    played_at = 5000.0
    assert voice_marker_after_play(previous, played_at, counts_toward_limit=False) == previous
    assert voice_marker_after_play(previous, played_at, counts_toward_limit=True) == played_at
    kept = voice_marker_after_play(
        previous,
        played_at,
        counts_toward_limit=scheduled_play_counts_toward_limit(SCHEDULED_SAD_TRIGGER),
    )
    assert kept == previous
    # Cooldown already elapsed, so a random wei is still allowed after the 23:00 play.
    assert random_voice_due(
        moment,
        since_last=played_at - kept,
        cadence=cadence,
        roll=0.0,
    )
    # A play that counted would start the cooldown over and block that random wei.
    counted = voice_marker_after_play(previous, played_at, counts_toward_limit=True)
    assert not random_voice_due(
        moment,
        since_last=played_at - counted,
        cadence=cadence,
        roll=0.0,
    )
    # Limit already reached: random wei stays blocked, 23:00 still fires, marker stays put.
    recent = 9000.0
    scheduled_at = 9010.0
    assert not random_voice_due(moment, since_last=scheduled_at - recent, cadence=cadence, roll=0.0)
    untouched = voice_marker_after_play(
        recent,
        scheduled_at,
        counts_toward_limit=scheduled_play_counts_toward_limit(SCHEDULED_SAD_TRIGGER),
    )
    assert untouched == recent
    assert not random_voice_due(
        moment,
        since_last=scheduled_at - untouched,
        cadence=cadence,
        roll=0.0,
    )
    assert should_fire_scheduled_sad_wei(moment, since_last=scheduled_at - untouched, cadence=cadence)
    assert SCHEDULED_SAD_WEI_FILE == "from-1m04.mp3"

    other_hour = datetime(2026, 12, 18, 22, 0, tzinfo=WARSAW)
    assert not should_fire_scheduled_sad_wei(other_hour, since_last=10_000, cadence=cadence)


def test_holiday_uses_local_warsaw_date() -> None:
    spec = load_holiday_spec(Path(__file__).resolve().parent / "wei_holidays.json")
    before_midnight_utc = datetime(2026, 12, 23, 23, 30, tzinfo=ZoneInfo("UTC"))
    active = holiday_for_day(spec, before_midnight_utc, timezone="Europe/Warsaw")
    assert active is not None
    assert active.id == "christmas"
    ordinary = datetime(2026, 12, 23, 12, 0, tzinfo=WARSAW)
    assert holiday_for_day(spec, ordinary, timezone="Europe/Warsaw") is None
    quiet = datetime(2026, 11, 1, 12, 0, tzinfo=WARSAW)
    assert holiday_for_day(spec, quiet, timezone="Europe/Warsaw") is None


if __name__ == "__main__":
    test_active_hours_removed()
    test_rates()
    test_sad_wei_clock()
    test_scheduled_sad_wei_skips_hourly_limit()
    test_holiday_uses_local_warsaw_date()
    print("timing ok")
