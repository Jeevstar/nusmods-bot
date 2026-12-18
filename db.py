"""Saving each user's timetable in a small SQLite database file."""

import glob
import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

import config


@contextmanager
def _connect():
    """Open the database, save changes if all went well, and always close it."""
    conn = sqlite3.connect(config.DB_PATH)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                chat_id    INTEGER PRIMARY KEY,  -- the Telegram chat to send messages to
                semester   INTEGER NOT NULL,
                lessons    TEXT    NOT NULL,     -- the user's lessons, stored as JSON
                updated_at TEXT    NOT NULL
            )
            """
        )
        _add_missing_columns(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id     INTEGER NOT NULL,
                kind        TEXT    NOT NULL,  -- 'class' (extra class), 'deadline', 'cancel' or 'test'
                module      TEXT    NOT NULL,
                title       TEXT    NOT NULL DEFAULT '',
                date        TEXT    NOT NULL,  -- 2027-01-20
                start       TEXT,              -- 1400 (deadlines: the due time)
                end_time    TEXT,              -- 1600 (extra classes only)
                venue       TEXT    NOT NULL DEFAULT '',
                lesson_key  TEXT,              -- which regular class is cancelled
                reminded_24h INTEGER NOT NULL DEFAULT 0,
                reminded_2h  INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS events_by_chat ON events (chat_id, date)")
        # On/off switches the owner flips from Telegram, e.g. ('exams', '1').
        conn.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        # Running totals for /status, e.g. ('sent:nudge', 1234). Only counts, nothing per user.
        conn.execute("CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
        # One row per reminder already sent, so it's never sent twice (e.g. 'final-eve:CS1231S').
        conn.execute(
            "CREATE TABLE IF NOT EXISTS sent (chat_id INTEGER NOT NULL, key TEXT NOT NULL, PRIMARY KEY (chat_id, key))"
        )
        yield conn
        conn.commit()
    finally:
        conn.close()


# Columns added after the first version. Databases made before then don't have
# them yet, so they're added on startup (a tiny "migration").
_NEW_COLUMNS = {
    "notify_enabled": "INTEGER NOT NULL DEFAULT 1",  # morning message on (1) or off (0)
    "notify_time": "TEXT NOT NULL DEFAULT '08:00'",  # HH:MM, Singapore time
    "last_notified": "TEXT",  # date of the last morning check, e.g. 2027-01-11
    "nudge_minutes": "INTEGER NOT NULL DEFAULT 15",  # minutes before class; 0 = off
    "last_nudge": "TEXT",  # start of the last class nudged, e.g. 2027-01-11T09:00
    "weekly_enabled": "INTEGER NOT NULL DEFAULT 1",  # Sunday night week preview on/off
    "last_weekly": "TEXT",  # date of the last Sunday preview check
    "updates_enabled": "INTEGER NOT NULL DEFAULT 1",  # announcements from /broadcast on/off
    "last_active": "TEXT",  # date the user last used the bot (only the date, for usage stats)
}


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    existing = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    for name, definition in _NEW_COLUMNS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")


@dataclass
class NotifyUser:
    chat_id: int
    semester: int
    lessons: list[dict]
    notify_time: str
    last_notified: str | None


def get_users_to_notify() -> list[NotifyUser]:
    """Everyone who has the morning message turned on."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT chat_id, semester, lessons, notify_time, last_notified
            FROM users WHERE notify_enabled = 1
            """
        ).fetchall()
    return [NotifyUser(r[0], r[1], json.loads(r[2]), r[3], r[4]) for r in rows]


def mark_notified(chat_id: int, day: str) -> None:
    """Remember that today's morning check is done, so it isn't sent twice."""
    with _connect() as conn:
        conn.execute("UPDATE users SET last_notified = ? WHERE chat_id = ?", (day, chat_id))


def get_notify_settings(chat_id: int) -> tuple[bool, str] | None:
    """(enabled, time) for a user, or None if they haven't imported a timetable."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT notify_enabled, notify_time FROM users WHERE chat_id = ?", (chat_id,)
        ).fetchone()
    return None if row is None else (bool(row[0]), row[1])


