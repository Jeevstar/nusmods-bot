from datetime import date

import pytest

from schedule import format_day, format_timetable, lessons_on, teaching_week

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


def test_format_day():
    text = format_day(LESSONS, date(2027, 1, 25), SEM_START)
    assert text.splitlines() == [
        "Monday 25 Jan (Week 3)",
        "08:00-10:00  MA1521 Lecture [1] @ LT27",
        "10:00-12:00  CS1010 Tutorial [01] @ COM1-B108",
    ]


def test_format_timetable_groups_by_day_and_notes_weeks():
    assert format_timetable(LESSONS).splitlines() == [
        "Monday",
        "08:00-10:00  MA1521 Lecture [1] @ LT27",
        "10:00-12:00  CS1010 Tutorial [01] @ COM1-B108 (Weeks 3-5)",
        "",
        "Tuesday",
        "14:00-15:00  MA1521 Tutorial [3] (Weeks 1-3)",
    ]


def test_format_day_with_no_lessons():
    assert "No lessons" in format_day(LESSONS, date(2027, 1, 13), SEM_START)  # a Wednesday
