"""Helpers for events users add themselves: reading dates and times they type,
and working out when deadline reminders are due."""

import re
from datetime import date, datetime, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def parse_time(text: str) -> str | None:
    """'7:30', '07:30' or '0730' → '07:30'. Returns None if it isn't a valid time."""
    text = text.strip().replace(".", ":")
    if ":" in text:
        hours, _, minutes = text.partition(":")
    elif text.isdigit() and len(text) in (3, 4):
        hours, minutes = text[:-2], text[-2:]
    else:
        return None
    if not (hours.isdigit() and minutes.isdigit()):
        return None
    h, m = int(hours), int(minutes)
    if 0 <= h <= 23 and 0 <= m <= 59:
        return f"{h:02d}:{m:02d}"
    return None


def parse_date(text: str, today: date) -> date | None:
    """Understand the ways people type a date. Returns None if it can't.

    today, tomorrow, tmr · mon, friday (the next one, today counts) ·
    20 jan, jan 20, 20/1, 20/01/2027, 2027-01-20
    A date without a year that has already passed this year means next year.
    """
    text = text.strip().lower().rstrip(".")
    if text in ("today", "tdy"):
        return today
    if text in ("tomorrow", "tmr", "tmrw", "tomoro"):
        return today + timedelta(days=1)
    for i, name in enumerate(WEEKDAYS):
        if len(text) >= 3 and name.startswith(text):  # "fri", "thurs", "wednesday"
            return today + timedelta(days=(i - today.weekday()) % 7)

    try:
        return date.fromisoformat(text)  # 2027-01-20
    except ValueError:
        pass

    day = month = year = None
    if m := re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?", text):  # 20/1, 20/01/2027
        day, month = int(m[1]), int(m[2])
        year = int(m[3]) if m[3] else None
    elif m := re.fullmatch(r"(\d{1,2})\s*([a-z]+)(?:\s+(\d{4}))?", text):  # 20 jan
        day, month, year = int(m[1]), _month(m[2]), int(m[3]) if m[3] else None
    elif m := re.fullmatch(r"([a-z]+)\s*(\d{1,2})(?:\s+(\d{4}))?", text):  # jan 20
        day, month, year = int(m[2]), _month(m[1]), int(m[3]) if m[3] else None
    if not day or not month:
        return None
    if year is not None and year < 100:
        year += 2000
    try:
        result = date(year or today.year, month, day)
    except ValueError:
        return None
    if year is None and result < today:
        result = result.replace(year=today.year + 1)
    return result


def _month(text: str) -> int | None:
    text = text[:3]
    return MONTHS.index(text) + 1 if text in MONTHS else None


def parse_time_range(text: str) -> tuple[str, str] | None:
    """'14:00-16:00', '1400 - 1600', '14-16' or '2pm-4pm' → ('1400', '1600')."""
    parts = re.split(r"\s*(?:-|–|to)\s*", text.strip().lower())
    if len(parts) != 2:
        return None
    start, end = (_hhmm(part) for part in parts)
    if start is None or end is None or end <= start:
        return None
    return start, end


def parse_single_time(text: str) -> str | None:
    """'23:59', '2359', '11pm', '9' → '2359' / '2300' / '0900'."""
    return _hhmm(text)


def _hhmm(text: str) -> str | None:
    text = text.strip().lower().replace(" ", "")
    pm = text.endswith("pm")
    am = text.endswith("am")
    if pm or am:
        text = text[:-2]
    if text.isdigit() and len(text) <= 2:
        text += ":00"  # "14" → "14:00"
    parsed = parse_time(text)  # → "14:00" or None
    if parsed is None:
        return None
    hours, minutes = int(parsed[:2]), int(parsed[3:])
    if pm or am:
        if not 1 <= hours <= 12:
            return None
        hours = hours % 12 + (12 if pm else 0)
    return f"{hours:02d}{minutes:02d}"


def due_at(deadline: dict, tz) -> datetime:
    """When a deadline is due, as a Singapore-time datetime."""
    day = date.fromisoformat(deadline["date"])
    hhmm = deadline["start"] or "2359"
    return datetime(day.year, day.month, day.day, int(hhmm[:2]), int(hhmm[2:]), tzinfo=tz)


def deadline_reminder_due(deadline: dict, now: datetime) -> str | None:
    """Which reminder to send now: '2h', '24h' or None.

    If both are due at once (e.g. a deadline added 1 hour before it's due),
    only the 2h one is sent, and the 24h one is skipped.
    """
    due = due_at(deadline, now.tzinfo)
    if now >= due:
        return None
    if not deadline["reminded_2h"] and now >= due - timedelta(hours=2):
        return "2h"
    if not deadline["reminded_24h"] and now >= due - timedelta(hours=24):
        return "24h"
    return None


def time_left(due: datetime, now: datetime) -> str:
    """'45 min', '3 h', '1 day'."""
    minutes = int((due - now).total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 1)} min"
    hours = round(minutes / 60)
    if hours < 24:
        return f"{hours} h"
    days = round(hours / 24)
    return "1 day" if days == 1 else f"{days} days"
