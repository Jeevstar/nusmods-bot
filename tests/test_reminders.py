import asyncio
from datetime import date, datetime

import pytest
from telegram.error import Forbidden

import config
import db
import reminders
from config import SGT


@pytest.mark.parametrize(
    "text, expected",
    [
        ("07:30", "07:30"),
        ("7:30", "07:30"),
        ("0730", "07:30"),
        ("730", "07:30"),
        ("7.30", "07:30"),
        ("23:59", "23:59"),
        ("24:00", None),
        ("07:60", None),
        ("morning", None),
        ("7", None),
    ],
)
def test_parse_time(text, expected):
    assert reminders.parse_time(text) == expected


def sg(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=SGT)


def test_is_due():
    assert not reminders.is_due(sg(2027, 1, 11, 7, 59), "08:00", None)  # too early
    assert reminders.is_due(sg(2027, 1, 11, 8, 0), "08:00", None)  # right on time
    assert reminders.is_due(sg(2027, 1, 11, 9, 30), "08:00", None)  # catching up after downtime
    assert not reminders.is_due(sg(2027, 1, 11, 10, 0), "08:00", None)  # too late, skip today
    assert not reminders.is_due(sg(2027, 1, 11, 8, 5), "08:00", "2027-01-11")  # already done
    assert reminders.is_due(sg(2027, 1, 12, 8, 0), "08:00", "2027-01-11")  # new day


class FakeBot:
    """Pretends to be Telegram: records messages instead of sending them."""

    def __init__(self, blocked=()):
        self.sent = []
        self.blocked = set(blocked)

    async def send_message(self, chat_id, text, **options):
        if chat_id in self.blocked:
            raise Forbidden("bot was blocked by the user")
        self.sent.append((chat_id, text))


MONDAY_LECTURE = {
    "module": "MA1521", "lessonType": "Lecture", "classNo": "1", "day": "Monday",
    "startTime": "0800", "endTime": "1000", "venue": "LT27", "weeks": None,
}


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setitem(reminders.SEMESTER_START, 2, date(2027, 1, 11))


def test_sends_once_on_a_day_with_classes(temp_db):
    db.save_timetable(1, 2, [MONDAY_LECTURE])
    bot = FakeBot()

    asyncio.run(reminders.morning_check(bot, sg(2027, 1, 11, 8, 0)))  # Monday, Week 1
    asyncio.run(reminders.morning_check(bot, sg(2027, 1, 11, 8, 1)))  # a minute later

    assert len(bot.sent) == 1
    chat_id, text = bot.sent[0]
    assert chat_id == 1
    assert "Good morning" in text and "<b>MA1521</b> Lecture" in text
    assert "<b>1 class</b> today, first at <b>08:00</b>" in text


def test_quiet_on_days_without_classes(temp_db):
    db.save_timetable(1, 2, [MONDAY_LECTURE])
    bot = FakeBot()
    asyncio.run(reminders.morning_check(bot, sg(2027, 1, 12, 8, 0)))  # Tuesday
    asyncio.run(reminders.morning_check(bot, sg(2027, 1, 4, 8, 0)))  # Monday before the semester
    asyncio.run(reminders.morning_check(bot, sg(2027, 2, 22, 8, 0)))  # Monday of Recess Week
    assert bot.sent == []


def test_respects_off_and_custom_time(temp_db):
    db.save_timetable(1, 2, [MONDAY_LECTURE])
    db.save_timetable(2, 2, [MONDAY_LECTURE])
    db.set_notify(1, enabled=False)
    db.set_notify(2, time="07:00")
    bot = FakeBot()

    asyncio.run(reminders.morning_check(bot, sg(2027, 1, 11, 7, 0)))

    assert [chat_id for chat_id, _ in bot.sent] == [2]


def test_next_class_day():
    sem_start = date(2027, 1, 11)
    lessons = [MONDAY_LECTURE]
    assert reminders.next_class_day(lessons, date(2026, 12, 14), sem_start) == date(2027, 1, 11)  # before sem
    assert reminders.next_class_day(lessons, date(2027, 1, 12), sem_start) == date(2027, 1, 18)  # next Monday
    assert reminders.next_class_day(lessons, date(2027, 2, 16), sem_start) == date(2027, 3, 1)  # skips recess
    assert reminders.next_class_day([], date(2027, 1, 11), sem_start) is None


