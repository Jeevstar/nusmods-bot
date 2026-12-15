"""Where NUS venues are: Google Maps links and walking times between classes.

data/venues.json maps a venue code to [latitude, longitude]. It's a slimmed copy
of website/src/data/venues.json from the open-source NUSMods project
(github.com/nusmodifications/nusmods, MIT licence). Venues not in it simply get
no map button and no walking warning.
"""

import json
import math
import os
from functools import lru_cache
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "venues.json")

# Campus walking: about 80 m a minute, and paths are ~25% longer than a straight
# line (buildings, stairs, Kent Ridge's hills). Gives LT27 → COM1 ≈ 13 min.
WALK_M_PER_MIN = 80
DETOUR = 1.25


@lru_cache(maxsize=1)
def _venues() -> dict[str, list[float]]:
    try:
        with open(_PATH, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {}


def location(venue: str) -> tuple[float, float] | None:
    spot = _venues().get((venue or "").strip())
    return (spot[0], spot[1]) if spot else None


def maps_url(venue: str) -> str | None:
    spot = location(venue)
    if spot is None:
        return None
    return f"https://www.google.com/maps/search/?api=1&query={spot[0]},{spot[1]}"


def map_buttons(lessons: list[dict]) -> InlineKeyboardMarkup | None:
    """One '📍 VENUE in Maps' button per different venue (at most 3), or None."""
    buttons, seen = [], set()
    for lesson in lessons:
        venue = lesson.get("venue", "")
        url = maps_url(venue)
        if url and venue not in seen:
            seen.add(venue)
            buttons.append([InlineKeyboardButton(f"📍 {venue} in Maps", url=url)])
    return InlineKeyboardMarkup(buttons[:3]) if buttons else None


def distance_m(a: str, b: str) -> float | None:
    """Straight-line distance between two venues in metres (haversine formula)."""
    pa, pb = location(a), location(b)
    if pa is None or pb is None:
        return None
    lat1, lng1, lat2, lng2 = map(math.radians, (*pa, *pb))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def walk_minutes(a: str, b: str) -> int | None:
    metres = distance_m(a, b)
    if metres is None:
        return None
    return math.ceil(metres * DETOUR / WALK_M_PER_MIN)


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[2:])


def previous_class(todays: list[dict], next_lesson: dict, within: int = 30) -> dict | None:
    """The class that ends right before next_lesson (at most `within` minutes before)."""
    start = _minutes(next_lesson["startTime"])
    before = [
        l for l in todays
        if l is not next_lesson and 0 <= start - _minutes(l["endTime"]) <= within
    ]
    return max(before, key=lambda l: l["endTime"]) if before else None


def far_warning(previous: dict | None, next_lesson: dict) -> str | None:
    """'⚠️ ~15 min walk from LT27...' if the walk is long and the gap is too short for it."""
    if previous is None or not previous.get("venue") or not next_lesson.get("venue"):
        return None
    walk = walk_minutes(previous["venue"], next_lesson["venue"])
    if walk is None or walk < 8:
        return None
    gap = _minutes(next_lesson["startTime"]) - _minutes(previous["endTime"])
    if gap >= walk:
        return None
    line = (
        f"⚠️ <b>~{walk} min walk</b> from {escape(previous['venue'])}. "
        f"Leave as soon as {escape(previous['module'])} ends 🏃"
    )
    if walk >= 15:
        line += " (or catch the shuttle bus)"
    return line
