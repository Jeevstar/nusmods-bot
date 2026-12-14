"""Working out which lessons happen on a given day, and formatting them."""

from datetime import date, timedelta

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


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


def format_day(lessons: list[dict], day: date, sem_start: date) -> str:
    """A readable message for one day's lessons."""
    label, _ = teaching_week(day, sem_start)
    header = f"{DAYS[day.weekday()]} {day:%d %b} ({label})"
    todays = lessons_on(lessons, day, sem_start)
    if not todays:
        return f"{header}\nNo lessons 🎉"
    lines = [header]
    for lesson in todays:
        venue = f" @ {lesson['venue']}" if lesson["venue"] else ""
        lines.append(
            f"{_time(lesson['startTime'])}-{_time(lesson['endTime'])}  "
            f"{lesson['module']} {lesson['lessonType']} [{lesson['classNo']}]{venue}"
        )
    return "\n".join(lines)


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
        lines = [weekday]
        for lesson in days_lessons:
            venue = f" @ {lesson['venue']}" if lesson["venue"] else ""
            weeks = _weeks_note(lesson["weeks"])
            lines.append(
                f"{_time(lesson['startTime'])}-{_time(lesson['endTime'])}  "
                f"{lesson['module']} {lesson['lessonType']} [{lesson['classNo']}]{venue}{weeks}"
            )
        parts.append("\n".join(lines))
    return "\n\n".join(parts) if parts else "No lessons found in your timetable."


def _weeks_note(weeks: list[int] | None) -> str:
    """' (Weeks 3-13)' when a lesson doesn't run every week, otherwise ''."""
    if weeks is None or weeks == list(range(1, 14)):
        return ""
    if weeks == list(range(weeks[0], weeks[-1] + 1)):
        return f" (Weeks {weeks[0]}-{weeks[-1]})"
    return f" (Weeks {','.join(map(str, weeks))})"


def format_week(lessons: list[dict], any_day: date, sem_start: date) -> str:
    """Monday to Friday of the week containing any_day (plus weekend days with lessons)."""
    monday = any_day - timedelta(days=any_day.weekday())
    parts = []
    for offset in range(7):
        day = monday + timedelta(days=offset)
        if offset >= 5 and not lessons_on(lessons, day, sem_start):
            continue  # skip empty weekends
        parts.append(format_day(lessons, day, sem_start))
    return "\n\n".join(parts)
