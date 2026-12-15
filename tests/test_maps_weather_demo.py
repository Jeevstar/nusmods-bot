import asyncio
from datetime import date, datetime

import pytest

import config
import db
import demo
import reminders
import venues
import weather
from config import SGT


def lesson(module, start, end, venue, day="Wednesday"):
    return {"module": module, "lessonType": "Tutorial", "classNo": "1", "day": day,
            "startTime": start, "endTime": end, "venue": venue, "weeks": None}


# ---------- Venues ----------

def test_known_venue_has_maps_link():
    assert venues.maps_url("COM1-0206").startswith("https://www.google.com/maps/search/?api=1&query=1.29")
    assert venues.maps_url("NOWHERE-123") is None


def test_walking_time_is_sensible():
    assert venues.walk_minutes("COM3-02-60", "COM1-0206") <= 3  # next door
    assert 10 <= venues.walk_minutes("LT27", "COM1-0206") <= 15
    assert venues.walk_minutes("LT27", "NOWHERE") is None


def test_far_warning_only_when_gap_too_short():
    lt27 = lesson("MA1521", "1000", "1200", "LT27")
    com1 = lesson("CS1231S", "1200", "1300", "COM1-0206")
    assert "min walk</b> from LT27" in venues.far_warning(lt27, com1)
    later = dict(com1, startTime="1300", endTime="1400")  # an hour to get there
    assert venues.far_warning(lt27, later) is None
    near = lesson("CS2040S", "1000", "1200", "COM3-02-60")
    assert venues.far_warning(near, com1) is None  # 2 min walk


def test_previous_class():
    a = lesson("A", "0800", "1000", "LT27")
    b = lesson("B", "1000", "1200", "LT27")
    c = lesson("C", "1200", "1300", "COM1-0206")
    assert venues.previous_class([a, b, c], c)["module"] == "B"
    assert venues.previous_class([a, c], c) is None  # 2 h gap: not "right before"


def test_map_buttons_dedupe():
    markup = venues.map_buttons([lesson("A", "1000", "1100", "LT27"), lesson("B", "1000", "1100", "LT27")])
    assert len(markup.inline_keyboard) == 1
    assert venues.map_buttons([lesson("A", "1000", "1100", "")]) is None


# ---------- Weather ----------

API_SAMPLE = {"data": {"records": [{"periods": [
    {"regions": {"west": {"text": "Partly Cloudy (Day)"}},
     "timePeriod": {"start": "2027-01-13T06:00:00+08:00", "end": "2027-01-13T12:00:00+08:00"}},
    {"regions": {"west": {"text": "Thundery Showers"}},
     "timePeriod": {"start": "2027-01-13T12:00:00+08:00", "end": "2027-01-13T18:00:00+08:00"}},
    {"regions": {"east": {"text": "no west here"}}, "timePeriod": {"start": "bad"}},
]}]}}


def test_parse_skips_bad_periods():
    periods = weather.parse(API_SAMPLE)
    assert [p["text"] for p in periods] == ["Partly Cloudy (Day)", "Thundery Showers"]


def test_rain_line_only_when_it_overlaps_classes():
    periods = weather.parse(API_SAMPLE)
    at = lambda h: datetime(2027, 1, 13, h, 0, tzinfo=SGT)  # noqa: E731
    assert weather.rain_line(periods, at(9), at(17)) == "⛈️ <b>Bring an umbrella</b>: thundery showers this afternoon"
    assert weather.rain_line(periods, at(8), at(11)) is None  # morning classes only: dry
    assert weather.rain_line([], at(9), at(17)) is None  # forecast unavailable


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setitem(reminders.SEMESTER_START, 2, date(2027, 1, 11))


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **options):
        self.sent.append((text, options.get("reply_markup")))


def test_morning_message_includes_rain(temp_db, monkeypatch):
    async def rainy():
        return weather.parse(API_SAMPLE)

    monkeypatch.setattr(weather, "get_periods", rainy)
    db.save_timetable(1, 2, [lesson("CS1231S", "1400", "1600", "COM1-0206")])
    bot = FakeBot()
    asyncio.run(reminders.morning_check(bot, datetime(2027, 1, 13, 8, 0, tzinfo=SGT)))
    assert "Bring an umbrella" in bot.sent[0][0]


def test_nudge_has_maps_button_and_far_warning(temp_db):
    db.save_timetable(1, 2, [lesson("MA1521", "1000", "1200", "LT27"), lesson("CS1231S", "1200", "1300", "COM1-0206")])
    bot = FakeBot()
    asyncio.run(reminders.nudge_check(bot, datetime(2027, 1, 13, 11, 45, tzinfo=SGT)))
    text, markup = bot.sent[0]
    assert "min walk</b> from LT27" in text
    assert markup.inline_keyboard[0][0].url.startswith("https://www.google.com/maps")


# ---------- Demo + privacy ----------

def test_demo_shows_every_feature():
    (morning, _), (nudge, buttons) = demo.demo_messages()
    assert "Good morning" in morning and "umbrella" in morning and "Problem Set 2" in morning
    assert "In 15 min" in nudge and "min walk" in nudge and buttons is not None


def test_privacy_mentions_clear():
    assert "/clear" in demo.PRIVACY_TEXT and "Nothing is shared" in demo.PRIVACY_TEXT
