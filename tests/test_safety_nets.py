import asyncio
from datetime import datetime

import pytest

import admin
import config
import db
from config import SGT


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.chdir(tmp_path)  # backups/ folder goes in the temp folder
    monkeypatch.setenv("OWNER_CHAT_ID", "42")


class FakeBot:
    def __init__(self):
        self.documents = []

    async def send_document(self, chat_id, document, filename=None, **options):
        self.documents.append((chat_id, filename, len(document.read())))


def test_backup_is_sent_to_owner(temp_db):
    db.save_timetable(1, 2, [])
    bot = FakeBot()
    assert asyncio.run(admin.send_backup(bot)) is True
    chat_id, filename, size = bot.documents[0]
    assert chat_id == 42 and filename.startswith("nusmods_bot-") and size > 0


def test_no_backup_without_owner(temp_db, monkeypatch):
    monkeypatch.delenv("OWNER_CHAT_ID")
    assert asyncio.run(admin.send_backup(FakeBot())) is False


def test_health_ping_every_5_minutes_only_when_set(temp_db, monkeypatch):
    pinged = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url):
            pinged.append(url)

    monkeypatch.setattr(admin.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(admin, "_last_ping", None)
    at = lambda minute: datetime(2027, 1, 11, 9, minute, 5, tzinfo=SGT)  # noqa: E731

    asyncio.run(admin.ping_health(at(0)))
    assert pinged == []  # no URL set yet

    db.set_setting("healthcheck_url", "https://hc-ping.com/abc")
    for minute in range(10):
        asyncio.run(admin.ping_health(at(minute)))
    assert len(pinged) == 2  # minutes 0 and 5


def test_skipped_minute_only_delays_ping(temp_db, monkeypatch):
    pinged = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url):
            pinged.append(url)

    monkeypatch.setattr(admin.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(admin, "_last_ping", None)
    db.set_setting("healthcheck_url", "https://hc-ping.com/abc")
    for minute in [0, 1, 2, 3, 4, 6, 7]:  # the busy minute 5 was skipped
        asyncio.run(admin.ping_health(datetime(2027, 1, 11, 8, minute, 5, tzinfo=SGT)))
    assert len(pinged) == 2  # minute 0, then minute 6 (not 10)

    db.set_setting("healthcheck_url", None)
    assert db.get_setting("healthcheck_url") is None


def test_health_ping_never_raises(temp_db, monkeypatch):
    class BrokenClient:
        def __init__(self, **kwargs):
            raise OSError("no internet")

    monkeypatch.setattr(admin.httpx, "AsyncClient", BrokenClient)
    db.set_setting("healthcheck_url", "https://hc-ping.com/abc")
    asyncio.run(admin.ping_health(datetime(2027, 1, 11, 9, 0, tzinfo=SGT)))  # must not raise
