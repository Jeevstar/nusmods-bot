"""/exams: one countdown list for finals (from NUSMods) and tests/midterms (added with /add),
plus reminders before them.

Hidden behind a switch until the owner turns it on (/feature exams on), planned
for Week 4. While it's off, only the owner sees it, so it can be tested live.

Finals: NUSMods gives each module's exam date (in UTC) and length. Venues aren't
in the API (NUS announces them later), so finals show without one.
Midterms/tests: profs announce them on Canvas, so users add them with /add.

Reminders (sent once each, tracked in the db's `sent` table):
  • tests: 1 week before and the night before (8pm)
  • finals: the night before (8pm)
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from html import escape

import httpx
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import CommandHandler, ContextTypes

import admin
import db
import keyboards
import nusmods
from config import SGT
from schedule import stack

log = logging.getLogger(__name__)

FLAG = "exams"
REMIND_AT = 20  # 8pm, the evening before
REMIND_UNTIL = 22  # if the bot was down at 8pm, still send until 10pm


@dataclass
class Exam:
    module: str
    title: str  # "Final", "Midterm", "Quiz 2"...
    start: datetime
    minutes: int | None  # length, if known
    venue: str
    final: bool


# ---------- The switch ----------


def enabled() -> bool:
    return db.get_flag(FLAG)


def enabled_for(chat_id: int) -> bool:
    """On for everyone, or (while hidden) just for the owner."""
    return chat_id == admin.owner_id() or enabled()


# ---------- Finals from NUSMods ----------


def final_from_module(module: dict, semester: int) -> Exam | None:
    sem = next((s for s in module.get("semesterData", []) if s.get("semester") == semester), None)
    if not sem or not sem.get("examDate"):
        return None
    start = datetime.fromisoformat(sem["examDate"].replace("Z", "+00:00")).astimezone(SGT)
    return Exam(module["moduleCode"], "Final", start, sem.get("examDuration"), "", final=True)


def module_codes(lessons: list[dict]) -> list[str]:
    return sorted({lesson["module"] for lesson in lessons})


async def get_finals(codes: list[str], semester: int) -> tuple[list[Exam], list[str]]:
    """(finals, modules with no final). Module data is cached, so this is quick after the first time."""
    sem = asyncio.Semaphore(4)
    results = {code: nusmods._cache[code] for code in codes if code in nusmods._cache}
    missing = [code for code in codes if code not in results]

    async def one(code, client):
        async with sem:
            return await nusmods.fetch_module(code, client)

    if missing:  # only go online for modules we haven't fetched since the bot started
        async with httpx.AsyncClient(timeout=15) as client:
            fetched = await asyncio.gather(*(one(c, client) for c in missing), return_exceptions=True)
        results.update(zip(missing, fetched))

    finals, none = [], []
    for code in codes:
        result = results[code]
        if isinstance(result, Exception):
            log.warning("Couldn't fetch %s for exams: %r", code, result)
            continue
        exam = final_from_module(result, semester)
        if exam:
            finals.append(exam)
        else:
            none.append(code)
    return finals, none


# ---------- Tests the user added ----------


def test_from_event(e: dict) -> Exam:
    d = date.fromisoformat(e["date"])
    hhmm = e["start"] or "0900"
    start = datetime(d.year, d.month, d.day, int(hhmm[:2]), int(hhmm[2:]), tzinfo=SGT)
    minutes = None
    if e.get("end_time"):
        end = int(e["end_time"][:2]) * 60 + int(e["end_time"][2:])
        minutes = end - (start.hour * 60 + start.minute)
    return Exam(e["module"], e["title"] or "Test", start, minutes, e.get("venue") or "", final=False)


# ---------- Formatting ----------


def countdown(start: datetime, now: datetime) -> str:
    days = (start.date() - now.date()).days
    if days == 0:
        return "<b>today</b>"
    if days == 1:
        return "<b>tomorrow</b>"
    return f"in <b>{days} days</b>"


def _length(minutes: int | None) -> str:
    if not minutes:
        return ""
    hours, mins = divmod(minutes, 60)
    if not hours:
        return f" ({mins} min)"
    return f" ({hours} h {mins} min)" if mins else f" ({hours} h)"


def format_exam(exam: Exam, now: datetime) -> str:
    emoji = "🎓" if exam.final else "🧪"
    when = f"{exam.start:%a} {exam.start.day} {exam.start:%b} · {exam.start:%H:%M}{_length(exam.minutes)}"
    venue = f" · 📍 {escape(exam.venue)}" if exam.venue else ""
    return f"{emoji} <b>{escape(exam.module)}</b> {escape(exam.title)}\n{when}{venue} · ⏳ {countdown(exam.start, now)}"


def warnings_for(exams: list[Exam]) -> list[str]:
    """Overlapping exams (a real clash) and days with 2+ exams."""
    lines = []
    by_day: dict[date, list[Exam]] = {}
    for exam in exams:
        by_day.setdefault(exam.start.date(), []).append(exam)
    for day, todays in sorted(by_day.items()):
        if len(todays) < 2:
            continue
        names = ", ".join(escape(e.module) for e in todays)
        clash = any(
            a.start < b.start + timedelta(minutes=b.minutes or 60) and b.start < a.start + timedelta(minutes=a.minutes or 60)
            for i, a in enumerate(todays) for b in todays[i + 1:]
        )
        if clash:
            lines.append(f"‼️ <b>Clash</b> on {day:%a} {day.day} {day:%b}: {names} overlap. Check with your module!")
        else:
            lines.append(f"⚠️ <b>{len(todays)} exams</b> on {day:%a} {day.day} {day:%b}: {names}")
    return lines


def exams_message(exams: list[Exam], no_final: list[str], now: datetime) -> str:
    upcoming = sorted((e for e in exams if e.start >= now - timedelta(hours=3)), key=lambda e: e.start)
    parts = ["📝 <b>Your exams</b>"]
    if upcoming:
        cards = "\n\n".join(format_exam(e, now) for e in upcoming)
        parts[0] += f"\n<blockquote>{cards}</blockquote>"
    else:
        parts.append("<i>Nothing coming up.</i>")
    if warn := warnings_for(upcoming):
        parts.append("\n".join(warn))
    if no_final:
        parts.append(f"<i>No final exam: {escape(', '.join(no_final))}</i>")
    parts.append("<i>Midterm or quiz missing? ➕ /add → 🧪 Test / Midterm</i>")
    return stack(parts)


async def week_lines(chat_id: int, semester: int, lessons: list[dict], monday: date) -> list[str]:
    """One line per final/test in the week starting `monday`, for the Sunday preview."""
    finals, _ = await get_finals(module_codes(lessons), semester)
    sunday = monday + timedelta(days=6)
    tests = [test_from_event(e) for e in db.get_events(chat_id, monday.isoformat(), sunday.isoformat()) if e["kind"] == "test"]
    week = sorted((e for e in finals + tests if monday <= e.start.date() <= sunday), key=lambda e: e.start)
    return [
        f"{'🎓' if e.final else '🧪'} <b>{escape(e.module)}</b> {escape(e.title)} · {e.start:%a} {e.start:%H:%M}"
        for e in week
    ]


# ---------- /exams ----------


async def user_exams(chat_id: int, semester: int, lessons: list[dict], now: datetime) -> tuple[list[Exam], list[str]]:
    finals, no_final = await get_finals(module_codes(lessons), semester)
    tests = [test_from_event(e) for e in db.get_events(chat_id, now.date().isoformat(), "9999-12-31") if e["kind"] == "test"]
    return finals + tests, no_final


async def exams_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    if not enabled_for(chat_id):
        await update.effective_message.reply_text("🔜 Coming soon 👀")
        return
    saved = db.get_timetable(chat_id)
    if saved is None:
        await update.effective_message.reply_text("Paste your NUSMods share link first, then /exams shows your finals.")
        return
    now = datetime.now(SGT)
    exams, no_final = await user_exams(chat_id, saved[0], saved[1], now)
    await update.effective_message.reply_text(
        exams_message(exams, no_final, now), parse_mode=ParseMode.HTML, disable_web_page_preview=True
    )


# ---------- Reminders ----------


def reminder_text(exam: Exam, now: datetime, which: str) -> str:
    if which == "week":
        head = f"🧪 <b>{escape(exam.module)} {escape(exam.title)} in 1 week</b>. Time to start revising 📖"
    else:
        what = "Final" if exam.final else escape(exam.title)
        head = f"🍀 <b>{escape(exam.module)} {what} tomorrow</b>. Sleep early, you've got this!"
    return stack([head, f"<blockquote>{format_exam(exam, now)}</blockquote>"])


async def exams_check(bot, now: datetime) -> None:
    """Every minute, but only does anything 8–10pm: night-before and week-before reminders."""
    if not REMIND_AT <= now.hour < REMIND_UNTIL:
        return
    from reminders import _send  # avoid a circular import

    tomorrow = now.date() + timedelta(days=1)
    in_a_week = now.date() + timedelta(days=7)

    for e in db.get_upcoming_tests([tomorrow.isoformat(), in_a_week.isoformat()]):
        if not enabled_for(e["chat_id"]):
            continue
        which = "eve" if e["date"] == tomorrow.isoformat() else "week"
        if db.send_once(e["chat_id"], f"test-{which}:{e['id']}"):
            await _send(bot, e["chat_id"], reminder_text(test_from_event(e), now, which), kind="exam")

    for chat_id, semester, lessons in db.all_timetables():
        if not enabled_for(chat_id):
            continue
        finals, _ = await get_finals(module_codes(lessons), semester)
        for exam in finals:
            if exam.start.date() == tomorrow and db.send_once(chat_id, f"final-eve:{exam.module}:{tomorrow}"):
                await _send(bot, chat_id, reminder_text(exam, now, "eve"), kind="exam")


# ---------- Owner switch ----------


async def feature_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/feature exams on|off (owner only)."""
    if not admin.is_owner(update):
        return
    args = [a.lower() for a in context.args]
    if len(args) != 2 or args[0] != FLAG or args[1] not in ("on", "off"):
        state = "on ✅" if enabled() else "off (only you see it) 🙈"
        await update.effective_message.reply_text(f"/exams is {state}\nUse: /feature exams on · /feature exams off")
        return
    db.set_flag(FLAG, args[1] == "on")
    await context.bot.set_my_commands(keyboards.commands(exams=args[1] == "on"))  # "/" menu shows /exams only when on
    if args[1] == "on":
        await update.effective_message.reply_text(
            "✅ <b>/exams is live for everyone.</b>\n\nAnnounce it, e.g.\n"
            "<code>/broadcast 🆕 /exams: countdown to all your finals, with clash check. "
            "Add midterms and quizzes with /add → 🧪 Test and I'll remind you a week before and the night before!</code>",
            parse_mode=ParseMode.HTML,
        )
    else:
        await update.effective_message.reply_text("🙈 /exams is hidden again (only you can use it).")


def handlers() -> list:
    return [CommandHandler("exams", exams_command), CommandHandler("feature", feature_command)]
