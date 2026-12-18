"""Nightly check: did NUSMods change anyone's classes (room, day, time, weeks)?

Venues often change in the first weeks of a semester, and people end up walking
to the old room. Every night this re-downloads each module (once, even if many
users take it), rebuilds every user's lessons from the classes they picked,
and if anything changed: saves the new version and tells the user exactly what.
"""

import asyncio
import logging
from html import escape

import httpx
from telegram.ext import ContextTypes

import admin
import db
import nusmods

log = logging.getLogger(__name__)

_DAY_SHORT = {"Monday": "Mon", "Tuesday": "Tue", "Wednesday": "Wed", "Thursday": "Thu",
              "Friday": "Fri", "Saturday": "Sat", "Sunday": "Sun"}


def _key(lesson: dict) -> tuple[str, str, str]:
    """One class the user picked, e.g. ('CS1231', 'Tutorial', '04'). It may meet more than once a week."""
    return lesson["module"], lesson["lessonType"], lesson["classNo"]


def _slot(lesson: dict) -> tuple:
    return (lesson["day"], lesson["startTime"], lesson["endTime"], lesson["venue"], lesson["weeks"])


def _when(lesson: dict) -> str:
    s, e = lesson["startTime"], lesson["endTime"]
    return f"{_DAY_SHORT.get(lesson['day'], lesson['day'])} {s[:2]}:{s[2:]}–{e[:2]}:{e[2:]}"


def _group(lessons: list[dict]) -> dict[tuple, list[dict]]:
    groups: dict[tuple, list[dict]] = {}
    for lesson in lessons:
        groups.setdefault(_key(lesson), []).append(lesson)
    for slots in groups.values():
        slots.sort(key=lambda l: (list(_DAY_SHORT).index(l["day"]) if l["day"] in _DAY_SHORT else 9, l["startTime"]))
    return groups


def refresh_lessons(old: list[dict], modules: dict[str, dict | Exception], semester: int) -> tuple[list[dict], list[str]]:
    """Rebuild a user's lessons from fresh NUSMods data.

    Returns (new lessons, human-readable changes). A module that couldn't be
    downloaded, or a class that disappeared from NUSMods, keeps its old lessons
    (and a missing class is reported) instead of silently vanishing.
    """
    new: list[dict] = []
    changes: list[str] = []
    for (code, lesson_type, class_no), old_slots in _group(old).items():
        module = modules.get(code)
        if not isinstance(module, dict):
            new.extend(old_slots)  # NUSMods down or module gone: keep what we had
            continue
        fresh = nusmods.pick_lessons(module, semester, {lesson_type: class_no})
        if not fresh:
            # Keep the old lessons, flagged so we only tell the user once (not every night).
            if not any(l.get("missing") for l in old_slots):
                changes.append(
                    f"⚠️ <b>{escape(code)}</b> {escape(lesson_type)} {escape(class_no)} isn't on NUSMods anymore. "
                    "Paste your updated NUSMods link to fix it."
                )
            new.extend(dict(l, missing=True) for l in old_slots)
            continue
        new.extend(fresh)
        changes.extend(_describe(code, lesson_type, old_slots, _group(fresh)[(code, lesson_type, class_no)]))
    return new, changes


def _describe(code: str, lesson_type: str, old: list[dict], new: list[dict]) -> list[str]:
    """What changed for one class, in words."""
    if [_slot(l) for l in old] == [_slot(l) for l in new]:
        return []
    name = f"<b>{escape(code)}</b> {escape(lesson_type)}"
    if len(old) != len(new):
        now = ", ".join(_when(l) for l in new)
        return [f"🕒 {name}: timing changed, now <b>{now}</b>"]
    lines = []
    for before, after in zip(old, new):
        if (before["day"], before["startTime"], before["endTime"]) != (after["day"], after["startTime"], after["endTime"]):
            lines.append(f"🕒 {name}: <s>{_when(before)}</s> → <b>{_when(after)}</b>")
        if before["venue"] != after["venue"]:
            old_venue = escape(before["venue"] or "no venue")
            new_venue = escape(after["venue"] or "no venue")
            lines.append(f"📍 {name} ({_when(after)}): <s>{old_venue}</s> → <b>{new_venue}</b>")
        if before["weeks"] != after["weeks"]:
            lines.append(f"📆 {name} ({_when(after)}): the weeks it runs changed")
    return lines