LAB_AT_9 = {
    "module": "CG2111A", "lessonType": "Laboratory", "classNo": "04", "day": "Monday",
    "startTime": "0900", "endTime": "1200", "venue": "E4A-04-08", "weeks": None,
}
TUT_AT_9 = dict(LAB_AT_9, module="CS1231", lessonType="Tutorial", classNo="04", venue="COM3-02-60")
SEM = date(2027, 1, 11)


def test_due_nudge_window():
    lessons = [MONDAY_LECTURE, LAB_AT_9]  # 08:00 and 09:00 on Monday
    assert reminders.due_nudge(lessons, sg(2027, 1, 11, 7, 44), SEM, 15, None) is None  # too early
    key, starting = reminders.due_nudge(lessons, sg(2027, 1, 11, 7, 45), SEM, 15, None)
    assert key == "2027-01-11T08:00" and starting == [MONDAY_LECTURE]
    # Already nudged for 08:00, so at 08:50 the 09:00 lab is next.
    key, starting = reminders.due_nudge(lessons, sg(2027, 1, 11, 8, 50), SEM, 15, "2027-01-11T08:00")
    assert key == "2027-01-11T09:00" and starting == [LAB_AT_9]
    # Once a class has started, it's too late to nudge.
    assert reminders.due_nudge([LAB_AT_9], sg(2027, 1, 11, 9, 0), SEM, 15, None) is None


def test_due_nudge_respects_weeks_and_custom_minutes():
    week3_only = dict(LAB_AT_9, weeks=[3, 4, 5])
    assert reminders.due_nudge([week3_only], sg(2027, 1, 11, 8, 50), SEM, 15, None) is None  # Week 1
    assert reminders.due_nudge([LAB_AT_9], sg(2027, 1, 11, 8, 50), SEM, 5, None) is None  # 5-min setting
    assert reminders.due_nudge([LAB_AT_9], sg(2027, 1, 11, 8, 55), SEM, 5, None) is not None


def test_nudge_text_combines_clashes():
    text = reminders.nudge_text([LAB_AT_9, TUT_AT_9], sg(2027, 1, 11, 8, 45))
    assert text.startswith("⏰ <b>In 15 min</b> · 2 classes at the same time")
    assert "CG2111A" in text and "CS1231" in text


def test_nudge_check_sends_once_per_class(temp_db):
    db.save_timetable(1, 2, [MONDAY_LECTURE, LAB_AT_9])
    bot = FakeBot()
    for minute in range(40, 60):  # every minute from 07:40 to 07:59
        asyncio.run(reminders.nudge_check(bot, sg(2027, 1, 11, 7, minute)))
    for minute in range(40, 60):  # and 08:40 to 08:59
        asyncio.run(reminders.nudge_check(bot, sg(2027, 1, 11, 8, minute)))

    assert len(bot.sent) == 2
    assert "In 15 min" in bot.sent[0][1] and "MA1521" in bot.sent[0][1]
    assert "CG2111A" in bot.sent[1][1]


def test_nudge_off_and_custom_minutes(temp_db):
    db.save_timetable(1, 2, [LAB_AT_9])
    db.save_timetable(2, 2, [LAB_AT_9])
    db.set_nudge_minutes(1, 0)
    db.set_nudge_minutes(2, 30)
    bot = FakeBot()
    asyncio.run(reminders.nudge_check(bot, sg(2027, 1, 11, 8, 30)))
    assert [chat_id for chat_id, _ in bot.sent] == [2]
    assert "In 30 min" in bot.sent[0][1]


def test_blocked_user_gets_turned_off_and_others_still_get_theirs(temp_db):
    db.save_timetable(1, 2, [MONDAY_LECTURE])
    db.save_timetable(2, 2, [MONDAY_LECTURE])
    bot = FakeBot(blocked={1})

    asyncio.run(reminders.morning_check(bot, sg(2027, 1, 11, 8, 0)))

    assert [chat_id for chat_id, _ in bot.sent] == [2]
    assert db.get_notify_settings(1) == (False, "08:00")
    assert db.get_nudge_minutes(1) == 0  # all reminders off for them
