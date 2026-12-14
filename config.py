"""Settings that change each semester. Update these before each new semester."""

from datetime import date, timedelta, timezone

# Which NUSMods data to use.
ACAD_YEAR = "2026-2027"

# Monday of Week 1 for each semester (1 = Sem 1, 2 = Sem 2).
# Check these against the official NUS academic calendar.
SEMESTER_START = {
    1: date(2026, 8, 10),
    2: date(2027, 1, 11),
}

# Singapore time (UTC+8, no daylight saving), so "today" means today in Singapore.
SGT = timezone(timedelta(hours=8))

# Where user timetables are saved.
DB_PATH = "nusmods_bot.db"
