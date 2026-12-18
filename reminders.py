"""Reminders: the daily morning message, a nudge just before each class,
and reminders before deadlines the user added."""

import asyncio
import logging
from datetime import date, datetime, timedelta

from telegram.error import Forbidden, RetryAfter
from telegram.ext import ContextTypes

import admin
import db
import events
import exams
import venues
import weather
import weekly
from config import SEMESTER_START, SGT
from events import parse_time  # noqa: F401  (bot.py uses reminders.parse_time for /notify)
from keyboards import day_buttons
from schedule import (
    active, card, day_lessons, deadlines_on, format_day, format_deadlines, lessons_on, stack, summary_line, tests_on,
)
from html import escape

log = logging.getLogger(__name__)

# If the bot was offline at someone's time, still send it if we're back within this long.
CATCH_UP = timedelta(hours=2)


def is_due(now: datetime, notify_time: str, last_notified: str | None) -> bool:
    """Should this user get today's message right now?

    Yes if their time has passed, it's less than CATCH_UP since then,
    and we haven't already done today's check for them.
    """
    if last_notified == now.date().isoformat():
        return False
    hours, minutes = map(int, notify_time.split(":"))
    scheduled = now.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    return scheduled <= now < scheduled + CATCH_UP


def test_countdown(tests: list[dict], day: date) -> str | None:
    """'⏳ CS1231S Midterm in 3 days · MA1521 Quiz tomorrow' for tests in the next 7 days (not today)."""
    parts = []
    for t in sorted(tests, key=lambda t: (t["date"], t["start"] or "")):
        days = (date.fromisoformat(t["date"]) - day).days
        if 1 <= days <= 7:
            when = "tomorrow" if days == 1 else f"in {days} days"
            parts.append(f"<b>{escape(t['module'])} {escape(t['title'])}</b> {when}")
    return "⏳ " + " · ".join(parts) if parts else None


def morning_text(
    lessons: list[dict],
    day: date,
    sem_start: date,
    day_events: list[dict] = (),
    rain: str | None = None,
    countdown: str | None = None,
) -> str:
    """The morning message itself. Used by the real 8am job, /notify test and the demo."""
    day_events = list(day_events)
    todays = active(day_lessons(lessons, day_events, day, sem_start))
    deadlines = deadlines_on(day_events, day)
    greeting = "☀️ <b>Good morning!</b>"
    if todays:
        greeting += " " + summary_line(todays)
    if deadlines:
        greeting += f" 📝 {len(deadlines)} due today."
    if tests := tests_on(day_events, day):
        greeting += f" 🧪 {escape(tests[0]['module'])} {escape(tests[0]['title'])} today, good luck! 🍀"
    if rain:
        greeting += "\n\n" + rain
    if countdown:
        greeting += ("\n" if rain else "\n\n") + countdown
    return greeting + "\n\n" + format_day(lessons, day, sem_start, day_events)


def class_window(todays: list[dict], day: date, tz) -> tuple[datetime, datetime]:
    """From the first class's start to the last class's end (when rain would matter)."""
    start = min(l["startTime"] for l in todays)
    end = max(l["endTime"] for l in todays)
    at = lambda hhmm: datetime(day.year, day.month, day.day, int(hhmm[:2]), int(hhmm[2:]), tzinfo=tz)  # noqa: E731
    return at(start), at(end)


def next_class_day(lessons: list[dict], from_day: date, sem_start: date) -> date | None:
    """The first day on or after from_day (and the semester start) that has classes."""
    day = max(from_day, sem_start)
    for _ in range(120):  # a semester is about 17 weeks
        if lessons_on(lessons, day, sem_start):
            return day
        day += timedelta(days=1)
    return None


