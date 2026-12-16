"""Dates on signals: parse what search results print, and score how fresh a signal is."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

_FORMATS = ("%Y-%m-%d", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%b %d %Y", "%d/%m/%Y")
_UNIT_DAYS = {"hour": 0, "minute": 0, "second": 0, "day": 1, "week": 7}


def parse_date(raw: str | None, today: date) -> date | None:
    """'3 days ago', '1 month ago', 'Mar 5, 2026', '2026-03-05' -> a date. Unknown or future -> None."""
    s = (raw or "").strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", s, re.I)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        if unit in _UNIT_DAYS:
            when = today - timedelta(days=n * _UNIT_DAYS[unit])
        else:
            months = n * (12 if unit == "year" else 1)
            y, mo = divmod(today.year * 12 + today.month - 1 - months, 12)
            when = _clamp(y, mo + 1, today.day)
        return when
    for fmt in _FORMATS:
        try:
            when = datetime.strptime(s, fmt).date()
        except ValueError:
            continue
        return when if when <= today else None
    return None


def _clamp(year: int, month: int, day: int) -> date:
    for d in (day, 30, 29, 28):
        try:
            return date(year, month, d)
        except ValueError:
            continue
    raise ValueError("unreachable")


def freshness(when: date | None, today: date) -> float:
    """1.0 under a year old, 0.5 for one to two years, 0.0 older; 0.5 when the date is unknown."""
    if when is None:
        return 0.5
    age = (today - when).days
    return 1.0 if age < 365 else 0.5 if age < 730 else 0.0
