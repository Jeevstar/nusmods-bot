"""Talking to the NUSMods API and reading NUSMods share links."""

import asyncio
import re
from urllib.parse import parse_qsl, urlparse

import httpx

from config import ACAD_YEAR

API_BASE = "https://api.nusmods.com/v2"

# Share links use short names for lesson types; the API uses full names.
LESSON_TYPES = {
    "LEC": "Lecture",
    "TUT": "Tutorial",
    "TUT2": "Tutorial Type 2",
    "TUT3": "Tutorial Type 3",
    "LAB": "Laboratory",
    "REC": "Recitation",
    "SEC": "Sectional Teaching",
    "SEM": "Seminar-Style Module Class",
    "DLEC": "Design Lecture",
    "PLAB": "Packaged Laboratory",
    "PLEC": "Packaged Lecture",
    "PTUT": "Packaged Tutorial",
    "WS": "Workshop",
}

# The "sem-2" part of a share link, mapped to the semester number the API uses.
SEMESTERS = {"sem-1": 1, "sem-2": 2, "st-i": 3, "st-ii": 4}

# Module codes look like CS1010, MA1521, GEA1000, CS1010S, ACC1701X.
MODULE_CODE = re.compile(r"^[A-Z]{2,4}\d{4}[A-Z]{0,2}$")


class ModuleNotFound(Exception):
    """The module code doesn't exist in this academic year."""


class BadShareLink(ValueError):
    """The text isn't a NUSMods timetable share link we can read."""


# Module data barely changes during a semester, so keep it in memory after the
# first fetch instead of asking the API again every time.
_cache: dict[str, dict] = {}


async def fetch_module(code: str, client: httpx.AsyncClient | None = None, fresh: bool = False) -> dict:
    """Get one module's full data (title, credits, timetable...) from NUSMods.

    fresh=True skips the cache, to catch changes (used by the nightly change check).
    """
    code = code.strip().upper()
    if code in _cache and not fresh:
        return _cache[code]

    url = f"{API_BASE}/{ACAD_YEAR}/modules/{code}.json"
    if client is None:
        async with httpx.AsyncClient(timeout=15) as own_client:
            response = await own_client.get(url)
    else:
        response = await client.get(url)

    if response.status_code == 404:
        raise ModuleNotFound(code)
    response.raise_for_status()  # any other error (e.g. NUSMods down) is raised

    data = response.json()
    _cache[code] = data
    return data


SHORT_LINK_HOST = "shorten.nusmods.com"  # e.g. https://shorten.nusmods.com?shortUrl=fgnyxr


async def resolve_short_link(link: str, client: httpx.AsyncClient | None = None) -> str:
    """NUSMods' 'shorten link' button gives a short link that redirects to the real
    share link. Return the real one (or the link unchanged if it isn't a short link)."""
    if urlparse(link.strip()).netloc.lower() != SHORT_LINK_HOST:
        return link
    try:
        if client is None:
            async with httpx.AsyncClient(timeout=10) as own_client:
                response = await own_client.get(link.strip(), follow_redirects=False)
        else:
            response = await client.get(link.strip(), follow_redirects=False)
    except httpx.HTTPError as error:
        raise BadShareLink("I couldn't open that short link. Try again, or send the full link.") from error
    target = response.headers.get("location", "")
    if not target.startswith("https://nusmods.com/"):
        raise BadShareLink("That short link didn't lead to a timetable. Try sending the full link.")
    return target


