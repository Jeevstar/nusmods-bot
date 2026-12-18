"""Working out which lessons happen on a given day, and formatting them.

Messages are Telegram HTML: <b>bold</b>, <i>italic</i>, <a href="...">links</a>.
Anything that comes from outside (venue names etc.) goes through html.escape,
so a stray "<" or "&" can't break the message.
"""

from datetime import date, datetime, timedelta
from html import escape
from urllib.parse import quote

from config import PUBLIC_HOLIDAYS

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# An emoji and a shorter name for each lesson type, so messages are easy to scan.
LESSON_STYLE = {
    "Lecture": ("🎓", "Lecture"),
    "Packaged Lecture": ("🎓", "Lecture"),
    "Design Lecture": ("🎓", "Design Lecture"),
    "Tutorial": ("✏️", "Tutorial"),
    "Tutorial Type 2": ("✏️", "Tutorial 2"),
    "Tutorial Type 3": ("✏️", "Tutorial 3"),
    "Packaged Tutorial": ("✏️", "Tutorial"),
    "Laboratory": ("🧪", "Lab"),
    "Packaged Laboratory": ("🧪", "Lab"),
    "Sectional Teaching": ("👥", "Sectional"),
    "Recitation": ("💬", "Recitation"),
    "Seminar-Style Module Class": ("💬", "Seminar"),
    "Workshop": ("🛠️", "Workshop"),
    "Extra class": ("⭐", "Extra class"),
}


def teaching_week(day: date, sem_start: date) -> tuple[str, int | None]:
    """Return (label, teaching week number) for a date.

    An NUS semester is: Weeks 1-6, Recess Week, Weeks 7-13, Reading Week, then exams.
    The number is None when there are no normal lessons (recess, reading, exams...).
    """
    days_in = (day - sem_start).days
    if days_in < 0:
        return "Before the semester", None

    calendar_week = days_in // 7 + 1  # 1, 2, 3... counting recess as a week
    if calendar_week <= 6:
        return f"Week {calendar_week}", calendar_week
    if calendar_week == 7:
        return "Recess Week", None
    if calendar_week <= 14:
        week = calendar_week - 1  # recess doesn't count, so calendar week 8 is Week 7
        return f"Week {week}", week
    if calendar_week == 15:
        return "Reading Week", None
    return "Exams / after the semester", None


def lessons_on(lessons: list[dict], day: date, sem_start: date) -> list[dict]:
    """The lessons that actually happen on this date, earliest first."""
    _, week = teaching_week(day, sem_start)
    if week is None or day in PUBLIC_HOLIDAYS:
        return []
    weekday = DAYS[day.weekday()]
    todays = [
        lesson
        for lesson in lessons
        if lesson["day"] == weekday and (lesson["weeks"] is None or week in lesson["weeks"])
    ]
    return sorted(todays, key=lambda lesson: lesson["startTime"])


def lesson_key(lesson: dict) -> str:
    """Identifies a regular class, e.g. 'CS1231|Tutorial|1600' (used to cancel one)."""
    return f"{lesson['module']}|{lesson['lessonType']}|{lesson['startTime']}"


def day_lessons(lessons: list[dict], day_events: list[dict], day: date, sem_start: date) -> list[dict]:
    """The day's regular lessons plus the user's own changes:
    extra classes are added, and cancelled classes are marked cancelled."""
    iso = day.isoformat()
    cancelled = {e["lesson_key"] for e in day_events if e["kind"] == "cancel" and e["date"] == iso}
    result = [
        dict(lesson, cancelled=True) if lesson_key(lesson) in cancelled else lesson
        for lesson in lessons_on(lessons, day, sem_start)
    ]
    for e in day_events:
        if e["kind"] == "class" and e["date"] == iso:
            result.append(
                {
                    "module": e["module"],
                    "lessonType": "Extra class",
                    "classNo": "",
                    "day": DAYS[day.weekday()],
                    "startTime": e["start"],
                    "endTime": e["end_time"],
                    "venue": e["venue"],
                    "weeks": None,
                    "extra": True,
                }
            )
    return sorted(result, key=lambda lesson: lesson["startTime"])


