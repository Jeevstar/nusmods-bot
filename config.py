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

# Singapore public holidays: no classes, so no schedule or reminders.
# From MOM's official list (mom.gov.sg, "Public holidays for 2027"). Add next year's each December.
PUBLIC_HOLIDAYS = {
    date(2027, 1, 1): "New Year's Day",
    date(2027, 2, 6): "Chinese New Year",
    date(2027, 2, 7): "Chinese New Year",
    date(2027, 2, 8): "Chinese New Year holiday",  # Monday, because 7 Feb is a Sunday
    date(2027, 3, 10): "Hari Raya Puasa",
    date(2027, 3, 26): "Good Friday",
    date(2027, 5, 1): "Labour Day",
    date(2027, 5, 17): "Hari Raya Haji",
    date(2027, 5, 20): "Vesak Day",
    date(2027, 8, 9): "National Day",
    date(2027, 10, 28): "Deepavali",
    date(2027, 12, 25): "Christmas Day",
}

# Singapore time (UTC+8, no daylight saving), so "today" means today in Singapore.
SGT = timezone(timedelta(hours=8))

# Where user timetables are saved.
DB_PATH = "nusmods_bot.db"
