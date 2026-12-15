"""Rain warning for the morning message, from Singapore's official weather forecast.

Source: data.gov.sg's 24-hour forecast (from the Meteorological Service Singapore),
free and with no API key. It gives a forecast for each region (north, south, east,
west, central) for each part of the day. NUS (Kent Ridge) is in the west.

If the forecast can't be downloaded, the morning message just goes out without it.
"""

import logging
import time
from datetime import datetime

import httpx

log = logging.getLogger(__name__)

API = "https://api-open.data.gov.sg/v2/real-time/api/twenty-four-hr-forecast"
REGION = "west"
CACHE_SECONDS = 30 * 60  # everyone's morning message shares one download
RAINY_WORDS = ("shower", "rain", "thunder", "drizzle")

_cache: tuple[float, list[dict]] | None = None


def parse(data: dict) -> list[dict]:
    """The API's JSON → [{'start': datetime, 'end': datetime, 'text': 'Thundery Showers'}, ...]"""
    periods = []
    for record in data.get("data", {}).get("records", []):
        for period in record.get("periods", []):
            try:
                periods.append(
                    {
                        "start": datetime.fromisoformat(period["timePeriod"]["start"]),
                        "end": datetime.fromisoformat(period["timePeriod"]["end"]),
                        "text": period["regions"][REGION]["text"],
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue  # skip anything in an unexpected shape
    return periods


async def get_periods() -> list[dict]:
    """Today's forecast periods (cached for 30 minutes). Empty list if unavailable."""
    global _cache
    if _cache is not None and time.monotonic() - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(API)
            response.raise_for_status()
            periods = parse(response.json())
    except Exception as error:
        log.warning("Weather forecast unavailable: %r", error)
        periods = []
    _cache = (time.monotonic(), periods)
    return periods


def is_rainy(text: str) -> bool:
    return any(word in text.lower() for word in RAINY_WORDS)


def _part_of_day(start: datetime) -> str:
    if start.hour < 12:
        return "this morning"
    if start.hour < 18:
        return "this afternoon"
    return "tonight"


def rain_line(periods: list[dict], window_start: datetime, window_end: datetime) -> str | None:
    """'⛈️ Bring an umbrella: thundery showers this afternoon' if rain overlaps your classes."""
    rainy = [
        p for p in periods
        if p["start"] < window_end and p["end"] > window_start and is_rainy(p["text"])
    ]
    if not rainy:
        return None
    when = " and ".join(dict.fromkeys(_part_of_day(max(p["start"], window_start)) for p in rainy))
    what = rainy[0]["text"].lower()
    emoji = "⛈️" if "thunder" in what else "🌧️"
    return f"{emoji} <b>Bring an umbrella</b>: {what} {when}"