def active(lessons: list[dict]) -> list[dict]:
    """Leave out cancelled classes."""
    return [lesson for lesson in lessons if not lesson.get("cancelled")]


def deadlines_on(day_events: list[dict], day: date) -> list[dict]:
    iso = day.isoformat()
    return sorted(
        (e for e in day_events if e["kind"] == "deadline" and e["date"] == iso),
        key=lambda e: e["start"] or "2359",
    )


def format_deadlines(deadlines: list[dict]) -> str:
    """📝 Due card, e.g.  📝 CS1231 PS3 / Due 23:59"""
    items = [
        f"📝 <b>{escape(d['module'])}</b> {escape(d['title'])}\nDue <b>{_time(d['start'] or '2359')}</b>"
        for d in deadlines
    ]
    return "<blockquote>" + "\n\n".join(items) + "</blockquote>"


def tests_on(day_events: list[dict], day: date) -> list[dict]:
    iso = day.isoformat()
    return sorted((e for e in day_events if e["kind"] == "test" and e["date"] == iso), key=lambda e: e["start"] or "")


def format_tests(tests: list[dict]) -> str:
    """🧪 card, e.g.  🧪 CS1231S Midterm / 10:00 · 📍 MPSH1"""
    items = []
    for t in tests:
        venue = f"  ·  {_venue(t['venue'])}" if t.get("venue") else ""
        items.append(f"🧪 <b>{escape(t['module'])}</b> {escape(t['title'])}\n<b>{_time(t['start'] or '0900')}</b>{venue}")
    return "<blockquote>" + "\n\n".join(items) + "</blockquote>"


def _time(hhmm: str) -> str:
    return f"{hhmm[:2]}:{hhmm[2:]}"


def is_online(venue: str) -> bool:
    """NUSMods marks online classes with venues like 'E-Learn_A'."""
    return venue.lower().replace("-", "").startswith("elearn")


def _venue(venue: str) -> str:
    """The venue as a link to its NUSMods page (map and other classes there)."""
    if not venue:
        return ""
    if is_online(venue):
        return "💻 Online"
    return f'📍 <a href="https://nusmods.com/venues/{quote(venue)}">{escape(venue)}</a>'


def format_lesson(lesson: dict, weeks_note: bool = False) -> str:
    """A lesson in two (or three) short lines, e.g.

    🧪 <b>CG2111A</b> Lab
    <b>09:00 – 12:00</b>  ·  📍 E4A-04-08
    <i>Odd weeks</i>          ← only with weeks_note, and only if it doesn't run every week
    """
    emoji, name = LESSON_STYLE.get(lesson["lessonType"], ("📘", lesson["lessonType"]))
    title = f"<b>{escape(lesson['module'])}</b> {escape(name)}"
    when = f"<b>{_time(lesson['startTime'])} – {_time(lesson['endTime'])}</b>"
    if lesson.get("cancelled"):
        # Crossed out, without the venue link (you're not going there).
        return f"❌ <s>{title}</s>\n<s>{when}</s>  ·  <i>Cancelled</i>"
    lines = [f"{emoji} {title}"]
    if lesson["venue"]:
        when += f"  ·  {_venue(lesson['venue'])}"
    lines.append(when)
    if weeks_note and (note := _weeks_note(lesson["weeks"])):
        lines.append(f"<i>{note}</i>")
    return "\n".join(lines)


def stack(parts: list[str]) -> str:
    """Join message sections with a blank line between them.

    Telegram swallows the first line break right after a quote box (</blockquote>),
    so after a card we need one extra "\\n" to get the same visible gap.
    """
    out = ""
    for part in parts:
        if out:
            out += "\n\n\n" if out.endswith("</blockquote>") else "\n\n"
        out += part
    return out


