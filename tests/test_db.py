import sqlite3

import config
import db


def test_save_get_replace_delete(tmp_path, monkeypatch):
    # Use a throwaway database file, not the real one.
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))

    assert db.get_timetable(123) is None

    db.save_timetable(123, 2, [{"module": "CS1010"}])
    assert db.get_timetable(123) == (2, [{"module": "CS1010"}])

    db.save_timetable(123, 2, [{"module": "MA1521"}])  # importing again replaces it
    assert db.get_timetable(123) == (2, [{"module": "MA1521"}])

    assert db.delete_user(123) is True
    assert db.get_timetable(123) is None
    assert db.delete_user(123) is False


def test_notify_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))

    assert db.get_notify_settings(1) is None
    assert db.set_notify(1, enabled=False) is False  # no such user

    db.save_timetable(1, 2, [])
    assert db.get_notify_settings(1) == (True, "08:00")  # on at 8am by default

    db.set_notify(1, enabled=False)
    db.set_notify(1, time="07:30")
    assert db.get_notify_settings(1) == (False, "07:30")

    db.save_timetable(1, 2, [{"module": "CS1010"}])  # re-importing keeps settings
    assert db.get_notify_settings(1) == (False, "07:30")


def test_old_database_gets_new_columns(tmp_path, monkeypatch):
    """A database made before morning messages existed still works."""
    path = tmp_path / "old.db"
    monkeypatch.setattr(config, "DB_PATH", str(path))
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE users (chat_id INTEGER PRIMARY KEY, semester INTEGER NOT NULL, "
        "lessons TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    old.execute("INSERT INTO users VALUES (5, 2, '[]', '2026-12-14')")
    old.commit()
    old.close()

    assert db.get_notify_settings(5) == (True, "08:00")