def set_notify(chat_id: int, enabled: bool | None = None, time: str | None = None) -> bool:
    """Turn the morning message on/off and/or change its time.

    Returns False if the user has no saved timetable.
    """
    with _connect() as conn:
        changed = 0
        if enabled is not None:
            changed = conn.execute(
                "UPDATE users SET notify_enabled = ? WHERE chat_id = ?", (int(enabled), chat_id)
            ).rowcount
        if time is not None:
            # last_notified stays: if today's message already went out, changing the
            # time mustn't send a second one today.
            changed = conn.execute(
                "UPDATE users SET notify_time = ? WHERE chat_id = ?",
                (time, chat_id),
            ).rowcount
    return changed > 0


@dataclass
class NudgeUser:
    chat_id: int
    semester: int
    lessons: list[dict]
    nudge_minutes: int
    last_nudge: str | None


def get_users_to_nudge() -> list[NudgeUser]:
    """Everyone who has before-class nudges turned on."""
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT chat_id, semester, lessons, nudge_minutes, last_nudge
            FROM users WHERE nudge_minutes > 0
            """
        ).fetchall()
    return [NudgeUser(r[0], r[1], json.loads(r[2]), r[3], r[4]) for r in rows]


def mark_nudged(chat_id: int, class_start: str) -> None:
    """Remember the latest class we nudged about, so it's never sent twice."""
    with _connect() as conn:
        conn.execute("UPDATE users SET last_nudge = ? WHERE chat_id = ?", (class_start, chat_id))


def get_nudge_minutes(chat_id: int) -> int | None:
    """Minutes before class (0 = off), or None if the user has no saved timetable."""
    with _connect() as conn:
        row = conn.execute("SELECT nudge_minutes FROM users WHERE chat_id = ?", (chat_id,)).fetchone()
    return None if row is None else row[0]


def set_nudge_minutes(chat_id: int, minutes: int) -> bool:
    """Set how many minutes before class to nudge (0 turns it off)."""
    with _connect() as conn:
        changed = conn.execute(
            "UPDATE users SET nudge_minutes = ? WHERE chat_id = ?", (minutes, chat_id)
        ).rowcount
    return changed > 0


@dataclass
class WeeklyUser:
    chat_id: int
    semester: int
    lessons: list[dict]
    last_weekly: str | None


def get_users_for_weekly() -> list[WeeklyUser]:
    """Everyone who has the Sunday preview turned on."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT chat_id, semester, lessons, last_weekly FROM users WHERE weekly_enabled = 1"
        ).fetchall()
    return [WeeklyUser(r[0], r[1], json.loads(r[2]), r[3]) for r in rows]


def mark_weekly(chat_id: int, day: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE users SET last_weekly = ? WHERE chat_id = ?", (day, chat_id))


def get_weekly(chat_id: int) -> bool | None:
    """Is the Sunday preview on? None if the user has no saved timetable."""
    with _connect() as conn:
        row = conn.execute("SELECT weekly_enabled FROM users WHERE chat_id = ?", (chat_id,)).fetchone()
    return None if row is None else bool(row[0])


def set_weekly(chat_id: int, enabled: bool) -> None:
    with _connect() as conn:
        conn.execute("UPDATE users SET weekly_enabled = ? WHERE chat_id = ?", (int(enabled), chat_id))


def all_timetables() -> list[tuple[int, int, list[dict]]]:
    """(chat_id, semester, lessons) for every user. Used by the nightly change check."""
    with _connect() as conn:
        rows = conn.execute("SELECT chat_id, semester, lessons FROM users").fetchall()
    return [(r[0], r[1], json.loads(r[2])) for r in rows]


def update_lessons(chat_id: int, lessons: list[dict]) -> None:
    """Replace a user's lessons (after NUSMods changed them), keeping everything else."""
    with _connect() as conn:
        conn.execute("UPDATE users SET lessons = ? WHERE chat_id = ?", (json.dumps(lessons), chat_id))


