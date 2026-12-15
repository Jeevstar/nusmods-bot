"""Demo mode and /privacy.

The demo shows a new user what the bot does *before* they set anything up:
a sample morning message and a sample class reminder, built by the real
functions from a made-up timetable. Nothing is saved.
"""

from datetime import date, datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes

import reminders
import venues
from config import SEMESTER_START, SGT

DEMO_DAY = date(2027, 1, 27)  # a Wednesday in Week 3
SEM_START = SEMESTER_START[2]


def _lesson(module, lesson_type, start, end, venue):
    return {"module": module, "lessonType": lesson_type, "classNo": "1", "day": "Wednesday",
            "startTime": start, "endTime": end, "venue": venue, "weeks": None}


DEMO_LESSONS = [
    _lesson("MA1521", "Lecture", "1000", "1200", "LT27"),
    _lesson("CS1231S", "Tutorial", "1200", "1300", "COM1-0206"),
    _lesson("GEA1000", "Tutorial", "1600", "1800", "UT-AUD1"),
]
DEMO_EVENTS = [
    {"kind": "deadline", "module": "CS1231S", "title": "Problem Set 2", "date": DEMO_DAY.isoformat(),
     "start": "2359", "end_time": None, "venue": "", "lesson_key": None},
]


def demo_messages() -> list[tuple[str, InlineKeyboardMarkup | None]]:
    morning = reminders.morning_text(
        DEMO_LESSONS, DEMO_DAY, SEM_START, DEMO_EVENTS, rain="⛈️ <b>Bring an umbrella</b>: thundery showers this afternoon"
    )
    now = datetime(DEMO_DAY.year, DEMO_DAY.month, DEMO_DAY.day, 11, 45, tzinfo=SGT)
    starting = [DEMO_LESSONS[1]]
    nudge = reminders.nudge_text(starting, now, previous=DEMO_LESSONS[0])
    return [
        ("👀 <b>Demo</b> · here's what a day looks like (sample timetable)\n\n"
         "<i>At 8am on days you have classes:</i>\n\n" + morning, None),
        ("<i>15 min before each class:</i>\n\n" + nudge, venues.map_buttons(starting)),
    ]


SET_UP = (
    "🙌 <b>Want this for your own timetable?</b>\n\n"
    "1️⃣ Open <a href=\"https://nusmods.com/timetable/sem-2\">NUSMods</a> and plan your timetable\n"
    "2️⃣ Tap <b>Share/Sync</b> → <b>Copy link</b>\n"
    "3️⃣ Paste the link here"
)


def try_button() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("👀 Try a demo first", callback_data="demo")]])


async def show_demo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.callback_query:
        await update.callback_query.answer()
    chat = update.effective_chat.id
    for text, markup in demo_messages():
        await context.bot.send_message(chat, text, parse_mode=ParseMode.HTML,
                                       disable_web_page_preview=True, reply_markup=markup)
    await context.bot.send_message(chat, SET_UP, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


PRIVACY_TEXT = (
    "🔒 <b>Privacy</b>\n\n"
    "<b>What I save</b>\n"
    "• Your classes from your NUSMods link (module, class, time, venue)\n"
    "• Things you add with /add, and your settings\n"
    "• Your Telegram chat ID, so I know where to send reminders\n"
    "• The date you last used me (only to count active users)\n\n"
    "<b>What I don't</b>\n"
    "• No name, phone number, email or chat messages\n"
    "• Nothing is shared or sold, ever\n"
    "<i>(If you send /feedback, the developer sees it with your Telegram name, so they can reply.)</i>\n\n"
    "<b>Deleting</b>\n"
    "/clear deletes everything right away. Nightly backups are overwritten within 7 days.\n\n"
    "<i>Unofficial bot built on the NUSMods API. Not affiliated with NUS or NUSMods.</i>\n"
    "The code is public: <a href=\"https://github.com/Jeevstar/nusmods-bot\">GitHub</a>"
)


async def privacy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(PRIVACY_TEXT, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


def handlers() -> list:
    return [
        CommandHandler("demo", show_demo),
        CallbackQueryHandler(show_demo, pattern=r"^demo$"),
        CommandHandler("privacy", privacy),
    ]
