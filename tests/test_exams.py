import asyncio
from datetime import date, datetime

import pytest

import config
import db
import exams
import keyboards
import nusmods
import weekly
from config import SGT
from schedule import format_day


def module(code, exam_date=None, minutes=120):
    sem = {"semester": 2, "timetable": []}
    if exam_date:
        sem.update(examDate=exam_date, examDuration=minutes)
    return {"moduleCode": code, "semesterData": [sem]}


LESSONS = [
    {"module": m, "lessonType": "Lecture", "classNo": "1", "day": "Monday",
     "startTime": "1000", "endTime": "1200", "venue": "LT27", "weeks": None}
    for m in ("MA1521", "CS1231S", "CG2111A")
]


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.delenv("OWNER_CHAT_ID", raising=False)
    # Pretend these were already fetched from NUSMods, so no network is used.
    monkeypatch.setattr(nusmods, "_cache", {
        "MA1521": module("MA1521", "2027-04-28T05:00:00.000Z"),     # 1pm SGT
        "CS1231S": module("CS1231S", "2027-04-28T01:00:00.000Z"),   # 9am SGT, same day
        "CG2111A": module("CG2111A"),                               # no final
    })


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **options):
        self.sent.append((chat_id, text))


# ---------- Finals from NUSMods ----------

def test_final_converts_utc_to_singapore_time():
    exam = exams.final_from_module(module("MA1521", "2027-04-28T05:00:00.000Z"), 2)
    assert exam.start == datetime(2027, 4, 28, 13, 0, tzinfo=SGT) and exam.minutes == 120 and exam.final
    assert exams.final_from_module(module("CG2111A"), 2) is None
    assert exams.final_from_module(module("MA1521", "2027-04-28T05:00:00.000Z"), 1) is None  # other semester


def test_get_finals_uses_cache_and_lists_modules_without_final(temp_db):
    finals, none = asyncio.run(exams.get_finals(["CG2111A", "CS1231S", "MA1521"], 2))
    assert [f.module for f in finals] == ["CS1231S", "MA1521"] and none == ["CG2111A"]


# ---------- Formatting ----------

def test_countdown():
    now = datetime(2027, 4, 20, 10, 0, tzinfo=SGT)
    assert exams.countdown(datetime(2027, 4, 20, 18, 0, tzinfo=SGT), now) == "<b>today</b>"
    assert exams.countdown(datetime(2027, 4, 21, 9, 0, tzinfo=SGT), now) == "<b>tomorrow</b>"
    assert exams.countdown(datetime(2027, 4, 28, 9, 0, tzinfo=SGT), now) == "in <b>8 days</b>"


def exam(code, day, hour, minutes=120, final=True):
    return exams.Exam(code, "Final", datetime(2027, 4, day, hour, 0, tzinfo=SGT), minutes, "", final)


def test_same_day_and_clash_warnings():
    same_day = exams.warnings_for([exam("A", 28, 9), exam("B", 28, 13)])
    assert same_day == ["⚠️ <b>2 exams</b> on Wed 28 Apr: A, B"]
    clash = exams.warnings_for([exam("A", 28, 9), exam("B", 28, 10)])
    assert clash[0].startswith("‼️ <b>Clash</b>")
    assert exams.warnings_for([exam("A", 27, 9), exam("B", 28, 9)]) == []


def test_message_sorted_and_skips_past_exams():
    now = datetime(2027, 4, 27, 12, 0, tzinfo=SGT)
    text = exams.exams_message([exam("LATE", 30, 9), exam("SOON", 28, 9), exam("PAST", 20, 9)], ["CG2111A"], now)
    assert text.index("SOON") < text.index("LATE") and "PAST" not in text
    assert "No final exam: CG2111A" in text and "/add" in text


def test_test_from_event_length():
    e = {"module": "CS1231S", "title": "Midterm", "date": "2027-03-04", "start": "1000", "end_time": "1130", "venue": "MPSH1"}
    t = exams.test_from_event(e)
    assert t.minutes == 90 and not t.final
    assert "(1 h 30 min)" in exams.format_exam(t, datetime(2027, 3, 1, tzinfo=SGT))