def save_timetable(chat_id: int, semester: int, lessons: list[dict]) -> None:
    """Save (or replace) a user's timetable."""
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO users (chat_id, semester, lessons, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                semester = excluded.semester,
                lessons = excluded.lessons,
                updated_at = excluded.updated_at
            """,
            (chat_id, semester, json.dumps(lessons), datetime.now(timezone.utc).isoformat()),
        )


def get_timetable(chat_id: int) -> tuple[int, list[dict]] | None:
    """Return (semester, lessons) for a user, or None if they haven't imported one."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT semester, lessons FROM users WHERE chat_id = ?", (chat_id,)
        ).fetchone()
    if row is None:
        return None
    return row[0], json.loads(row[1])


def delete_user(chat_id: int) -> bool:
    """Delete everything saved about a user. Returns True if there was anything."""
    with _connect() as conn:
        deleted = conn.execute("DELETE FROM users WHERE chat_id = ?", (chat_id,)).rowcount
        deleted += conn.execute("DELETE FROM events WHERE chat_id = ?", (chat_id,)).rowcount
        conn.execute("DELETE FROM sent WHERE chat_id = ?", (chat_id,))
    return deleted > 0


def stats(today: str | None = None, week_ago: str | None = None) -> dict:
    """Counts for the owner's /status. Dates are 'YYYY-MM-DD' for the activity counts."""
    with _connect() as conn:
        one = lambda sql, *args: conn.execute(sql, args).fetchone()[0]  # noqa: E731
        return {
            "users": one("SELECT COUNT(*) FROM users"),
            "morning_on": one("SELECT COUNT(*) FROM users WHERE notify_enabled = 1"),
            "nudge_on": one("SELECT COUNT(*) FROM users WHERE nudge_minutes > 0"),
            "weekly_on": one("SELECT COUNT(*) FROM users WHERE weekly_enabled = 1"),
            "events": one("SELECT COUNT(*) FROM events"),
            "active_today": one("SELECT COUNT(*) FROM users WHERE last_active = ?", today or ""),
            "active_week": one("SELECT COUNT(*) FROM users WHERE last_active >= ?", week_ago or "9999"),
        }


def touch(chat_id: int, today: str) -> None:
    """Remember that a user used the bot today (only the date). Skips the write if already done today."""
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET last_active = ? WHERE chat_id = ? AND (last_active IS NULL OR last_active != ?)",
            (today, chat_id, today),
        )


def broadcast_targets() -> list[int]:
    """Everyone who hasn't turned off announcements."""
    with _connect() as conn:
        return [r[0] for r in conn.execute("SELECT chat_id FROM users WHERE updates_enabled = 1")]


def get_updates(chat_id: int) -> bool | None:
    with _connect() as conn:
        row = conn.execute("SELECT updates_enabled FROM users WHERE chat_id = ?", (chat_id,)).fetchone()
    return None if row is None else bool(row[0])


def set_updates(chat_id: int, enabled: bool) -> None:
    with _connect() as conn:
        conn.execute("UPDATE users SET updates_enabled = ? WHERE chat_id = ?", (int(enabled), chat_id))


def backup(folder: str, stamp: str, keep: int = 7) -> str:
    """Copy the database to folder/nusmods_bot-<stamp>.db and keep only the newest `keep` copies.

    Uses SQLite's backup API, which makes a consistent copy even while the bot is writing.
    """
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, f"nusmods_bot-{stamp}.db")
    source, target = sqlite3.connect(config.DB_PATH), sqlite3.connect(dest)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    for old in sorted(glob.glob(os.path.join(folder, "nusmods_bot-*.db")))[:-keep]:
        os.remove(old)
    return dest


# ---------- Events the user adds themselves (extra classes, cancellations, deadlines) ----------

_EVENT_COLUMNS = (
    "id, chat_id, kind, module, title, date, start, end_time, venue, lesson_key, reminded_24h, reminded_2h"
)


