from datetime import date, datetime

from config import SGT
import reminders
from schedule import format_day, format_week, lessons_on

SEM = date(2027, 1, 11)
GOOD_FRIDAY = date(2027, 3, 26)  # Week 10
LAB = {"module": "CG2111A", "lessonType": "Laboratory", "classNo": "01", "day": "Friday",
       "startTime": "1000", "endTime": "1200", "venue": "E4-03-07", "weeks": None}


def test_no_lessons_on_public_holiday():
    assert lessons_on([LAB], GOOD_FRIDAY, SEM) == []
    assert lessons_on([LAB], date(2027, 3, 19), SEM)  # the Friday before is normal


def test_day_view_says_holiday():
    text = format_day([LAB], GOOD_FRIDAY, SEM)
    assert "Good Friday" in text and "no classes" in text and "CG2111A" not in text


def test_week_view_says_holiday():
    assert "🎉 Good Friday, no classes" in format_week([LAB], GOOD_FRIDAY, SEM)


def test_no_nudge_on_holiday():
    now = datetime(2027, 3, 26, 9, 50, tzinfo=SGT)
    assert reminders.due_nudge([LAB], now, SEM, 15, None) is None


def test_extra_class_on_holiday_still_shows():
    extra = {"kind": "class", "module": "CG2111A", "title": "", "date": "2027-03-26", "start": "1400",
             "end_time": "1600", "venue": "", "lesson_key": None}
    assert "Extra class" in format_day([LAB], GOOD_FRIDAY, SEM, [extra])