# ---------- The switch ----------

def test_hidden_until_switched_on(temp_db, monkeypatch):
    assert not exams.enabled_for(5)
    monkeypatch.setenv("OWNER_CHAT_ID", "5")
    assert exams.enabled_for(5) and not exams.enabled_for(6)  # owner can test it while hidden
    db.set_flag("exams", True)
    assert exams.enabled_for(6)
    names = lambda on: [c.command for c in keyboards.commands(exams=on)]  # noqa: E731
    assert "exams" not in names(False) and "exams" in names(True)


# ---------- Reminders ----------

def test_reminders_sent_once_and_only_when_on(temp_db):
    db.save_timetable(1, 2, LESSONS)
    test_id = db.add_event(1, kind="test", module="CS1231S", date="2027-04-04", title="Midterm", start="1000")
    bot = FakeBot()

    asyncio.run(exams.exams_check(bot, datetime(2027, 3, 28, 20, 5, tzinfo=SGT)))
    assert bot.sent == []  # switched off

    db.set_flag("exams", True)
    asyncio.run(exams.exams_check(bot, datetime(2027, 3, 28, 20, 5, tzinfo=SGT)))  # a week before
    asyncio.run(exams.exams_check(bot, datetime(2027, 3, 28, 20, 6, tzinfo=SGT)))  # next minute: no repeat
    assert len(bot.sent) == 1 and "in 1 week" in bot.sent[0][1]

    asyncio.run(exams.exams_check(bot, datetime(2027, 4, 3, 21, 0, tzinfo=SGT)))  # night before
    assert "Midterm tomorrow" in bot.sent[1][1]
    assert db.send_once(1, f"test-eve:{test_id}") is False

    asyncio.run(exams.exams_check(bot, datetime(2027, 4, 27, 20, 0, tzinfo=SGT)))  # finals tomorrow
    finals = [t for _, t in bot.sent[2:]]
    assert len(finals) == 2 and any("MA1521 Final tomorrow" in t for t in finals)

    asyncio.run(exams.exams_check(bot, datetime(2027, 4, 27, 23, 0, tzinfo=SGT)))  # outside 8–10pm
    assert len(bot.sent) == 4


# ---------- Day view, Sunday preview, cleanup ----------

def test_test_shows_in_day_view():
    e = {"kind": "test", "module": "CS1231S", "title": "Midterm", "date": "2027-03-04",
         "start": "1000", "end_time": None, "venue": "MPSH1", "lesson_key": None}
    text = format_day([], date(2027, 3, 4), date(2027, 1, 11), [e])
    assert "🧪 <b>Test today</b>" in text and "Midterm" in text


def test_sunday_preview_in_exam_week(temp_db):
    db.set_flag("exams", True)
    text = asyncio.run(weekly.user_preview(1, 2, LESSONS, date(2027, 4, 26)))
    assert "Exam week ahead" in text and "MA1521" in text and "CS1231S" in text


def test_reminders_are_counted_for_status(temp_db):
    import admin
    import reminders

    bot = FakeBot()
    asyncio.run(reminders._send(bot, 1, "hi", kind="nudge"))
    asyncio.run(reminders._send(bot, 1, "hi", kind="nudge"))
    asyncio.run(reminders._send(bot, 1, "hi", kind="morning"))
    assert db.counters("sent:") == {"sent:nudge": 2, "sent:morning": 1}
    assert admin.sent_line(db.counters("sent:")) == "📨 <b>3</b> reminders sent (⏰ 2 · ☀️ 1)"
    assert admin.sent_line({}) == "📨 <b>0</b> reminders sent"


def test_clear_deletes_sent_records(temp_db):
    db.save_timetable(1, 2, LESSONS)
    db.send_once(1, "final-eve:MA1521:2027-04-28")
    db.delete_user(1)
    assert db.send_once(1, "final-eve:MA1521:2027-04-28") is True
