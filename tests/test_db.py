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
