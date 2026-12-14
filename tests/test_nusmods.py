import pytest

from nusmods import BadShareLink, parse_share_link, pick_lessons


def test_parses_normal_share_link():
    link = "https://nusmods.com/timetable/sem-2/share?CS1010=TUT:01,SEC:1&MA1521=LEC:1,TUT:3"
    semester, modules = parse_share_link(link)
    assert semester == 2
    assert modules == {
        "CS1010": {"Tutorial": "01", "Sectional Teaching": "1"},
        "MA1521": {"Lecture": "1", "Tutorial": "3"},
    }


def test_handles_url_encoded_link():
    link = "https://nusmods.com/timetable/sem-1/share?CS1231S=LEC%3A1%2CTUT%3A05"
    semester, modules = parse_share_link(link)
    assert semester == 1
    assert modules == {"CS1231S": {"Lecture": "1", "Tutorial": "05"}}


def test_skips_hidden_modules_and_settings():
    link = "https://nusmods.com/timetable/sem-2/share?CS1010=LEC:1&GEA1000=TUT:2&hidden=GEA1000"
    _, modules = parse_share_link(link)
    assert modules == {"CS1010": {"Lecture": "1"}}


def test_keeps_module_with_no_lessons_chosen():
    _, modules = parse_share_link("https://nusmods.com/timetable/sem-2/share?CS1010=")
    assert modules == {"CS1010": {}}


@pytest.mark.parametrize(
    "link",
    [
        "https://example.com/timetable/sem-2/share?CS1010=LEC:1",  # not NUSMods
        "https://nusmods.com/courses/CS1010",  # not a timetable link
        "https://nusmods.com/timetable/sem-2/share?hidden=CS1010",  # no modules
    ],
)
def test_rejects_bad_links(link):
    with pytest.raises(BadShareLink):
        parse_share_link(link)


def test_pick_lessons_keeps_only_chosen_classes():
    module = {
        "moduleCode": "CS1010",
        "semesterData": [
            {
                "semester": 2,
                "timetable": [
                    {"classNo": "01", "lessonType": "Tutorial", "day": "Monday",
                     "startTime": "1000", "endTime": "1200", "venue": "COM1-B108", "weeks": [3, 4]},
                    {"classNo": "02", "lessonType": "Tutorial", "day": "Monday",
                     "startTime": "1000", "endTime": "1200", "venue": "COM1-B111", "weeks": [3, 4]},
                    {"classNo": "1", "lessonType": "Lecture", "day": "Tuesday",
                     "startTime": "1000", "endTime": "1200", "venue": "LT19",
                     "weeks": {"start": "2027-01-11", "end": "2027-04-16"}},
                ],
            }
        ],
    }
    picked = pick_lessons(module, 2, {"Tutorial": "01", "Lecture": "1"})
    assert [(p["lessonType"], p["classNo"]) for p in picked] == [("Tutorial", "01"), ("Lecture", "1")]
    assert picked[1]["weeks"] is None  # date-range weeks are treated as every week


def test_pick_lessons_wrong_semester_gives_nothing():
    module = {"moduleCode": "CS1010", "semesterData": [{"semester": 1, "timetable": []}]}
    assert pick_lessons(module, 2, {"Lecture": "1"}) == []
