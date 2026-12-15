from datetime import date

import pytest

from schedule import (
    _weeks_note,
    format_day,
    format_timetable,
    format_week,
    lessons_on,
    summary_line,
    teaching_week,
)

SEM_START = date(2027, 1, 11)  # a Monday


@pytest.mark.parametrize(
    "day, expected",
    [
        (date(2027, 1, 10), ("Before the semester", None)),
        (date(2027, 1, 11), ("Week 1", 1)),
        (date(2027, 2, 21), ("Week 6", 6)),  # Sunday of week 6
        (date(2027, 2, 22), ("Recess Week", None)),
        (date(2027, 3, 1), ("Week 7", 7)),  # the Monday after recess
        (date(2027, 4, 12), ("Week 13", 13)),
        (date(2027, 4, 19), ("Reading Week", None)),
        (date(2027, 4, 26), ("Exams / after the semester", None)),
    ],
)
def test_teaching_week(day, expected):
    assert teaching_week(day, SEM_START) == expected


LESSONS = [
    {"module": "CS1010", "lessonType": "Tutorial", "classNo": "01", "day": "Monday",
     "startTime": "1000", "endTime": "1200", "venue": "COM1-B108", "weeks": [3, 4, 5]},
    {"module": "MA1521", "lessonType": "Lecture", "classNo": "1", "day": "Monday",
     "startTime": "0800", "endTime": "1000", "venue": "LT27", "weeks": None},
    {"module": "MA1521", "lessonType": "Tutorial", "classNo": "3", "day": "Tuesday",
     "startTime": "1400", "endTime": "1500", "venue": "", "weeks": [1, 2, 3]},
]


def test_lessons_on_filters_by_day_and_week_and_sorts():
    week1_monday = date(2027, 1, 11)
    assert [l["module"] for l in lessons_on(LESSONS, week1_monday, SEM_START)] == ["MA1521"]

    week3_monday = date(2027, 1, 25)
    result = lessons_on(LESSONS, week3_monday, SEM_START)
    assert [(l["module"], l["startTime"]) for l in result] == [("MA1521", "0800"), ("CS1010", "1000")]


def test_no_lessons_during_recess():
    assert lessons_on(LESSONS, date(2027, 2, 22), SEM_START) == []


LT27 = '📍 <a href="https://nusmods.com/venues/LT27">LT27</a>'
COM1 = '📍 <a href="https://nusmods.com/venues/COM1-B108">COM1-B108</a>'


def test_format_day():
    text = format_day(LESSONS, date(2027, 1, 25), SEM_START)
    assert text.splitlines() == [
        "📅 <b>Monday, 25 Jan</b>  ·  Week 3",
        "<blockquote>🎓 <b>MA1521</b> Lecture",
        f"<b>08:00 – 10:00</b>  ·  {LT27}",
        "",
        "✏️ <b>CS1010</b> Tutorial",
        f"<b>10:00 – 12:00</b>  ·  {COM1}</blockquote>",
    ]


def test_format_timetable_groups_by_day_and_notes_weeks():
    assert format_timetable(LESSONS).splitlines() == [
        "<b>MONDAY</b>",
        "<blockquote>🎓 <b>MA1521</b> Lecture",
        f"<b>08:00 – 10:00</b>  ·  {LT27}",
        "",
        "✏️ <b>CS1010</b> Tutorial",
        f"<b>10:00 – 12:00</b>  ·  {COM1}",
        "<i>Weeks 3–5</i></blockquote>",
        "",
        "",  # Telegram eats one line break after a quote box, so 2 here = 1 visible gap
        "<b>TUESDAY</b>",
        "<blockquote>✏️ <b>MA1521</b> Tutorial",
        "<b>14:00 – 15:00</b>",
        "<i>Weeks 1–3</i></blockquote>",
    ]


@pytest.mark.parametrize(
    "weeks, note",
    [
        (None, ""),
        (list(range(1, 14)), ""),
        (list(range(3, 14)), "From Week 3"),
        ([1, 2, 3], "Weeks 1–3"),
        ([3, 5, 7, 9, 11], "Odd weeks"),
        ([4, 6, 8, 10, 12], "Even weeks"),
        ([3, 7, 13], "Weeks 3, 7, 13"),
    ],
)
def test_weeks_note(weeks, note):
    assert _weeks_note(weeks) == note


@pytest.mark.parametrize(
    "day, expected",
    [
        (date(2027, 1, 13), "free day"),  # a Wednesday with no classes
        (date(2027, 1, 16), "Weekend"),
        (date(2027, 2, 24), "Recess Week"),
        (date(2027, 4, 20), "Reading Week"),
        (date(2027, 4, 28), "Exam period"),
        (date(2026, 12, 14), "hasn't started"),
    ],
)
def test_format_day_with_no_lessons(day, expected):
    assert expected in format_day(LESSONS, day, SEM_START)


def test_odd_and_even_week_notes():
    odd = dict(LESSONS[0], weeks=[3, 5, 7, 9, 11])
    even = dict(LESSONS[0], weeks=[4, 6, 8, 10, 12])
    assert "Odd weeks" in format_timetable([odd])
    assert "Even weeks" in format_timetable([even])


def test_html_in_venue_is_escaped():
    lesson = dict(LESSONS[1], venue="<script>")
    text = format_day([lesson], date(2027, 1, 25), SEM_START)
    assert "<script>" not in text and "&lt;script&gt;" in text


def test_format_week_header_and_free_days():
    text = format_week(LESSONS, date(2027, 1, 27), SEM_START)  # a Wednesday in Week 3
    assert text.startswith("🗓️ <b>Week 3</b>  ·  25 Jan – 29 Jan")
    assert "<b>WEDNESDAY</b>  ·  27 Jan\n<i>🌴 No classes</i>" in text
    assert text.count("<blockquote>") == 2  # one card each for Monday and Tuesday
    assert "SATURDAY" not in text  # empty weekend skipped


def test_summary_line():
    assert summary_line(LESSONS[:1]) == "You have <b>1 class</b> today, first at <b>10:00</b>."
    assert "<b>2 classes</b>" in summary_line(LESSONS[1:])
