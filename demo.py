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


NUSMODS_URL = "https://nusmods.com/timetable/sem-2"

# The setup steps, used everywhere the bot asks for a timetable. Button names match
# NUSMods' own (its Share/Sync box has a "Telegram" button that sends the link to a chat).
HOW_TO_IMPORT = (
    f"1️⃣ Open <a href=\"{NUSMODS_URL}\">NUSMods</a> and pick your Sem 2 classes\n"
    "2️⃣ Tap <b>Share/Sync</b> (at the top of your timetable)\n"
    "3️⃣ Tap <b>Telegram</b> → choose <b>NUSMods Helper</b> → Send ✅\n"
    "<i>Or tap the copy button next to the link, and paste it here.</i>"
)

SET_UP = "🙌 <b>Want this for your own timetable?</b>\n\n" + HOW_TO_IMPORT


def setup_buttons(demo: bool = True) -> InlineKeyboardMarkup:
    """[🌐 Open NUSMods] (and [👀 Try a demo first]) under setup instructions."""
    row = [InlineKeyboardButton("🌐 Open NUSMods", url=NUSMODS_URL)]
    if demo:
        row.append(InlineKeyboardButton("👀 Try a demo first", callback_data="demo"))
    return InlineKeyboardMarkup([row])


def try_button() -> InlineKeyboardMarkup:
    return setup_buttons()


async def show_demo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.callback_query:
        await update.callback_query.answer()
    chat = update.effective_chat.id
    for text, markup in demo_messages():
        await context.bot.send_message(chat, text, parse_mode=ParseMode.HTML,
                                       disable_web_page_preview=True, reply_markup=markup)
    await context.bot.send_message(
        chat, SET_UP, parse_mode=ParseMode.HTML, disable_web_page_preview=True, reply_markup=setup_buttons(demo=False)
    )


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
    "<i>Unofficial bot built on the NUSMods API. Not affiliated with NUS or NUSMods.</i>"
)


async def privacy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(PRIVACY_TEXT, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


def handlers() -> list:
    return [
        CommandHandler("demo", show_demo),
        CallbackQueryHandler(show_demo, pattern=r"^demo$"),
        CommandHandler("privacy", privacy),
    ]
