"""Fixes from the first in-person test (17 Dec 2026)."""

import asyncio
from datetime import date, datetime

import pytest

import addflow
import admin
import bot
import config
import db
import reminders
from config import SGT


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.delenv("OWNER_CHAT_ID", raising=False)


def test_events_list_shows_full_text_and_short_buttons(temp_db, monkeypatch):
    monkeypatch.setattr(addflow, "_today", lambda: date(2027, 1, 11))
    db.add_event(1, kind="deadline", module="CG2111A", date="2027-01-20", title="Very long lab report name", start="2359")
    db.add_event(1, kind="class", module="CS1231S", date="2027-01-15", start="1400", end_time="1600")
    text, markup = addflow.events_message(1)
    assert "<b>1.</b> ⭐ CS1231S extra class" in text
    assert "Very long lab report name" in text  # the whole thing, not cut off
    assert [b.text for b in markup.inline_keyboard[0]] == ["🗑 1", "🗑 2"]


def test_kept_events_note_flags_dropped_mods(temp_db, monkeypatch):
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, 1, 11, 9, 0, tzinfo=SGT)

    monkeypatch.setattr(bot, "datetime", Fixed)
    assert bot.kept_events_note(1, ["CS1231S"]) == ""  # nothing added
    db.add_event(1, kind="deadline", module="CS1231S", date="2027-01-20", title="PS1", start="2359")
    db.add_event(1, kind="deadline", module="CS1010", date="2027-01-21", title="Lab", start="2359")
    db.add_event(1, kind="deadline", module="CCA", date="2027-01-22", title="Meeting", start="1900")
    note = bot.kept_events_note(1, ["CS1231S"])
    assert "Your 3 added things are kept" in note
    assert "CS1010" in note and "CCA" not in note  # names like CCA are never "dropped"


def test_students_get_help_from_update(temp_db):
    replies = []

    class Msg:
        async def reply_text(self, text, **kwargs):
            replies.append(text)

    class Chat:
        id = 99

    class Upd:
        effective_chat = Chat()
        effective_message = Msg()

    asyncio.run(admin.update_code(Upd(), None))
    assert "paste your updated NUSMods share link" in replies[0]


def test_test_countdown():
    tests = [
        {"module": "MA1521", "title": "Quiz", "date": "2027-03-08", "start": "1000"},
        {"module": "CS1231S", "title": "Midterm", "date": "2027-03-04", "start": "1000"},
        {"module": "GEA1000", "title": "Test", "date": "2027-03-01", "start": "1000"},  # today: not counted
    ]
    line = reminders.test_countdown(tests, date(2027, 3, 1))
    assert line == "⏳ <b>CS1231S Midterm</b> in 3 days · <b>MA1521 Quiz</b> in 7 days"
    assert reminders.test_countdown(tests, date(2027, 3, 7)) == "⏳ <b>MA1521 Quiz</b> tomorrow"
    assert reminders.test_countdown([], date(2027, 3, 1)) is None


def test_morning_message_has_countdown_only_when_exams_on(temp_db):
    lesson = {"module": "CS1231S", "lessonType": "Tutorial", "classNo": "1", "day": "Monday",
              "startTime": "1000", "endTime": "1100", "venue": "COM1-0206", "weeks": None}
    db.save_timetable(1, 2, [lesson])
    db.add_event(1, kind="test", module="CS1231S", date="2027-01-21", title="Midterm", start="1000")

    class FakeBot:
        sent = []

        async def send_message(self, chat_id, text, **options):
            self.sent.append(text)

    fake = FakeBot()
    asyncio.run(reminders.morning_check(fake, datetime(2027, 1, 18, 8, 0, tzinfo=SGT)))
    assert "Midterm</b> in 3 days" not in fake.sent[0]  # /exams still hidden

    db.set_flag("exams", True)
    db.set_notify(1, enabled=True)
    with db._connect() as conn:
        conn.execute("UPDATE users SET last_notified = NULL")
    asyncio.run(reminders.morning_check(fake, datetime(2027, 1, 18, 8, 0, tzinfo=SGT)))
    assert "⏳ <b>CS1231S Midterm</b> in 3 days" in fake.sent[1]
