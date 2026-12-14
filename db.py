"""Saving each user's timetable in a small SQLite database file."""

import json
import sqlite3
from contextlib import contextmanager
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
        yield conn
        conn.commit()
    finally:
        conn.close()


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
    return deleted > 0
