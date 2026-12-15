import asyncio
import os

import pytest

import admin
import config
import db


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    return tmp_path


def test_stats(temp_db):
    db.save_timetable(1, 2, [])
    db.save_timetable(2, 2, [])
    db.set_nudge_minutes(2, 0)
    db.add_event(1, "deadline", "CS1231", "2027-01-20", title="PS3", start="2359")
    assert db.stats() == {"users": 2, "morning_on": 2, "nudge_on": 1, "weekly_on": 2, "events": 1,
                          "active_today": 0, "active_week": 0}


def test_backup_keeps_only_newest(temp_db):
    db.save_timetable(1, 2, [])
    folder = str(temp_db / "backups")
    for day in range(1, 10):
        db.backup(folder, f"2027-01-{day:02d}", keep=7)
    files = sorted(os.listdir(folder))
    assert len(files) == 7 and files[0] == "nusmods_bot-2027-01-03.db"


def test_only_owner_counts(monkeypatch):
    monkeypatch.setenv("OWNER_CHAT_ID", "42")

    class Chat:
        def __init__(self, id):
            self.id = id

    class FakeUpdate:
        def __init__(self, id):
            self.effective_chat = Chat(id)

    assert admin.is_owner(FakeUpdate(42))
    assert not admin.is_owner(FakeUpdate(43))
    monkeypatch.setenv("OWNER_CHAT_ID", "")
    assert not admin.is_owner(FakeUpdate(42))  # no owner set: nobody is owner


def test_alert_is_rate_limited(monkeypatch):
    monkeypatch.setenv("OWNER_CHAT_ID", "42")
    monkeypatch.setattr(admin, "_last_alert", None)
    sent = []

    class FakeBot:
        async def send_message(self, chat_id, text, **options):
            sent.append(chat_id)

    asyncio.run(admin.alert(FakeBot(), "boom"))
    asyncio.run(admin.alert(FakeBot(), "boom again"))
    assert sent == [42]