def _event(row) -> dict:
    keys = [name.strip() for name in _EVENT_COLUMNS.split(",")]
    return dict(zip(keys, row))


def add_event(
    chat_id: int,
    kind: str,
    module: str,
    date: str,
    title: str = "",
    start: str | None = None,
    end_time: str | None = None,
    venue: str = "",
    lesson_key: str | None = None,
) -> int:
    """Save an extra class, cancellation or deadline. Returns its id."""
    with _connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO events (chat_id, kind, module, title, date, start, end_time, venue, lesson_key)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (chat_id, kind, module, title, date, start, end_time, venue, lesson_key),
        )
        return cursor.lastrowid


def get_events(chat_id: int, start_date: str, end_date: str | None = None) -> list[dict]:
    """A user's events from start_date to end_date (inclusive; one day if end_date is None)."""
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT {_EVENT_COLUMNS} FROM events
            WHERE chat_id = ? AND date BETWEEN ? AND ?
            ORDER BY date, start
            """,
            (chat_id, start_date, end_date or start_date),
        ).fetchall()
    return [_event(r) for r in rows]


def delete_event(chat_id: int, event_id: int) -> bool:
    """Delete one event. Only the user who made it can delete it."""
    with _connect() as conn:
        deleted = conn.execute(
            "DELETE FROM events WHERE id = ? AND chat_id = ?", (event_id, chat_id)
        ).rowcount
    return deleted > 0


def get_pending_deadlines(since_date: str) -> list[dict]:
    """Deadlines (for everyone) from since_date on that still have a reminder to send."""
    with _connect() as conn:
        rows = conn.execute(
            f"""
            SELECT {_EVENT_COLUMNS} FROM events
            WHERE kind = 'deadline' AND date >= ? AND (reminded_24h = 0 OR reminded_2h = 0)
            """,
            (since_date,),
        ).fetchall()
    return [_event(r) for r in rows]


def get_upcoming_tests(on_dates: list[str]) -> list[dict]:
    """Tests/midterms (for everyone) on any of the given dates."""
    marks = ",".join("?" * len(on_dates))
    with _connect() as conn:
        rows = conn.execute(
            f"SELECT {_EVENT_COLUMNS} FROM events WHERE kind = 'test' AND date IN ({marks})", on_dates
        ).fetchall()
    return [_event(r) for r in rows]


# ---------- Feature switches and "already sent" records ----------


def get_setting(name: str) -> str | None:
    with _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


def set_setting(name: str, value: str | None) -> None:
    """Save a setting; None deletes it."""
    with _connect() as conn:
        if value is None:
            conn.execute("DELETE FROM settings WHERE name = ?", (name,))
        else:
            conn.execute(
                "INSERT INTO settings (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                (name, value),
            )


def get_flag(name: str) -> bool:
    with _connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
    return row is not None and row[0] == "1"


def set_flag(name: str, on: bool) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO settings (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
            (name, "1" if on else "0"),
        )


def bump(name: str, by: int = 1) -> None:
    """Add to a running total (e.g. reminders sent)."""
    with _connect() as conn:
        conn.execute(
            "INSERT INTO counters (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = value + ?",
            (name, by, by),
        )


def counters(prefix: str = "") -> dict[str, int]:
    with _connect() as conn:
        rows = conn.execute("SELECT name, value FROM counters WHERE name LIKE ?", (prefix + "%",)).fetchall()
    return dict(rows)


def send_once(chat_id: int, key: str) -> bool:
    """Record that a reminder is being sent. True the first time, False if it was already sent."""
    with _connect() as conn:
        return conn.execute("INSERT OR IGNORE INTO sent (chat_id, key) VALUES (?, ?)", (chat_id, key)).rowcount == 1


def mark_deadline_reminded(event_id: int, which: str) -> None:
    """Record that the 24h or 2h reminder was sent (which = '24h' or '2h')."""
    column = {"24h": "reminded_24h", "2h": "reminded_2h"}[which]
    with _connect() as conn:
        conn.execute(f"UPDATE events SET {column} = 1 WHERE id = ?", (event_id,))
