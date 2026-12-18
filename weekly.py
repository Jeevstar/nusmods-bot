"""The Sunday night preview: "🗓️ Week 5 ahead: 14 classes, 2 deadlines..."

Sent at 8pm every Sunday to everyone with it turned on (/weekly), but only when
next week has something in it (classes, deadlines, or a break worth announcing).
"""

from datetime import date, datetime, timedelta
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

import db
import exams
from config import PUBLIC_HOLIDAYS, SEMESTER_START
from schedule import DAYS, active, is_online, day_lessons, deadlines_on, teaching_week

SEND_AT = "20:00"


def _date(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def _hhmm(hhmm: str) -> str:
    return f"{hhmm[:2]}:{hhmm[2:]}"


def preview_text(
    lessons: list[dict], monday: date, sem_start: date, week_events: list[dict] = (), exam_lines: list[str] = ()
) -> str | None:
    """The preview for the week starting `monday`, or None if there's nothing worth sending.

    exam_lines: finals and tests that week, already formatted (see exams.week_lines).
    """
    week_events = list(week_events)
    exam_block = ("\n\n<b>📝 Exams this week</b>\n<blockquote>" + "\n".join(exam_lines) + "</blockquote>") if exam_lines else ""
    days = [monday + timedelta(days=i) for i in range(7)]
    friday = days[4]
    label, week = teaching_week(monday, sem_start)

    deadlines = [d for day in days for d in deadlines_on(week_events, day)]
    deadline_lines = [
        f"📝 <b>{escape(d['module'])}</b> {escape(d['title'])} · {_date(date.fromisoformat(d['date']))} "
        f"{_hhmm(d['start'] or '2359')}"
        for d in deadlines
    ]
    due_block = ("\n\n<b>Due this week</b>\n<blockquote>" + "\n".join(deadline_lines) + "</blockquote>") if deadlines else ""
    due_block = exam_block + due_block  # exams first: they matter most

    # Weeks without normal classes: only announce the ones people care about.
    if week is None:
        if label == "Recess Week":
            return "🏖️ <b>Recess Week ahead!</b> No classes next week. Enjoy the break 😎" + due_block
        if label == "Reading Week":
            return "📚 <b>Reading Week ahead.</b> No classes next week. Good luck studying 💪" + due_block
        if exam_lines:
            return f"📝 <b>Exam week ahead</b>  ·  {monday.day} {monday:%b} – {friday.day} {friday:%b}. You've got this 💪" + due_block
        if deadlines:  # e.g. before the semester, but the user added something
            return f"🗓️ <b>Next week</b>  ·  {monday.day} {monday:%b} – {friday.day} {friday:%b}" + due_block
        return None

    per_day = {day: active(day_lessons(lessons, week_events, day, sem_start)) for day in days}
    total = sum(len(v) for v in per_day.values())
    if total == 0 and not deadlines and not exam_lines:
        return None

    if monday == sem_start:
        header = f"🚀 <b>Week 1 starts tomorrow!</b>  ·  {monday.day} {monday:%b} – {friday.day} {friday:%b}"
    else:
        header = f"🗓️ <b>{label} ahead</b>  ·  {monday.day} {monday:%b} – {friday.day} {friday:%b}"

    lines = [header, ""]
    if total:
        busiest = max(days, key=lambda d: len(per_day[d]))
        classes = "class" if total == 1 else "classes"
        line = f"📚 <b>{total} {classes}</b>"
        if len(per_day[busiest]) >= 2:
            line += f" · busiest day <b>{DAYS[busiest.weekday()][:3]}</b> ({len(per_day[busiest])})"
        lines.append(line)

    for day in days:
        if day in PUBLIC_HOLIDAYS and day.weekday() < 5:
            lines.append(f"🎉 <b>{_date(day)}</b>: {PUBLIC_HOLIDAYS[day]}, no classes")

    extras = sum(1 for e in week_events if e["kind"] == "class")
    cancels = sum(1 for e in week_events if e["kind"] == "cancel")
    if extras:
        lines.append(f"⭐ {extras} extra {'class' if extras == 1 else 'classes'} you added")
    if cancels:
        lines.append(f"🚫 {cancels} cancelled {'class' if cancels == 1 else 'classes'}")

    first_day = next((d for d in days if per_day[d]), None)
    if first_day is not None:
        first = per_day[first_day][0]
        venue = first.get("venue") or ""
        where = " · online" if is_online(venue) else (f" @ {escape(venue)}" if venue else "")
        lines.append(
            f"☀️ First up: <b>{DAYS[first_day.weekday()][:3]} {_hhmm(first['startTime'])}</b> "
            f"{escape(first['module'])} {escape(first['lessonType'])}{where}"
        )

    return "\n".join(lines) + due_block


def next_monday(today: date) -> date:
    """The coming Monday (tomorrow, if today is Sunday)."""
    return today + timedelta(days=7 - today.weekday())


def week_button(monday: date) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🗓️ See the full week", callback_data=f"week:{monday.isoformat()}")]]
    )


async def user_preview(chat_id: int, semester: int, lessons: list[dict], monday: date) -> str | None:
    sem_start = SEMESTER_START.get(semester)
    if sem_start is None:
        return None
    sunday = monday + timedelta(days=6)
    week_events = db.get_events(chat_id, monday.isoformat(), sunday.isoformat())
    exam_lines = await exams.week_lines(chat_id, semester, lessons, monday) if exams.enabled_for(chat_id) else []
    return preview_text(lessons, monday, sem_start, week_events, exam_lines)


async def weekly_check(bot, now: datetime) -> None:
    """Every minute: on Sunday evening, send each user their preview once."""
    # Imported here to avoid a circular import (reminders imports this module).
    from reminders import _send, is_due

    if now.weekday() != 6:
        return
    monday = now.date() + timedelta(days=1)
    for user in db.get_users_for_weekly():
        if not is_due(now, SEND_AT, user.last_weekly):
            continue
        db.mark_weekly(user.chat_id, now.date().isoformat())  # mark first: never send twice
        text = await user_preview(user.chat_id, user.semester, user.lessons, monday)
        if text:
            await _send(bot, user.chat_id, text, kind="weekly", reply_markup=week_button(monday))
