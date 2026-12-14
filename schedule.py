"""Working out which lessons happen on a given day, and formatting them.

Messages are Telegram HTML: <b>bold</b>, <i>italic</i>, <a href="...">links</a>.
Anything that comes from outside (venue names etc.) goes through html.escape,
so a stray "<" or "&" can't break the message.
"""

from datetime import date, timedelta
from html import escape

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
    if week is None:
        return []
    weekday = DAYS[day.weekday()]
    todays = [
        lesson
        for lesson in lessons
        if lesson["day"] == weekday and (lesson["weeks"] is None or week in lesson["weeks"])
    ]
    return sorted(todays, key=lambda lesson: lesson["startTime"])


def _time(hhmm: str) -> str:
    return f"{hhmm[:2]}:{hhmm[2:]}"


def _venue(venue: str) -> str:
    """The venue as a link to its NUSMods page (map and other classes there)."""
    if not venue:
        return ""
    return f'📍 <a href="https://nusmods.com/venues/{escape(venue)}">{escape(venue)}</a>'


def format_lesson(lesson: dict, weeks_note: bool = False) -> str:
    """Two lines per lesson, e.g.

    <b>09:00–12:00</b>  🧪 <b>CG2111A</b> Lab [04]
          📍 E4A-04-08
    """
    emoji, name = LESSON_STYLE.get(lesson["lessonType"], ("📘", lesson["lessonType"]))
    first = (
        f"<b>{_time(lesson['startTime'])}–{_time(lesson['endTime'])}</b>  "
        f"{emoji} <b>{escape(lesson['module'])}</b> {escape(name)} [{escape(lesson['classNo'])}]"
    )
    details = [part for part in (_venue(lesson["venue"]),) if part]
    if weeks_note and (note := _weeks_note(lesson["weeks"])):
        details.append(f"<i>{note}</i>")
    if details:
        return first + "\n      " + " · ".join(details)
    return first


def _weeks_note(weeks: list[int] | None) -> str:
    """'Weeks 3-13' when a lesson doesn't run every week, otherwise ''."""
    if weeks is None or weeks == list(range(1, 14)):
        return ""
    if weeks == list(range(weeks[0], weeks[-1] + 1)):
        return f"Weeks {weeks[0]}-{weeks[-1]}"
    if all(w % 2 == 1 for w in weeks) and len(weeks) >= 4:
        return f"Odd weeks ({','.join(map(str, weeks))})"
    if all(w % 2 == 0 for w in weeks) and len(weeks) >= 4:
        return f"Even weeks ({','.join(map(str, weeks))})"
    return f"Weeks {','.join(map(str, weeks))}"


def day_header(day: date, sem_start: date) -> str:
    label, _ = teaching_week(day, sem_start)
    return f"📅 <b>{DAYS[day.weekday()]}, {day.day} {day:%b}</b> · {label}"


def _empty_day_text(day: date, sem_start: date) -> str:
    label, week = teaching_week(day, sem_start)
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


def format_day(lessons: list[dict], day: date, sem_start: date) -> str:
    """A readable message for one day's lessons."""
    todays = lessons_on(lessons, day, sem_start)
    if not todays:
        return f"{day_header(day, sem_start)}\n\n{_empty_day_text(day, sem_start)}"
    body = "\n\n".join(format_lesson(lesson) for lesson in todays)
    return f"{day_header(day, sem_start)}\n\n{body}"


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
        body = "\n".join(format_lesson(lesson, weeks_note=True) for lesson in days_lessons)
        parts.append(f"<b>{weekday}</b>\n{body}")
    return "\n\n".join(parts) if parts else "No lessons found in your timetable."


def week_monday(any_day: date) -> date:
    return any_day - timedelta(days=any_day.weekday())


def format_week(lessons: list[dict], any_day: date, sem_start: date) -> str:
    """Monday to Friday of the week containing any_day (plus weekend days with lessons)."""
    monday = week_monday(any_day)
    friday = monday + timedelta(days=4)
    label, _ = teaching_week(monday, sem_start)
    header = f"🗓️ <b>{label}</b> · {monday.day} {monday:%b} – {friday.day} {friday:%b}"

    parts = [header]
    for offset in range(7):
        day = monday + timedelta(days=offset)
        days_lessons = lessons_on(lessons, day, sem_start)
        if offset >= 5 and not days_lessons:
            continue  # skip empty weekends
        title = f"<b>{DAYS[day.weekday()][:3]} {day.day} {day:%b}</b>"
        if days_lessons:
            parts.append(title + "\n" + "\n".join(format_lesson(lesson) for lesson in days_lessons))
        else:
            parts.append(f"{title}\n<i>No classes</i>")
    return "\n\n".join(parts)
