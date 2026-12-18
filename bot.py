"""Unofficial NUSMods Telegram bot (not affiliated with NUS or NUSMods)."""

import asyncio
import logging
import os
import re
from datetime import date, datetime, timedelta
from datetime import time as dtime
from html import escape
from urllib.parse import urlencode

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.constants import ChatType, ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

import addflow
import admin
import changes
import community
import db
import demo
import exams
import keyboards
import nusmods
import reminders
import schedule
import weekly
from config import SEMESTER_START, SGT

# Read TELEGRAM_BOT_TOKEN from the .env file into environment variables.
load_dotenv()
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

# Print what the bot is doing to the terminal, so you can see errors.
logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
# The HTTP library logs every request (and the URL contains your token), so keep it quiet.
logging.getLogger("httpx").setLevel(logging.WARNING)
# The scheduler logs every run of the every-minute job; only show its problems.
logging.getLogger("apscheduler").setLevel(logging.WARNING)
log = logging.getLogger(__name__)

HOW_TO_IMPORT = demo.HOW_TO_IMPORT  # the setup steps (one copy, in demo.py)

HELP_TEXT = (
    "<b>📅 Your schedule</b>\n"
    "/today · /tomorrow · /week\n"
    "/next: your next class and where it is\n"
    "<i>Use the buttons under each message to flip between days and weeks.</i>\n\n"
    "<b>➕ Changes and deadlines</b>\n"
    "/add: extra class, deadline, or a cancelled class\n"
    "/events: see or delete what you've added\n\n"
    "<b>☀️ Morning message</b>\n"
    "/notify: see your settings\n"
    "/notify 07:30: change the time\n"
    "/notify off · /notify on\n"
    "/notify test: preview it now\n\n"
    "<b>⏰ Before-class reminder</b>\n"
    "/nudge: see your settings\n"
    "/nudge 10: remind me 10 min before\n"
    "/nudge off · /nudge on\n\n"
    "<b>🗓️ Sunday preview</b>\n"
    "/weekly: your week ahead, every Sunday 8pm\n"
    "/weekly off · /weekly on · /weekly test\n\n"
    "<b>🔔 Automatic</b>\n"
    "If NUSMods changes your class's room or time, I'll tell you and update your schedule.\n\n"
    "<b>📚 Modules</b>\n"
    "/mymodules: your saved modules\n"
    "/module CS1010: look up any module\n\n"
    "<b>⚙️ Setup</b>\n"
    "Paste your NUSMods link any time to update your timetable (your deadlines stay).\n"
    "/demo: see a sample day\n"
    "/privacy: what I save\n"
    "/clear: delete everything I saved about you\n\n"
    "<b>💬 Talk to us</b>\n"
    "/feedback: bugs, ideas, anything\n"
    "/updates off: no news about new features\n\n"
    "<i>Unofficial bot built on the NUSMods API. Not affiliated with NUS or NUSMods.</i>"
)


def today_sg() -> date:
    """Today's date in Singapore, wherever the bot is running."""
    return datetime.now(SGT).date()


async def reply(update: Update, text: str, markup=None) -> Message:
    """Send an HTML message (bold, links...) without big link previews.

    Any message with the setup steps automatically gets an [🌐 Open NUSMods] button.
    """
    if markup is None and HOW_TO_IMPORT in text:
        markup = demo.setup_buttons(demo=False)
    return await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, disable_web_page_preview=True, reply_markup=markup
    )


def load_timetable(chat_id: int):
    """(lessons, sem_start), or a message explaining what's missing."""
    saved = db.get_timetable(chat_id)
    if saved is None:
        return "I don't have your timetable yet. Here's how to add it:\n\n" + HOW_TO_IMPORT
    semester, lessons = saved
    sem_start = SEMESTER_START.get(semester)
    if sem_start is None:
        return "I don't know the dates for that semester yet."
    return lessons, sem_start


