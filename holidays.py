"""Temporary holiday catalogs mixed into normal text weis."""

from __future__ import annotations

import json
import logging
import random
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from catalog import HOLIDAY_TEXT_MAX_LENGTH, load_wei_texts, pick_fresh

log = logging.getLogger("helios")

REMOVED_HOLIDAY_IDS = frozenset({"andrzejki", "womensday", "valentines"})
EXPECTED_HOLIDAY_IDS = (
    "christmas",
    "newyear",
    "halloween",
    "easter",
    "dyngus",
    "fatthursday",
    "mikolajki",
)


@dataclass(frozen=True)
class Holiday:
    id: str
    file: str
    entries: int
    recommended_mix: float
    priority: int
    dates: frozenset[str]


@dataclass(frozen=True)
class HolidaySpec:
    timezone: str
    holidays: tuple[Holiday, ...]
    calendar: dict[str, str]
    catalogs: dict[str, list[str]]

    @property
    def by_id(self) -> dict[str, Holiday]:
        return {holiday.id: holiday for holiday in self.holidays}


def _as_date_key(when: datetime | date | str, timezone: str) -> str:
    if isinstance(when, str):
        date.fromisoformat(when)
        return when
    if isinstance(when, datetime):
        if when.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        return when.astimezone(ZoneInfo(timezone)).date().isoformat()
    if isinstance(when, date):
        return when.isoformat()
    raise TypeError("when must be a date, datetime, or YYYY-MM-DD string")


def _holiday_dates(entry: dict[str, object]) -> frozenset[str]:
    resolved = entry.get("resolved_dates")
    dates: set[str] = set()
    if isinstance(resolved, dict):
        for year_dates in resolved.values():
            if isinstance(year_dates, list):
                dates.update(str(item) for item in year_dates)
    return frozenset(dates)


def load_holiday_spec(path: Path, *, root: Path | None = None) -> HolidaySpec:
    """Load `wei_holidays.json` and every referenced holiday catalog."""
    base = root if root is not None else path.parent
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError(f"{path.name} must be an object")

    timezone = str(data.get("timezone") or "Europe/Warsaw")
    raw_holidays = data.get("holidays")
    raw_calendar = data.get("calendar")
    if not isinstance(raw_holidays, list):
        raise RuntimeError(f"{path.name} holidays must be a list")
    if not isinstance(raw_calendar, dict):
        raise RuntimeError(f"{path.name} calendar must be an object")

    holidays: list[Holiday] = []
    catalogs: dict[str, list[str]] = {}
    for item in raw_holidays:
        if not isinstance(item, dict):
            raise RuntimeError(f"{path.name} holiday entries must be objects")
        holiday_id = str(item.get("id") or "").strip()
        filename = str(item.get("file") or "").strip()
        if not holiday_id or not filename:
            raise RuntimeError(f"{path.name} holiday is missing id or file")
        if "/" in filename or "\\" in filename or filename in {".", ".."}:
            raise RuntimeError(f"invalid holiday file {filename!r}")
        mix = float(item.get("recommended_mix", 0))
        if not 0 <= mix <= 1:
            raise RuntimeError(f"{holiday_id} recommended_mix must be between 0 and 1")
        holiday = Holiday(
            id=holiday_id,
            file=filename,
            entries=int(item.get("entries") or 0),
            recommended_mix=mix,
            priority=int(item.get("priority") or 0),
            dates=_holiday_dates(item),
        )
        holidays.append(holiday)
        catalog_path = base / filename
        try:
            lines = load_wei_texts(catalog_path, max_length=HOLIDAY_TEXT_MAX_LENGTH)
        except Exception:
            log.exception("%s failed to load", filename)
            lines = []
        catalogs[holiday_id] = lines
        if holiday.entries and len(lines) != holiday.entries:
            log.warning(
                "%s loaded %s lines, expected %s",
                filename,
                len(lines),
                holiday.entries,
            )

    calendar = {str(day): str(holiday_id) for day, holiday_id in raw_calendar.items()}
    return HolidaySpec(
        timezone=timezone,
        holidays=tuple(holidays),
        calendar=calendar,
        catalogs=catalogs,
    )


def holiday_for_day(
    spec: HolidaySpec,
    when: datetime | date | str,
    *,
    timezone: str | None = None,
) -> Holiday | None:
    """Holiday active for the local calendar day, or None.

    `calendar` is the source of dates. If two holidays ever share a day,
    the higher `priority` wins.
    """
    zone = timezone or spec.timezone
    key = _as_date_key(when, zone)
    candidates: list[Holiday] = []
    seen: set[str] = set()

    mapped = spec.calendar.get(key)
    if mapped and mapped in spec.by_id:
        candidates.append(spec.by_id[mapped])
        seen.add(mapped)

    for holiday in spec.holidays:
        if key in holiday.dates and holiday.id not in seen:
            candidates.append(holiday)
            seen.add(holiday.id)

    if not candidates:
        return None
    return max(candidates, key=lambda holiday: (holiday.priority, holiday.id))


def choose_text_catalog(
    *,
    wei_lines: list[str],
    holiday: Holiday | None,
    holiday_lines: list[str] | None,
    rng: random.Random | None = None,
) -> tuple[list[str], str]:
    """Pick wei.json or the active holiday catalog using `recommended_mix`."""
    roller = rng.random if rng is not None else random.random
    if (
        holiday is not None
        and holiday_lines
        and roller() < holiday.recommended_mix
    ):
        return holiday_lines, holiday.id
    return wei_lines, "wei"


def pick_text_wei_line(
    *,
    spec: HolidaySpec,
    wei_lines: list[str],
    previous: str | None,
    when: datetime | date | str,
    timezone: str,
    rng: random.Random | None = None,
) -> tuple[str, str]:
    """One normal text wei. Returns `(line, catalog_id)`."""
    holiday = holiday_for_day(spec, when, timezone=timezone)
    holiday_lines = spec.catalogs.get(holiday.id, []) if holiday is not None else None
    catalog, catalog_id = choose_text_catalog(
        wei_lines=wei_lines,
        holiday=holiday,
        holiday_lines=holiday_lines,
        rng=rng,
    )
    if not catalog:
        raise RuntimeError("wei.json has no lines")
    return pick_fresh(catalog, previous, rng=rng), catalog_id
