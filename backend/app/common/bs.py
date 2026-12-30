"""Bikram Sambat (BS) dates, calculated when shown. The database stores Gregorian dates only."""

import json
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from itertools import accumulate
from pathlib import Path

NEPAL = timezone(timedelta(hours=5, minutes=45))
# BS month lengths follow no formula. frontend/src/lib/bs-calendar.json must stay identical (tested).
_calendar = json.loads((Path(__file__).parent / "bs_calendar.json").read_text())
_FIRST_YEAR: int = _calendar["first_year"]
_START = date.fromisoformat(_calendar["starts"])
# Days from _START to the first day of each month, plus the end of the last one.
_MONTH_STARTS = list(accumulate((days for year in _calendar["months"] for days in year), initial=0))


def to_bs(value: date) -> str | None:
    """2026-12-30 -> '2083-09-15'. Times are taken in Nepal. None outside the known calendar."""
    if isinstance(value, datetime):
        value = value.astimezone(NEPAL).date()
    offset = (value - _START).days
    if not 0 <= offset < _MONTH_STARTS[-1]:
        return None
    month = bisect_right(_MONTH_STARTS, offset) - 1
    return f"{_FIRST_YEAR + month // 12}-{month % 12 + 1:02}-{offset - _MONTH_STARTS[month] + 1:02}"