# ---------- Building schedule messages (text + buttons) ----------


def render_day(chat_id: int, lessons: list[dict], sem_start: date, day: date):
    day_events = db.get_events(chat_id, day.isoformat())
    return schedule.format_day(lessons, day, sem_start, day_events), keyboards.day_buttons(day)


def render_week(chat_id: int, lessons: list[dict], sem_start: date, any_day: date):
    monday = schedule.week_monday(any_day)
    sunday = monday + timedelta(days=6)
    if sunday < sem_start and not db.get_events(chat_id, monday.isoformat(), sunday.isoformat()):
        # The semester hasn't started by then, so show the whole timetable instead.
        text = (
            f"🗓️ <b>Your timetable</b> · starts {sem_start:%a} {sem_start.day} {sem_start:%b}\n\n"
            + schedule.format_timetable(lessons)
        )
        return text, keyboards.timetable_buttons(sem_start)
    week_events = db.get_events(chat_id, monday.isoformat(), sunday.isoformat())
    return schedule.format_week(lessons, monday, sem_start, week_events), keyboards.week_buttons(monday)


async def show_day(update: Update, day: date) -> None:
    loaded = load_timetable(update.effective_chat.id)
    if isinstance(loaded, str):
        await reply(update, loaded)
        return
    lessons, sem_start = loaded
    await reply(update, *render_day(update.effective_chat.id, lessons, sem_start, day))


# ---------- Commands ----------


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    name = escape(update.effective_user.first_name or "there")
    chat_id = update.effective_chat.id
    if db.get_timetable(chat_id) is not None:
        text = f"👋 <b>Welcome back, {name}!</b>"
        # Reminders get switched off if someone blocks the bot. If they're back, say so.
        off = []
        if not db.get_notify_settings(chat_id)[0]:
            off.append("morning messages (/notify on)")
        if not db.get_nudge_minutes(chat_id):
            off.append("before-class reminders (/nudge on)")
        if off:
            text += "\n\n🔕 Your " + " and ".join(off) + " are off."
        await reply(update, text, keyboards.main_menu())
        await show_day(update, today_sg())
        return
    await reply(
        update,
        f"👋 <b>Hi {name}!</b>\n\n"
        "I make sure you never miss a class: your schedule every morning, and a reminder "
        "just before each class with where it is.\n\n"
        "<b>Set up in 30 seconds:</b>\n"
        f"{HOW_TO_IMPORT}\n\n"
        "<i>Unofficial bot built on the NUSMods API. Not affiliated with NUS or NUSMods.</i> /privacy",
        demo.setup_buttons(),
    )


EXAMS_HELP = (
    "<b>📝 Exams</b>\n"
    "/exams: countdown to your finals and tests, with clash check\n"
    "Add midterms and quizzes with /add → 🧪 Test. I'll remind you a week before and the night before.\n\n"
)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = HELP_TEXT
    if exams.enabled_for(update.effective_chat.id):  # hidden until the owner switches it on
        text = text.replace("<b>☀️ Morning message</b>", EXAMS_HELP + "<b>☀️ Morning message</b>")
    await reply(update, text, keyboards.main_menu())


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await show_day(update, today_sg())


