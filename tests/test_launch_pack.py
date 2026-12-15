import asyncio
from datetime import date, datetime

import pytest
from telegram.error import Forbidden

import community
import config
import db
from config import SGT
from schedule import find_now_and_next, format_now_and_next

SEM = date(2027, 1, 11)
TUT = {"module": "CS1231", "lessonType": "Tutorial", "classNo": "04", "day": "Wednesday",
       "startTime": "1600", "endTime": "1800", "venue": "COM3-02-60", "weeks": None}
LEC = {"module": "MA1508E", "lessonType": "Lecture", "classNo": "1", "day": "Wednesday",
       "startTime": "1000", "endTime": "1200", "venue": "LT27", "weeks": None}


def at(day, h, m):
    return datetime(2027, 1, day, h, m, tzinfo=SGT)


# ---------- Next class ----------

def test_next_later_today():
    current, upcoming = find_now_and_next([LEC, TUT], [], at(13, 13, 13), SEM)
    assert current is None and upcoming[1]["module"] == "CS1231"
    text = format_now_and_next(current, upcoming, at(13, 13, 13))
    assert "today at <b>16:00</b> · in 2 h 47 min" in text


def test_now_and_next():
    current, upcoming = find_now_and_next([LEC, TUT], [], at(13, 11, 0), SEM)
    assert current[1]["module"] == "MA1508E" and upcoming[1]["module"] == "CS1231"
    assert "🟢 <b>Now</b> · until 12:00" in format_now_and_next(current, upcoming, at(13, 11, 0))


def test_next_in_minutes_and_next_week():
    _, upcoming = find_now_and_next([TUT], [], at(13, 15, 13), SEM)
    assert "in <b>47 min</b>" in format_now_and_next(None, upcoming, at(13, 15, 13))
    _, upcoming = find_now_and_next([TUT], [], at(13, 19, 0), SEM)  # after the last class
    assert upcoming[0] == date(2027, 1, 20)
    assert "Wed 20 Jan at <b>16:00</b> · in 7 days" in format_now_and_next(None, upcoming, at(13, 19, 0))


def test_next_from_the_holidays_reaches_week_one():
    now = datetime(2026, 12, 15, 12, 0, tzinfo=SGT)
    _, upcoming = find_now_and_next([TUT], [], now, SEM)
    assert upcoming[0] == date(2027, 1, 13)


def test_next_skips_cancelled_and_counts_extra():
    cancel = {"kind": "cancel", "date": "2027-01-13", "lesson_key": "CS1231|Tutorial|1600"}
    extra = {"kind": "class", "module": "CG2111A", "date": "2027-01-13", "start": "1700", "end_time": "1800",
             "venue": "", "title": "", "lesson_key": None}
    _, upcoming = find_now_and_next([TUT], [cancel, extra], at(13, 13, 0), SEM)
    assert upcoming[1]["module"] == "CG2111A"


def test_nothing_coming_up():
    assert "No more classes" in format_now_and_next(None, None, at(13, 13, 0))


# ---------- Activity + stats ----------

@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))


def test_activity_stats(temp_db):
    for chat_id in (1, 2, 3):
        db.save_timetable(chat_id, 2, [])
    db.touch(1, "2027-01-13")
    db.touch(2, "2027-01-08")
    db.touch(3, "2026-12-01")
    db.touch(99, "2027-01-13")  # not a user: ignored
    stats = db.stats("2027-01-13", "2027-01-07")
    assert stats["active_today"] == 1 and stats["active_week"] == 2 and stats["users"] == 3


# ---------- Broadcast ----------

class FakeBot:
    def __init__(self, blocked=()):
        self.sent, self.blocked = [], set(blocked)

    async def send_message(self, chat_id, text, **options):
        if chat_id in self.blocked:
            raise Forbidden("blocked")
        self.sent.append(chat_id)


def test_broadcast_respects_opt_out_and_blocks(temp_db, monkeypatch):
    monkeypatch.setattr(community, "SEND_GAP", 0)
    for chat_id in (1, 2, 3):
        db.save_timetable(chat_id, 2, [])
    db.set_updates(2, False)
    bot = FakeBot(blocked={3})
    assert asyncio.run(community.send_to_all(bot, "hi")) == (1, 1, 0)
    assert bot.sent == [1]
    assert db.broadcast_targets() == [1]  # the blocked user won't be tried again


def test_announcement_escapes_and_has_opt_out():
    text = community.announcement("New <feature> & more")
    assert "New &lt;feature&gt; &amp; more" in text and "/updates off" in text