def card(lessons: list[dict], weeks_note: bool = False) -> str:
    """Lessons inside a Telegram quote block, which shows as a tinted box with
    a coloured bar down the side. One card per day keeps days visually apart."""
    body = "\n\n".join(format_lesson(lesson, weeks_note) for lesson in lessons)
    return f"<blockquote>{body}</blockquote>"


def _weeks_note(weeks: list[int] | None) -> str:
    """A short note when a lesson doesn't run every week, otherwise ''."""
    if weeks is None or weeks == list(range(1, 14)):
        return ""
    if weeks == list(range(weeks[0], weeks[-1] + 1)):
        if weeks[-1] == 13:
            return f"From Week {weeks[0]}"
        return f"Weeks {weeks[0]}–{weeks[-1]}"
    if len(weeks) >= 4 and all(w % 2 == 1 for w in weeks):
        return "Odd weeks"
    if len(weeks) >= 4 and all(w % 2 == 0 for w in weeks):
        return "Even weeks"
    return "Weeks " + ", ".join(map(str, weeks))


def day_header(day: date, sem_start: date) -> str:
    label, _ = teaching_week(day, sem_start)
    return f"📅 <b>{DAYS[day.weekday()]}, {day.day} {day:%b}</b>  ·  {label}"


def _empty_day_text(day: date, sem_start: date) -> str:
    label, week = teaching_week(day, sem_start)
    if day in PUBLIC_HOLIDAYS:
        return f"🎉 <i>{PUBLIC_HOLIDAYS[day]}! Public holiday, no classes.</i>"
    if label == "Before the semester":
        return f"<i>The semester hasn't started yet. Week 1 begins {sem_start:%a} {sem_start.day} {sem_start:%b}.</i>"
    if label == "Recess Week":
        return "🏖️ <i>Recess Week. No classes!</i>"
    if label == "Reading Week":
        return "📚 <i>Reading Week. No classes, good luck studying!</i>"
    if week is None:
        return "📝 <i>Exam period. No classes.</i>"
    if day.weekday() >= 5:
        return "😴 <i>Weekend. No classes.</i>"
    return "🌴 <i>No classes. Enjoy the free day!</i>"


def format_day(lessons: list[dict], day: date, sem_start: date, day_events: list[dict] = ()) -> str:
    """A readable message for one day: classes (with the user's changes) and deadlines."""
    todays = day_lessons(lessons, list(day_events), day, sem_start)
    deadlines = deadlines_on(list(day_events), day)
    if todays:
        parts = [f"{day_header(day, sem_start)}\n{card(todays)}"]
    else:
        parts = [day_header(day, sem_start), _empty_day_text(day, sem_start)]
    if tests := tests_on(list(day_events), day):
        parts.append(f"🧪 <b>Test today</b>\n{format_tests(tests)}")
    if deadlines:
        parts.append(f"📝 <b>Due today</b>\n{format_deadlines(deadlines)}")
    return stack(parts)


def summary_line(lessons_today: list[dict]) -> str:
    """'You have 3 classes today, first at 09:00.'"""
    count = len(lessons_today)
    first = _time(lessons_today[0]["startTime"])
    classes = "class" if count == 1 else "classes"
    return f"You have <b>{count} {classes}</b> today, first at <b>{first}</b>."


def format_timetable(lessons: list[dict]) -> str:
    """Every lesson grouped by weekday, ignoring week numbers.

    Used before the semester starts, when there's no "this week" to show yet.
    """
    parts = []
    for weekday in DAYS:
        days_lessons = sorted(
            (lesson for lesson in lessons if lesson["day"] == weekday),
            key=lambda lesson: lesson["startTime"],
        )
        if not days_lessons:
            continue
        parts.append(f"<b>{weekday.upper()}</b>\n{card(days_lessons, weeks_note=True)}")
    return stack(parts) if parts else "No lessons found in your timetable."


