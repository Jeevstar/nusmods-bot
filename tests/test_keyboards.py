from datetime import date

from keyboards import day_buttons, week_buttons


def callback_data(markup):
    return [[button.callback_data for button in row] for row in markup.inline_keyboard]


def test_day_buttons_point_to_neighbouring_days():
    assert callback_data(day_buttons(date(2027, 1, 11))) == [
        ["day:2027-01-10", "day:today", "day:2027-01-12"],
        ["week:2027-01-11"],
    ]


def test_week_buttons_point_to_neighbouring_weeks():
    assert callback_data(week_buttons(date(2027, 1, 11))) == [
        ["week:2027-01-04", "week:today", "week:2027-01-18"],
        ["day:today"],
    ]


def test_callback_data_fits_telegram_limit():
    # Telegram allows at most 64 bytes of callback data per button.
    for markup in (day_buttons(date(2027, 12, 31)), week_buttons(date(2027, 12, 27))):
        for row in callback_data(markup):
            assert all(len(data.encode()) <= 64 for data in row)