def change_message(changes: list[str]) -> str:
    return (
        "🔔 <b>NUSMods updated your timetable</b>\n\n"
        + "\n".join(changes)
        + "\n\n<i>Your schedule and reminders already use the new details.</i>"
    )


async def fetch_all(codes: set[str]) -> dict[str, dict | Exception]:
    """Download each module once, a few at a time, skipping the cache."""
    limit = asyncio.Semaphore(4)  # be polite to the free NUSMods API

    async with httpx.AsyncClient(timeout=20) as client:
        async def one(code: str):
            async with limit:
                return await nusmods.fetch_module(code, client, fresh=True)

        results = await asyncio.gather(*(one(c) for c in codes), return_exceptions=True)
    return dict(zip(codes, results))


def looks_like_a_glitch(changed_modules: int, total_modules: int) -> bool:
    """True if so many modules changed in one night that the NUSMods data is probably broken.

    Counted by module, not by user: a whole cohort takes the same mods, so one real
    lecture room change can rightly alert almost everyone. A real update changes a
    few modules; a data glitch changes most of them at once.
    """
    return changed_modules >= 5 and changed_modules > total_modules * 0.3


def changed_modules(old: list[dict], new: list[dict]) -> set[str]:
    """Modules whose lessons differ between two versions of a timetable."""
    def by_module(lessons):
        out: dict[str, list] = {}
        for lesson in lessons:
            out.setdefault(lesson["module"], []).append(sorted((k, str(v)) for k, v in lesson.items()))
        return {code: sorted(rows) for code, rows in out.items()}

    before, after = by_module(old), by_module(new)
    return {code for code in before.keys() | after.keys() if before.get(code) != after.get(code)}


async def check_all(bot) -> int:
    """Check every user; returns how many had changes."""
    from reminders import _send  # avoid a circular import

    users = db.all_timetables()
    codes = {lesson["module"] for _, _, lessons in users for lesson in lessons}
    if not codes:
        return 0
    modules = await fetch_all(codes)
    failed = [c for c, m in modules.items() if not isinstance(m, dict)]
    if failed:
        log.warning("Change check couldn't fetch %d modules: %s", len(failed), ", ".join(sorted(failed)[:10]))

    to_tell = []
    modules_changed: set[str] = set()
    for chat_id, semester, lessons in users:
        new_lessons, changes = refresh_lessons(lessons, modules, semester)
        if changes:
            to_tell.append((chat_id, new_lessons, changes))
            modules_changed |= changed_modules(lessons, new_lessons)
    if looks_like_a_glitch(len(modules_changed), len(codes)):
        # Probably a NUSMods data hiccup: hold everything and let the owner look.
        await admin.alert(
            bot, f"Change check held: {len(modules_changed)} of {len(codes)} modules changed at once "
            f"({len(to_tell)} users). Probably a NUSMods glitch, so nothing was saved or sent. "
            "It checks again tomorrow night."
        )
        return 0

    for chat_id, new_lessons, changes in to_tell:
        db.update_lessons(chat_id, new_lessons)
        # Sent around 3am, so silently: it's there in the morning without waking anyone.
        await _send(bot, chat_id, change_message(changes), kind="change", disable_notification=True)
    changed = len(to_tell)
    log.info("Change check done: %d users, %d modules, %d with changes", len(users), len(codes), changed)
    return changed


async def nightly_check(context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        await check_all(context.bot)
    except Exception as error:
        log.exception("Change check failed")
        await admin.alert(context.bot, f"Change check failed: {error!r}")
