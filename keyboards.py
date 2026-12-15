"""The tappable buttons under schedule messages.

Each button carries a short "callback_data" string. When it's tapped, Telegram
sends that string back to the bot (see on_button in bot.py), and the bot edits
the message to show the new day or week.

  day:2027-01-12   → show that day
  day:today        → show today (worked out when tapped, so old messages still work)
  week:2027-01-11  → show the week starting that Monday
  week:today       → show this week
"""

from datetime import date, timedelta

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup

# The list shown when a user types "/" in the chat.
_COMMANDS = [
    ("today", "Your classes today"),
    ("next", "Your next class and where it is"),
    ("tomorrow", "Your classes tomorrow"),
    ("week", "Your classes this week"),
    ("exams", "Countdown to your finals and midterms"),  # only once /exams is switched on
    ("add", "Add an extra class, deadline, test or cancelled class"),
    ("events", "See or delete what you've added"),
    ("notify", "Morning message settings"),
    ("nudge", "Reminder before each class"),
    ("weekly", "Sunday night preview of your week"),
    ("mymodules", "Your saved modules"),
    ("module", "Look up a module, e.g. /module CS1010"),
    ("import", "Save your timetable from a NUSMods link"),
    ("help", "What I can do"),
    ("feedback", "Send a bug report or idea to the developer"),
    ("privacy", "What I save and how to delete it"),
    ("clear", "Delete your saved data"),
]


def commands(exams: bool) -> list[BotCommand]:
    return [BotCommand(name, text) for name, text in _COMMANDS if exams or name != "exams"]

# The menu that sits where the phone keyboard normally is. Tapping a button just
# sends its text as a message, and bot.py maps each text to a command.
BTN_TODAY = "📅 Today"
BTN_NEXT = "⏭ Next class"
BTN_WEEK = "🗓️ Week"
BTN_ADD = "➕ Add"
BTN_HELP = "❓ Help"


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[BTN_TODAY, BTN_NEXT, BTN_WEEK], [BTN_ADD, BTN_HELP]],
        resize_keyboard=True,  # small buttons, not half the screen
        is_persistent=True,  # stays visible instead of hiding behind a keyboard icon
        input_field_placeholder="Tap a button, or paste your NUSMods link",
    )


def day_buttons(day: date) -> InlineKeyboardMarkup:
    prev_day = day - timedelta(days=1)
    next_day = day + timedelta(days=1)
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"◀ {prev_day:%a}", callback_data=f"day:{prev_day.isoformat()}"),
                InlineKeyboardButton("Today", callback_data="day:today"),
                InlineKeyboardButton(f"{next_day:%a} ▶", callback_data=f"day:{next_day.isoformat()}"),
            ],
            [InlineKeyboardButton("🗓️ Whole week", callback_data=f"week:{day.isoformat()}")],
        ]
    )


def week_buttons(monday: date) -> InlineKeyboardMarkup:
    prev_week = monday - timedelta(days=7)
    next_week = monday + timedelta(days=7)
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("◀ Prev week", callback_data=f"week:{prev_week.isoformat()}"),
                InlineKeyboardButton("This week", callback_data="week:today"),
                InlineKeyboardButton("Next week ▶", callback_data=f"week:{next_week.isoformat()}"),
            ],
            [InlineKeyboardButton("📅 Today", callback_data="day:today")],
        ]
    )


def timetable_buttons(sem_start: date) -> InlineKeyboardMarkup:
    """Under the full timetable shown before the semester: jump into Week 1."""
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🗓️ See Week 1", callback_data=f"week:{sem_start.isoformat()}")]]
    )