def find_now_and_next(
    lessons: list[dict], events: list[dict], now: datetime, sem_start: date, days_ahead: int = 150
) -> tuple[tuple[date, dict] | None, tuple[date, dict] | None]:
    """(class happening right now, next class to start), each as (date, lesson) or None.

    Looks up to `days_ahead` days ahead (far enough to reach Week 1 from the holidays),
    counting extra classes and skipping cancelled ones and holidays.
    """
    current = upcoming = None
    for offset in range(days_ahead):
        day = now.date() + timedelta(days=offset)
        for lesson in active(day_lessons(lessons, events, day, sem_start)):
            start = datetime(day.year, day.month, day.day, int(lesson["startTime"][:2]),
                             int(lesson["startTime"][2:]), tzinfo=now.tzinfo)
            end = datetime(day.year, day.month, day.day, int(lesson["endTime"][:2]),
                           int(lesson["endTime"][2:]), tzinfo=now.tzinfo)
            if end <= now:
                continue  # already over
            if start <= now:
                current = current or (day, lesson)
                continue
            return current, (day, lesson)
    return current, upcoming


def _until(start: datetime, now: datetime) -> str:
    """'in 47 min', 'today at 14:00 · in 2 h 5 min', 'tomorrow at 09:00', 'Mon 18 Jan at 09:00 · in 5 days'."""
    minutes = -(-int((start - now).total_seconds()) // 60)  # round up: 46.5 min → "47 min"
    at = f"{start:%H:%M}"
    if minutes < 60:
        return f"in <b>{minutes} min</b>"
    if start.date() == now.date():
        hours, mins = divmod(minutes, 60)
        return f"today at <b>{at}</b> · in {hours} h {mins} min" if mins else f"today at <b>{at}</b> · in {hours} h"
    days = (start.date() - now.date()).days
    if days == 1:
        return f"tomorrow at <b>{at}</b>"
    return f"{start:%a} {start.day} {start:%b} at <b>{at}</b> · in {days} days"


def format_now_and_next(current, upcoming, now: datetime) -> str:
    parts = []
    if current:
        _, lesson = current
        parts.append(f"🟢 <b>Now</b> · until {_time(lesson['endTime'])}\n{card([lesson])}")
    if upcoming:
        day, lesson = upcoming
        start = datetime(day.year, day.month, day.day, int(lesson["startTime"][:2]),
                         int(lesson["startTime"][2:]), tzinfo=now.tzinfo)
        parts.append(f"⏭ <b>Next class</b> {_until(start, now)}\n{card([lesson])}")
    if not parts:
        return "🎉 No more classes coming up. Enjoy!"
    return stack(parts)


def week_monday(any_day: date) -> date:
    return any_day - timedelta(days=any_day.weekday())


def format_week(lessons: list[dict], any_day: date, sem_start: date, week_events: list[dict] = ()) -> str:
    """Monday to Friday of the week containing any_day (plus weekend days with anything on)."""
    monday = week_monday(any_day)
    friday = monday + timedelta(days=4)
    label, _ = teaching_week(monday, sem_start)
    header = f"🗓️ <b>{label}</b>  ·  {monday.day} {monday:%b} – {friday.day} {friday:%b}"

    week_events = list(week_events)
    parts = [header]
    for offset in range(7):
        day = monday + timedelta(days=offset)
        days_lessons = day_lessons(lessons, week_events, day, sem_start)
        deadlines = deadlines_on(week_events, day)
        tests = tests_on(week_events, day)
        if offset >= 5 and not days_lessons and not deadlines and not tests:
            continue  # skip empty weekends
        section = f"<b>{DAYS[day.weekday()].upper()}</b>  ·  {day.day} {day:%b}\n"
        if days_lessons:
            section += card(days_lessons)
        elif day in PUBLIC_HOLIDAYS:
            section += f"<i>🎉 {PUBLIC_HOLIDAYS[day]}, no classes</i>"
        else:
            section += "<i>🌴 No classes</i>"
        # a card just before? Telegram eats one "\n" after </blockquote>
        for extra in (format_tests(tests) if tests else "", format_deadlines(deadlines) if deadlines else ""):
            if extra:
                section += ("\n\n" if section.endswith("</blockquote>") else "\n") + extra
        parts.append(section)
    return stack(parts)
