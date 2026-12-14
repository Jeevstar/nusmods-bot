import asyncio
from datetime import date, datetime

import pytest

import config
import db
import events
import reminders
from config import SGT
from schedule import day_lessons, format_day, format_week

TODAY = date(2027, 1, 13)  # a Wednesday
SEM = date(2027, 1, 11)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("today", date(2027, 1, 13)),
        ("tmr", date(2027, 1, 14)),
        ("tomorrow", date(2027, 1, 14)),
        ("wed", date(2027, 1, 13)),  # today counts
        ("fri", date(2027, 1, 15)),
        ("Thurs", date(2027, 1, 14)),
        ("monday", date(2027, 1, 18)),
        ("20 jan", date(2027, 1, 20)),
        ("Jan 20", date(2027, 1, 20)),
        ("20/1", date(2027, 1, 20)),
        ("20/01/2027", date(2027, 1, 20)),
        ("2027-02-03", date(2027, 2, 3)),
        ("5 jan", date(2028, 1, 5)),  # already passed this year → next year
        ("31 feb", None),
        ("someday", None),
    ],
)
def test_parse_date(text, expected):
    assert events.parse_date(text, TODAY) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("14:00-16:00", ("1400", "1600")),
        ("1400 - 1600", ("1400", "1600")),
        ("14-16", ("1400", "1600")),
        ("2pm-4pm", ("1400", "1600")),
        ("10am to 12pm", ("1000", "1200")),
        ("16:00-14:00", None),  # ends before it starts
        ("afternoon", None),
    ],
)
def test_parse_time_range(text, expected):
    assert events.parse_time_range(text) == expected


@pytest.mark.parametrize("text, expected", [("23:59", "2359"), ("5pm", "1700"), ("9", "0900"), ("25:00", None)])
def test_parse_single_time(text, expected):
    assert events.parse_single_time(text) == expected


TUT = {"module": "CS1231", "lessonType": "Tutorial", "classNo": "04", "day": "Wednesday",
       "startTime": "1600", "endTime": "1800", "venue": "COM3-02-60", "weeks": None}
EXTRA = {"kind": "class", "module": "MA1508E", "title": "", "date": "2027-01-13", "start": "1000",
         "end_time": "1200", "venue": "LT7A", "lesson_key": None}
CANCEL = {"kind": "cancel", "module": "CS1231", "title": "Tutorial", "date": "2027-01-13", "start": "1600",
          "end_time": None, "venue": "", "lesson_key": "CS1231|Tutorial|1600"}
DEADLINE = {"id": 1, "chat_id": 1, "kind": "deadline", "module": "CS1231", "title": "PS3", "date": "2027-01-13",
            "start": "2359", "end_time": None, "venue": "", "lesson_key": None, "reminded_24h": 0, "reminded_2h": 0}


def test_day_lessons_adds_extra_and_marks_cancelled():
    result = day_lessons([TUT], [EXTRA, CANCEL], TODAY, SEM)
    assert [(l["module"], l.get("extra", False), l.get("cancelled", False)) for l in result] == [
        ("MA1508E", True, False),  # 10:00 extra class first
        ("CS1231", False, True),  # 16:00 tutorial, cancelled
    ]


def test_events_only_apply_to_their_own_date():
    other_day = dict(CANCEL, date="2027-01-20")
    assert not day_lessons([TUT], [other_day], TODAY, SEM)[0].get("cancelled")


def test_format_day_shows_extra_cancelled_and_deadline():
    text = format_day([TUT], TODAY, SEM, [EXTRA, CANCEL, DEADLINE])
    assert "⭐ <b>MA1508E</b> Extra class" in text
    assert "❌ <s><b>CS1231</b> Tutorial</s>" in text and "Cancelled" in text
    assert "📝 <b>Due today</b>" in text and "<b>CS1231</b> PS3" in text and "23:59" in text


def test_extra_class_shows_even_in_recess_week():
    recess_extra = dict(EXTRA, date="2027-02-24")
    assert "MA1508E" in format_day([TUT], date(2027, 2, 24), SEM, [recess_extra])


def test_format_week_includes_events():
    text = format_week([TUT], TODAY, SEM, [EXTRA, DEADLINE])
    assert "Extra class" in text and "PS3" in text


def test_nudges_skip_cancelled_and_include_extra():
    now = datetime(2027, 1, 13, 15, 50, tzinfo=SGT)
    assert reminders.due_nudge([TUT], now, SEM, 15, None, [CANCEL]) is None
    key, starting = reminders.due_nudge([TUT], datetime(2027, 1, 13, 9, 45, tzinfo=SGT), SEM, 15, None, [EXTRA])
    assert key == "2027-01-13T10:00" and starting[0]["module"] == "MA1508E"


def sg(h, m, day=13):
    return datetime(2027, 1, day, h, m, tzinfo=SGT)


def test_deadline_reminder_timing():
    d = dict(DEADLINE, date="2027-01-14")  # due Thu 23:59
    assert events.deadline_reminder_due(d, sg(23, 58, 12)) is None  # more than 24h away
    assert events.deadline_reminder_due(d, sg(0, 0, 14)) == "24h"
    assert events.deadline_reminder_due(dict(d, reminded_24h=1), sg(21, 59, 14)) == "2h"
    assert events.deadline_reminder_due(d, datetime(2027, 1, 15, 0, 0, tzinfo=SGT)) is None  # past due
    # Added only an hour before: just the 2h reminder.
    assert events.deadline_reminder_due(d, sg(23, 0, 14)) == "2h"


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **options):
        self.sent.append((chat_id, text))


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setitem(reminders.SEMESTER_START, 2, SEM)


def test_deadline_check_sends_24h_then_2h_once_each(temp_db):
    db.save_timetable(1, 2, [])
    db.add_event(1, "deadline", "CS1231", "2027-01-14", title="PS3", start="2359")
    bot = FakeBot()
    for moment in (sg(0, 0, 14), sg(0, 1, 14), sg(22, 0, 14), sg(22, 1, 14), sg(23, 30, 14)):
        asyncio.run(reminders.deadline_check(bot, moment))
    assert len(bot.sent) == 2
    assert "Due in 1 day" in bot.sent[0][1] or "Due in 24 h" in bot.sent[0][1]
    assert "Due in 2 h" in bot.sent[1][1] and "PS3" in bot.sent[1][1]


def test_morning_message_sent_for_deadline_only_day(temp_db):
    db.save_timetable(1, 2, [])  # no classes at all
    db.add_event(1, "deadline", "CS1231", "2027-01-13", title="PS3", start="2359")
    bot = FakeBot()
    asyncio.run(reminders.morning_check(bot, sg(8, 0)))
    assert len(bot.sent) == 1 and "1 due today" in bot.sent[0][1]


def test_db_events_are_private_and_cleared(temp_db):
    event_id = db.add_event(1, "deadline", "CS1231", "2027-01-13", title="PS3", start="2359")
    assert db.delete_event(2, event_id) is False  # someone else can't delete it
    assert len(db.get_events(1, "2027-01-13")) == 1
    db.save_timetable(1, 2, [])
    db.delete_user(1)  # /clear removes events too
    assert db.get_events(1, "2027-01-13") == []
