"""Reminders: the daily morning message, and a nudge just before each class."""

import logging
from datetime import date, datetime, timedelta

from telegram.error import Forbidden
from telegram.ext import ContextTypes

import db
from config import SEMESTER_START, SGT
from keyboards import day_buttons
from schedule import format_day, format_lesson, lessons_on, summary_line

log = logging.getLogger(__name__)

# If the bot was offline at someone's time, still send it if we're back within this long.
CATCH_UP = timedelta(hours=2)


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


def morning_text(lessons: list[dict], day: date, sem_start: date) -> str:
    """The morning message itself. Used by the real 8am job and by /notify test."""
    todays = lessons_on(lessons, day, sem_start)
    greeting = "☀️ <b>Good morning!</b>"
    if todays:
        greeting += " " + summary_line(todays)
    return greeting + "\n\n" + format_day(lessons, day, sem_start)


def next_class_day(lessons: list[dict], from_day: date, sem_start: date) -> date | None:
    """The first day on or after from_day (and the semester start) that has classes."""
    day = max(from_day, sem_start)
    for _ in range(120):  # a semester is about 17 weeks
        if lessons_on(lessons, day, sem_start):
            return day
        day += timedelta(days=1)
    return None


async def every_minute(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs every minute: morning messages, then before-class nudges."""
    now = datetime.now(SGT)
    # Run each separately, so a bug in one never stops the other.
    for check in (morning_check, nudge_check):
        try:
            await check(context.bot, now)
        except Exception:
            log.exception("%s failed", check.__name__)


def due_nudge(
    lessons: list[dict], now: datetime, sem_start: date, minutes: int, last_nudge: str | None
) -> tuple[str, list[dict]] | None:
    """Is a class starting within the next `minutes` that we haven't nudged about yet?

    Returns (class start like '2027-01-11T09:00', the lessons starting then), or None.
    Lessons starting at the same time (a clash) come back together, for one message.
    """
    todays = lessons_on(lessons, now.date(), sem_start)
    for start in sorted({lesson["startTime"] for lesson in todays}):
        key = f"{now.date().isoformat()}T{start[:2]}:{start[2:]}"
        if last_nudge is not None and key <= last_nudge:
            continue  # already nudged about this one (or a later one)
        start_at = now.replace(hour=int(start[:2]), minute=int(start[2:]), second=0, microsecond=0)
        if start_at - timedelta(minutes=minutes) <= now < start_at:
            return key, [lesson for lesson in todays if lesson["startTime"] == start]
    return None


def nudge_text(starting: list[dict], now: datetime) -> str:
    start = starting[0]["startTime"]
    start_at = now.replace(hour=int(start[:2]), minute=int(start[2:]), second=0, microsecond=0)
    minutes_left = max(1, round((start_at - now).total_seconds() / 60))
    header = f"⏰ <b>In {minutes_left} min</b>"
    if len(starting) > 1:
        header += f" · {len(starting)} classes at the same time"
    return header + "\n\n" + "\n\n".join(format_lesson(lesson) for lesson in starting)


async def nudge_check(bot, now: datetime) -> None:
    """Nudge everyone who has a class starting soon."""
    for user in db.get_users_to_nudge():
        sem_start = SEMESTER_START.get(user.semester)
        if sem_start is None:
            continue
        due = due_nudge(user.lessons, now, sem_start, user.nudge_minutes, user.last_nudge)
        if due is None:
            continue
        key, starting = due
        db.mark_nudged(user.chat_id, key)  # mark first: never send twice
        try:
            await bot.send_message(
                chat_id=user.chat_id,
                text=nudge_text(starting, now),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Forbidden:
            log.info("Chat %s blocked the bot; turning off their reminders", user.chat_id)
            db.set_notify(user.chat_id, enabled=False)
            db.set_nudge_minutes(user.chat_id, 0)
        except Exception:
            log.exception("Couldn't send nudge to chat %s", user.chat_id)


async def morning_check(bot, now: datetime) -> None:
    """The actual work, with "now" passed in so tests can pretend it's any time."""
    today = now.date()

    for user in db.get_users_to_notify():
        if not is_due(now, user.notify_time, user.last_notified):
            continue

        # Mark it done first, so a crash or error never causes a repeat message.
        db.mark_notified(user.chat_id, today.isoformat())

        sem_start = SEMESTER_START.get(user.semester)
        if sem_start is None:
            continue
        if not lessons_on(user.lessons, today, sem_start):
            continue  # no classes today (weekend, recess, before the semester...): stay quiet

        text = morning_text(user.lessons, today, sem_start)
        try:
            await bot.send_message(
                chat_id=user.chat_id,
                text=text,
                parse_mode="HTML",
                disable_web_page_preview=True,
                reply_markup=day_buttons(today),
            )
        except Forbidden:
            # The user blocked the bot. Stop trying to message them.
            log.info("Chat %s blocked the bot; turning off their reminders", user.chat_id)
            db.set_notify(user.chat_id, enabled=False)
            db.set_nudge_minutes(user.chat_id, 0)
        except Exception:
            # One user's problem shouldn't stop everyone else's message.
            log.exception("Couldn't send morning message to chat %s", user.chat_id)
