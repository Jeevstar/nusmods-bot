import asyncio
from datetime import date, datetime

import pytest

import changes
import config
import db
import reminders
import weekly
from config import SGT

SEM = date(2027, 1, 11)


def lesson(module="CS1231", lesson_type="Tutorial", class_no="04", day="Wednesday",
           start="1600", end="1800", venue="COM3-02-60", weeks=None):
    return {"module": module, "lessonType": lesson_type, "classNo": class_no, "day": day,
            "startTime": start, "endTime": end, "venue": venue, "weeks": weeks}


LESSONS = [
    lesson(),
    lesson("MA1508E", "Lecture", "1", "Monday", "1000", "1200", "LT27"),
    lesson("MA1508E", "Lecture", "1", "Thursday", "1000", "1200", "LT27"),
]


# ---------- Sunday preview ----------

def test_week_one_preview():
    text = weekly.preview_text(LESSONS, SEM, SEM)
    assert "Week 1 starts tomorrow" in text
    assert "3 classes" in text
    assert "First up: <b>Mon 10:00</b> MA1508E Lecture @ LT27" in text


def test_preview_mentions_holiday_and_deadline():
    cny_week = date(2027, 2, 8)  # Week 5, Monday is a public holiday
    deadline = {"kind": "deadline", "module": "CS1231", "title": "PS3", "date": "2027-02-10", "start": "2359",
                "end_time": None, "venue": "", "lesson_key": None}
    text = weekly.preview_text(LESSONS, cny_week, SEM, [deadline])
    assert "Week 5 ahead" in text
    assert "Chinese New Year holiday" in text
    assert "2 classes" in text  # the Monday lecture is skipped
    assert "Due this week" in text and "PS3" in text


def test_recess_and_empty_weeks():
    assert "Recess Week ahead" in weekly.preview_text(LESSONS, date(2027, 2, 22), SEM)
    assert weekly.preview_text(LESSONS, date(2026, 12, 21), SEM) is None  # before the semester, nothing on


def test_next_monday():
    assert weekly.next_monday(date(2027, 1, 10)) == date(2027, 1, 11)  # Sunday → tomorrow
    assert weekly.next_monday(date(2027, 1, 13)) == date(2027, 1, 18)  # Wednesday


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **options):
        self.sent.append((chat_id, text))


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))


def test_weekly_check_sends_once_on_sunday_evening(temp_db):
    db.save_timetable(1, 2, LESSONS)
    bot = FakeBot()
    sunday = lambda h, m: datetime(2027, 1, 10, h, m, tzinfo=SGT)  # noqa: E731
    for moment in (sunday(19, 59), sunday(20, 0), sunday(20, 1), datetime(2027, 1, 11, 20, 0, tzinfo=SGT)):
        asyncio.run(weekly.weekly_check(bot, moment))
    assert len(bot.sent) == 1 and "Week 1 starts tomorrow" in bot.sent[0][1]


def test_weekly_off_means_no_message(temp_db):
    db.save_timetable(1, 2, LESSONS)
    db.set_weekly(1, False)
    bot = FakeBot()
    asyncio.run(weekly.weekly_check(bot, datetime(2027, 1, 10, 20, 0, tzinfo=SGT)))
    assert bot.sent == []


# ---------- Change alerts ----------

def module_data(code, timetable):
    return {"moduleCode": code, "semesterData": [{"semester": 2, "timetable": timetable}]}


def api_lesson(l):
    return {"classNo": l["classNo"], "lessonType": l["lessonType"], "day": l["day"],
            "startTime": l["startTime"], "endTime": l["endTime"], "venue": l["venue"],
            "weeks": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]}


def test_no_changes():
    old = [lesson(weeks=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13])]
    modules = {"CS1231": module_data("CS1231", [api_lesson(old[0])])}
    new, found = changes.refresh_lessons(old, modules, 2)
    assert found == [] and new == old


def test_venue_and_time_change_detected():
    weeks = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]
    old = [lesson(weeks=weeks)]
    moved = dict(old[0], venue="COM1-0206", startTime="1400", endTime="1600")
    other_class = dict(old[0], classNo="05", venue="S16")  # someone else's tutorial: ignored
    modules = {"CS1231": module_data("CS1231", [api_lesson(moved), api_lesson(other_class)])}
    new, found = changes.refresh_lessons(old, modules, 2)
    assert new[0]["venue"] == "COM1-0206" and new[0]["startTime"] == "1400"
    text = "\n".join(found)
    assert "<s>COM3-02-60</s> → <b>COM1-0206</b>" in text
    assert "<s>Wed 16:00–18:00</s> → <b>Wed 14:00–16:00</b>" in text


def test_failed_download_keeps_old_lessons():
    old = [lesson()]
    new, found = changes.refresh_lessons(old, {"CS1231": RuntimeError("NUSMods down")}, 2)
    assert new == old and found == []


def test_missing_class_reported_only_once():
    old = [lesson()]
    modules = {"CS1231": module_data("CS1231", [])}
    new, found = changes.refresh_lessons(old, modules, 2)
    assert len(found) == 1 and "isn't on NUSMods anymore" in found[0]
    again, found_again = changes.refresh_lessons(new, modules, 2)
    assert found_again == [] and again[0]["module"] == "CS1231"


def test_check_all_updates_db_and_messages(temp_db, monkeypatch):
    weeks = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]
    db.save_timetable(1, 2, [lesson(weeks=weeks)])
    moved = dict(lesson(weeks=weeks), venue="COM1-0206")

    async def fake_fetch_all(codes):
        return {"CS1231": module_data("CS1231", [api_lesson(moved)])}

    monkeypatch.setattr(changes, "fetch_all", fake_fetch_all)
    bot = FakeBot()
    assert asyncio.run(changes.check_all(bot)) == 1
    assert "COM1-0206" in bot.sent[0][1]
    assert db.get_timetable(1)[1][0]["venue"] == "COM1-0206"
    assert asyncio.run(changes.check_all(bot)) == 0  # second night: nothing new