async def tomorrow(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await show_day(update, today_sg() + timedelta(days=1))


async def next_class(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/next or the ⏭ button: the class happening now (if any) and the next one."""
    loaded = load_timetable(update.effective_chat.id)
    if isinstance(loaded, str):
        await reply(update, loaded)
        return
    lessons, sem_start = loaded
    now = datetime.now(SGT)
    events = db.get_events(
        update.effective_chat.id, now.date().isoformat(), (now.date() + timedelta(days=150)).isoformat()
    )
    current, upcoming = schedule.find_now_and_next(lessons, events, now, sem_start)
    await reply(update, schedule.format_now_and_next(current, upcoming, now))


async def week(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    loaded = load_timetable(update.effective_chat.id)
    if isinstance(loaded, str):
        await reply(update, loaded)
        return
    lessons, sem_start = loaded
    await reply(update, *render_week(update.effective_chat.id, lessons, sem_start, today_sg()))


async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A schedule button was tapped: edit the message to show that day or week."""
    query = update.callback_query
    await query.answer()  # stops the button's loading spinner

    loaded = load_timetable(update.effective_chat.id)
    if isinstance(loaded, str):
        await query.edit_message_text(loaded, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
        return
    lessons, sem_start = loaded

    kind, _, value = (query.data or "").partition(":")
    day = today_sg() if value == "today" else date.fromisoformat(value)
    chat_id = update.effective_chat.id
    if kind == "week":
        text, markup = render_week(chat_id, lessons, sem_start, day)
    else:
        text, markup = render_day(chat_id, lessons, sem_start, day)

    try:
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, disable_web_page_preview=True, reply_markup=markup
        )
    except BadRequest as error:
        # Tapping "Today" while already on today: nothing changed, which is fine.
        if "not modified" not in str(error).lower():
            raise


async def module_info(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/module CS1010 → title, units, faculty and exam dates."""
    if not context.args:  # tapped in the "/" menu: ask, and their next message is the answer
        community.wait_for(context, "module")
        await reply(update, "📘 Which module? Type its code, like <code>CS1010</code>", community.NEVER_MIND)
        return
    await look_up_module(update, context.args[0])


async def look_up_module(update: Update, code: str) -> None:
    code = "".join(code.split()).upper()[:20]  # "cs 1010" works too
    if not (code.isascii() and code.isalnum() and any(c.isdigit() for c in code)):
        await reply(update, f"🤔 <b>{escape(code)}</b> doesn't look like a module code. Try like /module CS1010")
        return
    try:
        module = await nusmods.fetch_module(code)
    except nusmods.ModuleNotFound:
        await reply(update, f"🤔 I couldn't find <b>{escape(code)}</b> on NUSMods this year.")
        return

    lines = [
        f"📘 <b>{escape(module['moduleCode'])}</b> {escape(module['title'])}",
        f"{escape(str(module['moduleCredit']))} Units · {escape(module.get('faculty', ''))}",
        "",
        "📝 <b>Final exams</b>",
    ]
    for sem in module.get("semesterData", []):
        if sem.get("examDate"):
            exam = datetime.fromisoformat(sem["examDate"].replace("Z", "+00:00")).astimezone(SGT)
            lines.append(f"Sem {sem['semester']}: {exam:%a} {exam.day} {exam:%b %Y}, {exam:%I:%M %p}")
        else:
            lines.append(f"Sem {sem['semester']}: no final exam")
    lines += ["", f'<a href="https://nusmods.com/courses/{escape(module["moduleCode"])}">View on NUSMods →</a>']
    await reply(update, "\n".join(lines))


def current_semester(today: date) -> int:
    """The semester people should be planning now: the latest one starting within ~2 months."""
    soon = today + timedelta(days=60)
    started = [sem for sem, start in SEMESTER_START.items() if start <= soon]
    return max(started, key=lambda sem: SEMESTER_START[sem]) if started else min(SEMESTER_START)


SHARE_TEXT = "This bot sends me my NUS classes every morning and reminds me before each one, with the venue 📍"


def share_url(bot_username: str) -> str:
    """Opens Telegram's "send to..." picker with a ready-made message about the bot."""
    return "https://t.me/share/url?" + urlencode({"url": f"https://t.me/{bot_username}", "text": SHARE_TEXT})


def semester_problem(semester: int, today: date) -> str | None:
    """Why a shared timetable shouldn't be saved, or None if it's fine.

    Special Terms aren't supported, and a semester that's already over (usually
    NUSMods showing the last tab you opened) would replace the one you need.
    """
    if semester not in SEMESTER_START:
        return "😕 <b>That's a Special Term timetable.</b> I only do Semester 1 and 2 for now."
    current = current_semester(today)
    if SEMESTER_START[semester] < SEMESTER_START[current]:
        return (
            f"⚠️ <b>That's your Semester {semester} timetable, which has finished!</b>\n"
            f"On NUSMods, switch to <b>Sem {current}</b> at the top, then share that link. "
            "<i>(I didn't save this one, so nothing changed.)</i>"
        )
    return None


async def not_understood(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A message the bot has no handler for. Guide the person instead of staying silent."""
    if db.get_timetable(update.effective_chat.id) is None:
        await reply(
            update,
            "👋 To get started, send me your NUSMods timetable:\n\n" + HOW_TO_IMPORT,
            demo.setup_buttons(),
        )
        return
    await reply(
        update,
        "🤔 Not sure what you mean. Tap a button below, or see /help.\n\n"
        "<i>Changed your timetable? Just paste your new NUSMods link.</i>",
        keyboards.main_menu(),
    )


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, "🤔 I don't know that command. Here's what I can do: /help")


async def got_picture(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """People often send a screenshot of their timetable. Explain what to send instead."""
    await reply(
        update,
        "📸 I can't read screenshots, but your NUSMods <b>link</b> has everything I need:\n\n" + HOW_TO_IMPORT,
    )


def private_chat_button(bot_username: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("💬 Chat with me", url=f"https://t.me/{bot_username}")]])


GROUP_TEXT = (
    "👋 I only work in a private chat, so your timetable and reminders stay yours "
    "(and this group doesn't get everyone's reminders)."
)


async def gatekeeper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs before every other handler (group -3).

    - Edited messages are ignored (editing an old message shouldn't re-run it).
    - In groups and channels the bot does nothing except point people to a private chat,
      and only when they talk to it directly, so it never spams a group.
    Raising ApplicationHandlerStop stops all later handlers for this update.
    """
    if update.edited_message or update.edited_channel_post or update.channel_post:
        raise ApplicationHandlerStop
    chat = update.effective_chat
    if chat is None or chat.type == ChatType.PRIVATE:
        return  # normal: carry on to the real handlers

    username = context.bot.username
    if update.my_chat_member:  # someone added the bot to a group: say hi once
        if update.my_chat_member.new_chat_member.status in ("member", "administrator"):
            await context.bot.send_message(chat.id, GROUP_TEXT, reply_markup=private_chat_button(username))
    elif update.callback_query:
        await update.callback_query.answer("Open a private chat with me to use this.", show_alert=True)
    elif (message := update.effective_message) and message.text:
        replied_to_me = (
            message.reply_to_message is not None
            and message.reply_to_message.from_user is not None
            and message.reply_to_message.from_user.id == context.bot.id
        )
        if f"@{username}".lower() in message.text.lower() or replied_to_me:
            await message.reply_text(GROUP_TEXT, reply_markup=private_chat_button(username))
    raise ApplicationHandlerStop


def kept_events_note(chat_id: int, modules: list[str]) -> str:
    """After a (re-)import: say that added things were kept, and flag ones for modules no longer taken."""
    today = datetime.now(SGT).date()
    upcoming = db.get_events(chat_id, today.isoformat(), (today + timedelta(days=200)).isoformat())
    if not upcoming:
        return ""
    note = f"\n\n📌 Your {len(upcoming)} added {'thing is' if len(upcoming) == 1 else 'things are'} kept (/events)"
    # Only module codes (like CS1231S) can be "dropped"; names like "CCA" never are.
    dropped = sorted({
        e["module"] for e in upcoming
        if nusmods.MODULE_CODE.match(e["module"]) and e["module"] not in modules
    })
    if dropped:
        note += f"\n🤔 Some are for mods not in your timetable anymore: {escape(', '.join(dropped))}. Delete them in /events if you dropped them."
    return note


async def import_timetable(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/import <link>, or just pasting a NUSMods link."""
    # Find the link anywhere in the message, e.g. "here's mine: https://nusmods.com/..."
    match = re.search(r"\S*nusmods\.\S+", update.effective_message.text or "")
    if not match:
        await reply(update, "Paste your NUSMods share link here:\n\n" + HOW_TO_IMPORT)
        return
    # Punctuation around the link isn't part of it: "(https://...LEC:1)." would
    # otherwise make the last class number "1)." and that class would go missing.
    link = match.group(0).strip("()[]<>\"'.,;!?")
    if not link.startswith("http"):
        link = "https://" + link

    status = await reply(update, "⏳ Reading your timetable…")
    try:
        semester, lessons, not_found, no_classes = await nusmods.build_timetable(link)
    except nusmods.BadShareLink as error:
        await status.edit_text(
            f"😕 {escape(str(error))}\n\n<b>Here's how to get the right one:</b>\n{HOW_TO_IMPORT}",
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
            reply_markup=demo.setup_buttons(demo=False),
        )
        return

    if problem := semester_problem(semester, today_sg()):
        # Don't save it: it would replace the timetable they actually need.
        await status.edit_text(
            problem + "\n\n" + HOW_TO_IMPORT,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
            reply_markup=demo.setup_buttons(demo=False),
        )
        return

    if not lessons:
        await status.edit_text(
            "😕 I couldn't find any classes in that link. Did you pick your lesson slots on NUSMods?"
        )
        return

    chat_id = update.effective_chat.id
    db.save_timetable(chat_id, semester, lessons)
    modules = sorted({lesson["module"] for lesson in lessons})
    enabled, time = db.get_notify_settings(chat_id)

    text = (
        f"✅ <b>Timetable saved!</b>\n"
        f"Semester {semester} · {len(modules)} modules\n"
        f"{' · '.join(f'<b>{escape(m)}</b>' for m in modules)}\n\n"
    )
    if enabled:
        text += f"☀️ Morning message at <b>{time}</b> on days you have classes (/notify)\n"
    else:
        text += "🔕 Morning messages are off (/notify on)\n"
    nudge_minutes = db.get_nudge_minutes(chat_id)
    if nudge_minutes:
        text += f"⏰ Reminder <b>{nudge_minutes} min</b> before each class (/nudge)"
    else:
        text += "🔕 Before-class reminders are off (/nudge on)"
    if not_found:
        text += f"\n\n⚠️ Couldn't find these on NUSMods: {escape(', '.join(not_found))}"
    if no_classes:
        text += (
            f"\n\nℹ️ No classes found for {escape(', '.join(no_classes))}, so they won't show in your schedule. "
            "That's normal for project or online-only mods. If it should have classes, pick them on NUSMods and share again."
        )
    text += kept_events_note(chat_id, modules)

    buttons = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📅 Today", callback_data="day:today"),
                InlineKeyboardButton("🗓️ My week", callback_data="week:today"),
            ],
            [InlineKeyboardButton("📤 Tell a friend", url=share_url(context.bot.username))],
        ]
    )
    await status.edit_text(text, parse_mode=ParseMode.HTML, reply_markup=buttons)
    # The bottom menu can't be attached to an edited message, so it comes in its own short one.
    await reply(update, "👇 Your shortcut buttons are below. Tap them anytime!", keyboards.main_menu())


async def my_modules(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    loaded = load_timetable(update.effective_chat.id)
    if isinstance(loaded, str):
        await reply(update, loaded)
        return
    lessons, _ = loaded
    codes = sorted({lesson["module"] for lesson in lessons})
    # Look up titles (usually already cached from the import, so this is quick).
    modules = await asyncio.gather(*(nusmods.fetch_module(c) for c in codes), return_exceptions=True)
    lines = ["📚 <b>Your modules</b>", ""]
    for code, module in zip(codes, modules):
        if isinstance(module, dict):
            lines.append(f"• <b>{escape(code)}</b> {escape(module['title'])} ({module['moduleCredit']} Units)")
        else:
            lines.append(f"• <b>{escape(code)}</b>")
    lines += ["", "<i>Paste a new NUSMods link any time to update.</i>"]
    await reply(update, "\n".join(lines))


async def notify(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/notify (show settings), /notify on, /notify off, /notify 07:30, /notify test"""
    chat_id = update.effective_chat.id
    settings = db.get_notify_settings(chat_id)
    if settings is None:
        await reply(update, "Add your timetable first, then I can message you each morning:\n\n" + HOW_TO_IMPORT)
        return

    arg = context.args[0].lower() if context.args else ""
    if arg == "off":
        db.set_notify(chat_id, enabled=False)
        await reply(update, "🔕 Morning messages are <b>off</b>. Turn them back on with /notify on.")
    elif arg == "test":
        await send_test_morning(update)
    elif arg == "on":
        db.set_notify(chat_id, enabled=True)
        await reply(update, f"🔔 Morning messages are <b>on</b>, at <b>{settings[1]}</b> on days you have classes.")
    elif arg:
        time = reminders.parse_time(arg)
        if time is None:
            await reply(update, "🤔 I didn't get that time. Use 24-hour format, like <code>/notify 07:30</code>")
            return
        db.set_notify(chat_id, enabled=True, time=time)
        await reply(update, f"✅ Done! I'll message you at <b>{time}</b> on days you have classes.")
    else:
        enabled, time = settings
        status = f"✅ <b>On</b>, at {time} on days you have classes" if enabled else "🔕 <b>Off</b>"
        await reply(
            update,
            f"☀️ <b>Morning message</b>\n{status}\n"
            "<i>Early class? It comes an hour before your first class instead.</i>\n\n"
            "<code>/notify 07:30</code>: change the time\n"
            "<code>/notify off</code>: turn off\n"
            "<code>/notify on</code>: turn on\n"
            "<code>/notify test</code>: preview it now",
        )


DEFAULT_NUDGE_MINUTES = 15


async def nudge(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/nudge (show settings), /nudge on, /nudge off, /nudge 10"""
    chat_id = update.effective_chat.id
    minutes = db.get_nudge_minutes(chat_id)
    if minutes is None:
        await reply(update, "Add your timetable first, then I can remind you before each class:\n\n" + HOW_TO_IMPORT)
        return

    arg = context.args[0].lower().removesuffix("min").removesuffix("m") if context.args else ""
    if arg == "off":
        db.set_nudge_minutes(chat_id, 0)
        await reply(update, "🔕 Before-class reminders are <b>off</b>. Turn them back on with /nudge on.")
    elif arg == "on":
        db.set_nudge_minutes(chat_id, DEFAULT_NUDGE_MINUTES)
        await reply(update, f"⏰ Reminders are <b>on</b>, <b>{DEFAULT_NUDGE_MINUTES} min</b> before each class.")
    elif arg:
        if not arg.isdigit() or not 1 <= int(arg) <= 120:
            await reply(update, "🤔 Give me a number of minutes from 1 to 120, like <code>/nudge 10</code>")
            return
        db.set_nudge_minutes(chat_id, int(arg))
        await reply(update, f"✅ Done! I'll remind you <b>{int(arg)} min</b> before each class.")
    else:
        status = f"✅ <b>On</b>, {minutes} min before each class" if minutes else "🔕 <b>Off</b>"
        await reply(
            update,
            f"⏰ <b>Before-class reminder</b>\n{status}\n\n"
            "<code>/nudge 10</code>: remind me 10 min before\n"
            "<code>/nudge off</code>: turn off\n"
            "<code>/nudge on</code>: turn on (15 min)",
        )


async def weekly_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/weekly (show), /weekly on, /weekly off, /weekly test"""
    chat_id = update.effective_chat.id
    enabled = db.get_weekly(chat_id)
    if enabled is None:
        await reply(update, "Add your timetable first, then I can preview your week every Sunday:\n\n" + HOW_TO_IMPORT)
        return

    arg = context.args[0].lower() if context.args else ""
    if arg == "off":
        db.set_weekly(chat_id, False)
        await reply(update, "🔕 Sunday previews are <b>off</b>. Turn them back on with /weekly on.")
    elif arg == "on":
        db.set_weekly(chat_id, True)
        await reply(update, f"🔔 Sunday previews are <b>on</b>, every Sunday at <b>{weekly.SEND_AT}</b>.")
    elif arg == "test":
        semester, lessons = db.get_timetable(chat_id)
        sem_start = SEMESTER_START.get(semester, today_sg())
        monday = max(weekly.next_monday(today_sg()), sem_start)
        text = await weekly.user_preview(chat_id, semester, lessons, monday)
        if text is None:
            await reply(update, "Nothing on that week, so no preview would be sent.")
            return
        await reply(
            update,
            f"🧪 <i>Preview of the Sunday message before {monday:%a} {monday.day} {monday:%b}:</i>\n\n{text}",
            weekly.week_button(monday),
        )
    else:
        status = f"✅ <b>On</b>, every Sunday at {weekly.SEND_AT}" if enabled else "🔕 <b>Off</b>"
        await reply(
            update,
            f"🗓️ <b>Sunday week preview</b>\n{status}\n\n"
            "<code>/weekly off</code>: turn off\n"
            "<code>/weekly on</code>: turn on\n"
            "<code>/weekly test</code>: preview it now",
        )


async def send_test_morning(update: Update) -> None:
    """Send the morning message for the user's next day with classes, right now."""
    loaded = load_timetable(update.effective_chat.id)
    if isinstance(loaded, str):
        await reply(update, loaded)
        return
    lessons, sem_start = loaded
    day = reminders.next_class_day(lessons, today_sg(), sem_start)
    if day is None:
        await reply(update, "I couldn't find any upcoming classes in your timetable.")
        return
    chat_id = update.effective_chat.id
    day_events = db.get_events(chat_id, day.isoformat())
    countdown = None
    if exams.enabled_for(chat_id):
        week_ahead = db.get_events(chat_id, day.isoformat(), (day + timedelta(days=7)).isoformat())
        countdown = reminders.test_countdown([e for e in week_ahead if e["kind"] == "test"], day)
    await reply(
        update,
        f"🧪 <i>Preview of your message on {day:%a} {day.day} {day:%b}:</i>\n\n"
        + reminders.morning_text(lessons, day, sem_start, day_events, countdown=countdown),
        keyboards.day_buttons(day),
    )


async def clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if db.delete_user(update.effective_chat.id):
        await reply(update, "🗑️ Done. I've deleted your saved timetable and settings.")
    else:
        await reply(update, "I didn't have anything saved for you.")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """If anything crashes, log it and tell the user instead of going silent."""
    log.error("Error while handling an update", exc_info=context.error)
    await admin.alert(context.bot, f"{type(context.error).__name__}: {context.error}")
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(
            "😵 Sorry, something went wrong on my side (NUSMods may be down). Please try again later."
        )


async def set_up_profile(app: Application) -> None:
    """Runs once at startup: the "/" command menu and the bot's profile text."""
    await app.bot.set_my_commands(keyboards.commands(exams=exams.enabled()))
    # Shown on the bot's profile and in search results (max 120 characters).
    await app.bot.set_my_short_description(
        "Never miss an NUS class: morning schedule + reminders before each class. Unofficial."
    )
    # Shown in an empty chat before the user taps Start (max 512 characters).
    await app.bot.set_my_description(
        "👋 I send NUS students their classes every morning.\n\n"
        "📅 Today's classes, times and venues\n"
        "🗓️ Your whole week at a glance\n"
        "☀️ A morning message on days you have classes\n"
        "⏰ A reminder 15 min before each class\n\n"
        "Just paste your NUSMods timetable link to start.\n\n"
        "Unofficial. Not affiliated with NUS or NUSMods."
    )
    await admin.announce_start(app.bot)


def main() -> None:
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and add your token.")

    app = Application.builder().token(TOKEN).post_init(set_up_profile).build()
    # Lower groups run first. -3: private chats only, and edited messages are ignored.
    app.add_handler(TypeHandler(Update, gatekeeper), group=-3)
    # -2: notes the date a user was last active.
    app.add_handler(community.activity_tracker(), group=-2)
    # -1: answers to a question the bot just asked (/feedback, /module, replying to feedback).
    app.add_handler(community.answers(look_up_module), group=-1)
    # /add goes first, so while someone is mid-/add their typed answers go to it.
    app.add_handler(addflow.add_conversation(on_link=import_timetable))
    for handler in addflow.events_handlers():
        app.add_handler(handler)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("module", module_info))
    app.add_handler(CommandHandler("import", import_timetable))
    app.add_handler(CommandHandler("today", today))
    app.add_handler(CommandHandler("tomorrow", tomorrow))
    app.add_handler(CommandHandler("week", week))
    app.add_handler(CommandHandler("mymodules", my_modules))
    app.add_handler(CommandHandler("notify", notify))
    app.add_handler(CommandHandler("nudge", nudge))
    app.add_handler(CommandHandler("weekly", weekly_command))
    app.add_handler(CommandHandler("next", next_class))
    for handler in community.handlers():  # /feedback /reply /broadcast /updates
        app.add_handler(handler)
    for handler in demo.handlers():  # /demo, the "Try a demo" button, /privacy
        app.add_handler(handler)
    for handler in exams.handlers():  # /exams, owner /feature
        app.add_handler(handler)
    # The bottom menu buttons send their text; map each one to its command.
    for label, handler in (
        (keyboards.BTN_TODAY, today),
        (keyboards.BTN_NEXT, next_class),
        (keyboards.BTN_WEEK, week),
        (keyboards.BTN_HELP, help_command),
    ):
        app.add_handler(MessageHandler(filters.Regex(f"^{re.escape(label)}$"), handler))
    app.add_handler(CommandHandler("clear", clear))
    for handler in admin.handlers():  # owner-only: /status /logs /restart /update
        app.add_handler(handler)
    app.add_handler(CallbackQueryHandler(on_button, pattern=r"^(day|week):"))
    # A plain message containing a NUSMods timetable link (full or shortened) counts as /import.
    app.add_handler(
        MessageHandler(
            filters.TEXT & filters.Regex(r"(?i)nusmods\.com/timetable/|shorten\.nusmods\.com"), import_timetable
        )
    )
    # Anything else: never stay silent (silence feels broken). These go last.
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, got_picture))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, not_understood))
    app.add_handler(MessageHandler(filters.COMMAND, unknown_command))
    # Stickers, voice notes, files...: same friendly answer as text it doesn't understand.
    app.add_handler(MessageHandler(~filters.TEXT & ~filters.StatusUpdate.ALL, not_understood))
    app.add_error_handler(on_error)

    # Every minute, check whose morning message is due. Checking often (instead of
    # one job per user) means new users and changed times just work, even after a restart.
    app.job_queue.run_repeating(reminders.every_minute, interval=60, first=5)
    app.job_queue.run_daily(reminders.nightly_backup, time=dtime(4, 0, tzinfo=SGT))
    # 3am: re-check everyone's classes on NUSMods and tell them about room/time changes.
    app.job_queue.run_daily(changes.nightly_check, time=dtime(3, 0, tzinfo=SGT))

    # Polling = keep asking Telegram "any new messages?" Runs until you press Ctrl+C.
    app.run_polling()


if __name__ == "__main__":
    main()
