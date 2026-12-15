"""Schedule checks. Run: python test_timing.py"""

from datetime import datetime
from zoneinfo import ZoneInfo

from timing import in_text_window, seconds_until_text_window, text_gap_seconds, voice_cadence

WARSAW = ZoneInfo("Europe/Warsaw")


def test_window_edges() -> None:
    assert in_text_window(datetime(2026, 12, 13, 17, 0, tzinfo=WARSAW), 17, 23)
    assert in_text_window(datetime(2026, 12, 13, 22, 59, tzinfo=WARSAW), 17, 23)
    assert not in_text_window(datetime(2026, 12, 13, 23, 0, tzinfo=WARSAW), 17, 23)
    assert not in_text_window(datetime(2026, 12, 13, 16, 59, tzinfo=WARSAW), 17, 23)
    assert in_text_window(datetime(2026, 7, 13, 17, 0, tzinfo=WARSAW), 17, 23)


def test_wait_until_window() -> None:
    evening = datetime(2026, 12, 13, 18, 0, tzinfo=WARSAW)
    assert seconds_until_text_window(evening, 17, 23) == 0

    before = datetime(2026, 12, 13, 16, 30, tzinfo=WARSAW)
    assert seconds_until_text_window(before, 17, 23) == 30 * 60

    after = datetime(2026, 12, 13, 23, 30, tzinfo=WARSAW)
    assert seconds_until_text_window(after, 17, 23) == 17.5 * 3600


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


if __name__ == "__main__":
    test_window_edges()
    test_wait_until_window()
    test_rates()
    print("timing ok")