async def every_minute(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs every minute: morning messages, before-class nudges, deadline reminders."""
    now = datetime.now(SGT)
    admin.last_tick = now  # for the owner's /status
    # Run each separately, so a bug in one never stops the others.
    for check in (morning_check, nudge_check, deadline_check, weekly.weekly_check, exams.exams_check):
        try:
            await check(context.bot, now)
        except Exception as error:
            log.exception("%s failed", check.__name__)
            await admin.alert(context.bot, f"{check.__name__} failed: {error!r}")
    # Last: "I'm alive" ping. If the bot or the whole server dies, these stop and you get an email.
    await admin.ping_health(now)


async def nightly_backup(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs at 4am: copy the database to backups/, keeping the last 7 days.
    On Sundays, also DM the owner a copy, so there's always one off the server."""
    try:
        now = datetime.now(SGT)
        if now.weekday() == 6:
            await admin.send_backup(context.bot)
        else:
            path = await asyncio.to_thread(db.backup, "backups", now.strftime("%Y-%m-%d"))
            log.info("Database backed up to %s", path)
    except Exception as error:
        log.exception("Backup failed")
        await admin.alert(context.bot, f"Backup failed: {error!r}")


async def _send(bot, chat_id: int, text: str, kind: str = "other", **options) -> None:
    """Send a reminder. If the user blocked the bot, turn their reminders off.

    kind ('morning', 'nudge', 'deadline', 'weekly', 'exam', 'change') is counted for /status.
    """
    try:
        try:
            await bot.send_message(
                chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True, **options
            )
        except RetryAfter as error:
            # Telegram says "slow down" (too many messages at once): wait as told, try once more.
            await asyncio.sleep(error.retry_after)
            await bot.send_message(
                chat_id=chat_id, text=text, parse_mode="HTML", disable_web_page_preview=True, **options
            )
        db.bump(f"sent:{kind}")
    except Forbidden:
        log.info("Chat %s blocked the bot; turning off their reminders", chat_id)
        db.set_notify(chat_id, enabled=False)
        db.set_nudge_minutes(chat_id, 0)
    except Exception:
        # One user's problem shouldn't stop everyone else's message.
        log.exception("Couldn't send a reminder to chat %s", chat_id)


# ---------- Morning message ----------

EARLIEST_MORNING = 6 * 60  # never message before 06:00


def send_time(notify_time: str, todays: list[dict]) -> str:
    """When today's morning message should go out.

    Normally the user's chosen time. But a message at 08:00 is useless for an 08:00
    class, so if the first class starts less than an hour after their time, it comes
    an hour before that class instead (never before 06:00).
    """
    if not todays:
        return notify_time
    first = min(lesson["startTime"] for lesson in todays)
    hour_before = max(int(first[:2]) * 60 + int(first[2:]) - 60, EARLIEST_MORNING)
    return min(notify_time, f"{hour_before // 60:02d}:{hour_before % 60:02d}")


async def morning_check(bot, now: datetime) -> None:
    """Send the morning message to everyone whose time has come.

    "now" is passed in so tests can pretend it's any time.
    """
    today = now.date()
    for user in db.get_users_to_notify():
        if user.last_notified == today.isoformat():
            continue  # already done today
        sem_start = SEMESTER_START.get(user.semester)
        if sem_start is None:
            continue
        todays_events = db.get_events(user.chat_id, today.isoformat())
        has_classes = active(day_lessons(user.lessons, todays_events, today, sem_start))
        if not is_due(now, send_time(user.notify_time, has_classes), user.last_notified):
            continue

        # Mark it done first, so a crash or error never causes a repeat message.
        db.mark_notified(user.chat_id, today.isoformat())

        if not has_classes and not deadlines_on(todays_events, today) and not tests_on(todays_events, today):
            continue  # nothing on today (weekend, recess, before the semester...): stay quiet

        rain = None
        if has_classes:  # only worth it if they're going out
            rain = weather.rain_line(await weather.get_periods(), *class_window(has_classes, today, now.tzinfo))
        countdown = None
        if exams.enabled_for(user.chat_id):  # part of /exams, hidden until it's switched on
            week_ahead = db.get_events(user.chat_id, today.isoformat(), (today + timedelta(days=7)).isoformat())
            countdown = test_countdown([e for e in week_ahead if e["kind"] == "test"], today)
        text = morning_text(user.lessons, today, sem_start, todays_events, rain, countdown)
        await _send(bot, user.chat_id, text, kind="morning", reply_markup=day_buttons(today))


# ---------- Before-class nudge ----------


def due_nudge(
    lessons: list[dict],
    now: datetime,
    sem_start: date,
    minutes: int,
    last_nudge: str | None,
    day_events: list[dict] = (),
) -> tuple[str, list[dict]] | None:
    """Is a class starting within the next `minutes` that we haven't nudged about yet?

    Returns (class start like '2027-01-11T09:00', the lessons starting then), or None.
    Lessons starting at the same time (a clash) come back together, for one message.
    Extra classes count; cancelled ones don't.
    """
    todays = active(day_lessons(lessons, list(day_events), now.date(), sem_start))
    for start in sorted({lesson["startTime"] for lesson in todays}):
        key = f"{now.date().isoformat()}T{start[:2]}:{start[2:]}"
        if last_nudge is not None and key <= last_nudge:
            continue  # already nudged about this one (or a later one)
        start_at = now.replace(hour=int(start[:2]), minute=int(start[2:]), second=0, microsecond=0)
        if start_at - timedelta(minutes=minutes) <= now < start_at:
            return key, [lesson for lesson in todays if lesson["startTime"] == start]
    return None


def nudge_text(starting: list[dict], now: datetime, previous: dict | None = None) -> str:
    """The reminder. `previous` is the class just before (for the far-venue warning)."""
    start = starting[0]["startTime"]
    start_at = now.replace(hour=int(start[:2]), minute=int(start[2:]), second=0, microsecond=0)
    minutes_left = max(1, round((start_at - now).total_seconds() / 60))
    header = f"⏰ <b>In {minutes_left} min</b>"
    if len(starting) > 1:
        header += f" · {len(starting)} classes at the same time"
    parts = [header + "\n" + card(starting)]
    if warning := venues.far_warning(previous, starting[0]):
        parts.append(warning)
    return stack(parts)


async def nudge_check(bot, now: datetime) -> None:
    """Nudge everyone who has a class starting soon."""
    for user in db.get_users_to_nudge():
        sem_start = SEMESTER_START.get(user.semester)
        if sem_start is None:
            continue
        todays_events = db.get_events(user.chat_id, now.date().isoformat())
        due = due_nudge(user.lessons, now, sem_start, user.nudge_minutes, user.last_nudge, todays_events)
        if due is None:
            continue
        key, starting = due
        db.mark_nudged(user.chat_id, key)  # mark first: never send twice
        todays = active(day_lessons(user.lessons, todays_events, now.date(), sem_start))
        previous = venues.previous_class(todays, starting[0])
        await _send(
            bot, user.chat_id, nudge_text(starting, now, previous), kind="nudge", reply_markup=venues.map_buttons(starting)
        )


# ---------- Deadline reminders ----------


def deadline_text(deadline: dict, now: datetime) -> str:
    due = events.due_at(deadline, now.tzinfo)
    when = "today" if due.date() == now.date() else f"{due:%a} {due.day} {due:%b}"
    return f"📝 <b>Due in {events.time_left(due, now)}</b>  ·  {when}\n" + format_deadlines([deadline])


async def deadline_check(bot, now: datetime) -> None:
    """Remind people 24 hours and 2 hours before each deadline they added."""
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    for deadline in db.get_pending_deadlines(since_date=yesterday):
        which = events.deadline_reminder_due(deadline, now)
        if which is None:
            continue
        db.mark_deadline_reminded(deadline["id"], which)
        if which == "2h":
            db.mark_deadline_reminded(deadline["id"], "24h")  # too late for the 24h one now
        await _send(bot, deadline["chat_id"], deadline_text(deadline, now), kind="deadline")