def parse_share_link(link: str) -> tuple[int, dict[str, dict[str, str]]]:
    """Read a share link into (semester, {module: {lesson type: class number}}).

    Format reference: deserializeTimetable() in NUSMods' source,
    website/src/utils/timetables/shareLinks.ts ("V1" format).

    Example link:
      https://nusmods.com/timetable/sem-2/share?CS1010=TUT:01,SEC:1&MA1521=LEC:1
    gives:
      (2, {"CS1010": {"Tutorial": "01", "Sectional Teaching": "1"},
           "MA1521": {"Lecture": "1"}})
    """
    parsed = urlparse(link.strip())
    if "nusmods.com" not in parsed.netloc:
        raise BadShareLink("That isn't a nusmods.com link.")

    # The path looks like /timetable/sem-2/share
    parts = parsed.path.strip("/").split("/")
    if len(parts) < 2 or parts[0] != "timetable" or parts[1] not in SEMESTERS:
        raise BadShareLink("I couldn't find the semester in that link.")
    semester = SEMESTERS[parts[1]]
    if len(parts) < 3 or parts[2] != "share" or not parsed.query:
        # Copied from the browser's address bar: it doesn't contain the classes.
        raise BadShareLink(
            "That's the link to the NUSMods page, not your share link (it doesn't have your classes in it)."
        )

    params = parse_qsl(parsed.query, keep_blank_values=True)
    # Modules the user hid on NUSMods shouldn't show up in their schedule.
    hidden = {
        code.upper()
        for key, value in params
        if key == "hidden"
        for code in value.split(",")
    }

    modules: dict[str, dict[str, str]] = {}
    for key, value in params:
        code = key.upper()
        if not MODULE_CODE.match(code) or code in hidden:
            continue  # skip settings like hidden=... and hidden modules
        if "(" in value:
            # Teaching-assistant format, e.g. LEC:(5);LAB:(0). Students don't use it,
            # so we don't support it yet.
            continue
        chosen: dict[str, str] = {}
        for item in value.split(","):
            if ":" not in item:
                continue
            short_type, class_no = item.split(":", 1)
            lesson_type = LESSON_TYPES.get(short_type.upper())
            if lesson_type:
                chosen[lesson_type] = class_no
        modules[code] = chosen

    if not modules:
        raise BadShareLink("That link has no modules in it.")
    return semester, modules


def pick_lessons(module: dict, semester: int, chosen: dict[str, str]) -> list[dict]:
    """From a module's full timetable, keep only the classes the user is in."""
    sem_data = next((s for s in module.get("semesterData", []) if s["semester"] == semester), None)
    if sem_data is None:
        return []

    picked = []
    for lesson in sem_data.get("timetable", []):
        if chosen.get(lesson["lessonType"]) == lesson["classNo"]:
            picked.append(
                {
                    "module": module["moduleCode"],
                    "lessonType": lesson["lessonType"],
                    "classNo": lesson["classNo"],
                    "day": lesson["day"],
                    "startTime": lesson["startTime"],
                    "endTime": lesson["endTime"],
                    "venue": lesson.get("venue", ""),
                    # Usually a list of week numbers like [1, 2, ..., 13].
                    # A few modules use a date range instead; we treat those as every week.
                    "weeks": lesson["weeks"] if isinstance(lesson.get("weeks"), list) else None,
                }
            )
    return picked


async def build_timetable(link: str) -> tuple[int, list[dict], list[str], list[str]]:
    """Turn a share link into the user's actual lessons.

    Returns (semester, lessons, codes that weren't found, codes with no classes).
    "No classes" catches modules without lessons (e.g. project or online-only mods)
    and any lesson type we couldn't read, so nothing goes missing silently.
    """
    async with httpx.AsyncClient(timeout=15) as client:
        link = await resolve_short_link(link, client)
        semester, modules = parse_share_link(link)
        # Fetch all modules at the same time instead of one after another.
        results = await asyncio.gather(
            *(fetch_module(code, client) for code in modules),
            return_exceptions=True,
        )

    lessons: list[dict] = []
    not_found: list[str] = []
    no_classes: list[str] = []
    for code, result in zip(modules, results):
        if isinstance(result, ModuleNotFound):
            not_found.append(code)
        elif isinstance(result, Exception):
            raise result  # network trouble: let the bot report it
        else:
            picked = pick_lessons(result, semester, modules[code])
            if not picked:
                no_classes.append(code)
            lessons.extend(picked)
    return semester, lessons, not_found, no_classes
