"""Unofficial NUSMods Telegram bot (not affiliated with NUS or NUSMods)."""

import logging
import os
import re
from datetime import datetime, timedelta

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

import db
import nusmods
import reminders
import schedule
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

HELP_TEXT = (
    "Here's what I can do:\n\n"
    "/import <link> - save your timetable from a NUSMods share link\n"
    "/today - your lessons today\n"
    "/tomorrow - your lessons tomorrow\n"
    "/week - your lessons this week\n"
    "/mymodules - the modules I have saved for you\n"
    "/notify - morning message settings (e.g. /notify 07:30, /notify off)\n"
    "/module CS1010 - info about any module\n"
    "/clear - delete everything I saved about you\n\n"
    "To get your link: open nusmods.com → Timetable → Share/Sync → Copy link. "
    "You can also just paste the link here without /import."
)


def today_sg():
    """Today's date in Singapore, wherever the bot is running."""
    return datetime.now(SGT).date()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    name = update.effective_user.first_name
    await update.message.reply_text(
        f"Hi {name}! I'm an unofficial NUSMods bot.\n"
        "Send me your NUSMods timetable link and I'll tell you your classes each day.\n\n"
        + HELP_TEXT
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT)


async def module_info(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/module CS1010 → title, credits, faculty and exam dates."""
    if not context.args:
        await update.message.reply_text("Which module? For example: /module CS1010")
        return
    code = context.args[0].upper()
    try:
        module = await nusmods.fetch_module(code)
    except nusmods.ModuleNotFound:
        await update.message.reply_text(f"I couldn't find {code} on NUSMods this year.")
        return

    lines = [
        f"{module['moduleCode']} {module['title']}",
        f"{module['moduleCredit']} Units · {module.get('faculty', '')}",
    ]
    for sem in module.get("semesterData", []):
        if sem.get("examDate"):
            exam = datetime.fromisoformat(sem["examDate"].replace("Z", "+00:00")).astimezone(SGT)
            lines.append(f"Sem {sem['semester']} exam: {exam:%a %d %b %Y, %I:%M %p}")
        else:
            lines.append(f"Sem {sem['semester']}: no final exam")
    lines.append(f"https://nusmods.com/courses/{module['moduleCode']}")
    await update.message.reply_text("\n".join(lines))


async def import_timetable(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/import <link>, or just pasting a NUSMods link."""
    # Find the link anywhere in the message, e.g. "here's mine: https://nusmods.com/..."
    match = re.search(r"\S*nusmods\.\S+", update.message.text or "")
    if not match:
        await update.message.reply_text(
            "Send it like this: /import <your NUSMods share link>\n"
            "Get it from nusmods.com → Timetable → Share/Sync → Copy link."
        )
        return
    link = match.group(0)
    if not link.startswith("http"):
        link = "https://" + link

    await update.message.reply_text("Reading your timetable…")
    try:
        semester, lessons, not_found = await nusmods.build_timetable(link)
    except nusmods.BadShareLink as error:
        await update.message.reply_text(
            f"{error}\nIt should look like https://nusmods.com/timetable/sem-2/share?..."
        )
        return

    if not lessons:
        await update.message.reply_text(
            "I couldn't find any classes in that link. Did you pick your lesson slots on NUSMods?"
        )
        return

    db.save_timetable(update.effective_chat.id, semester, lessons)
    modules = sorted({lesson["module"] for lesson in lessons})
    enabled, time = db.get_notify_settings(update.effective_chat.id)
    morning = (
        f"I'll message you at {time} on days you have classes (change with /notify)."
        if enabled
        else "Morning messages are off (turn on with /notify on)."
    )
    reply = (
        f"Saved! Sem {semester}: {', '.join(modules)} ({len(lessons)} lesson slots).\n"
        f"Try /today or /week.\n\n{morning}"
    )
    if not_found:
        reply += f"\n\nI couldn't find these on NUSMods: {', '.join(not_found)}"
    await update.message.reply_text(reply)


async def _saved_timetable(update: Update):
    """Get the user's saved timetable, or tell them to import one first."""
    saved = db.get_timetable(update.effective_chat.id)
    if saved is None:
        await update.message.reply_text(
            "I don't have your timetable yet. Paste your NUSMods share link here first."
        )
        return None
    semester, lessons = saved
    sem_start = SEMESTER_START.get(semester)
    if sem_start is None:
        await update.message.reply_text("I don't know the dates for that semester yet.")
        return None
    return lessons, sem_start


def _starts_note(sem_start) -> str:
    return f"The semester starts on {sem_start:%a %d %b}. /week shows your full timetable."


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    saved = await _saved_timetable(update)
    if saved:
        lessons, sem_start = saved
        reply = schedule.format_day(lessons, today_sg(), sem_start)
        if today_sg() < sem_start:
            reply += "\n\n" + _starts_note(sem_start)
        await update.message.reply_text(reply)


async def tomorrow(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    saved = await _saved_timetable(update)
    if saved:
        lessons, sem_start = saved
        day = today_sg() + timedelta(days=1)
        reply = schedule.format_day(lessons, day, sem_start)
        if day < sem_start:
            reply += "\n\n" + _starts_note(sem_start)
        await update.message.reply_text(reply)


async def week(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    saved = await _saved_timetable(update)
    if saved:
        lessons, sem_start = saved
        if today_sg() < sem_start:
            # No "this week" yet, so show the whole timetable instead of empty days.
            await update.message.reply_text(
                f"Your timetable (semester starts {sem_start:%a %d %b}):\n\n"
                + schedule.format_timetable(lessons)
            )
        else:
            await update.message.reply_text(schedule.format_week(lessons, today_sg(), sem_start))


async def my_modules(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    saved = await _saved_timetable(update)
    if saved:
        lessons, _ = saved
        modules = sorted({lesson["module"] for lesson in lessons})
        await update.message.reply_text("Your modules:\n" + "\n".join(modules))


async def notify(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/notify (show settings), /notify on, /notify off, /notify 07:30"""
    chat_id = update.effective_chat.id
    settings = db.get_notify_settings(chat_id)
    if settings is None:
        await update.message.reply_text(
            "Import your timetable first (paste your NUSMods share link), then I can message you each morning."
        )
        return

    arg = context.args[0].lower() if context.args else ""
    if arg == "off":
        db.set_notify(chat_id, enabled=False)
        await update.message.reply_text("Morning messages are off. Turn them back on with /notify on.")
    elif arg == "test":
        await send_test_morning(update)
    elif arg == "on":
        db.set_notify(chat_id, enabled=True)
        await update.message.reply_text(f"Morning messages are on, at {settings[1]} on days you have classes.")
    elif arg:
        time = reminders.parse_time(arg)
        if time is None:
            await update.message.reply_text("I didn't get that time. Use 24-hour format, like /notify 07:30")
            return
        db.set_notify(chat_id, enabled=True, time=time)
        await update.message.reply_text(f"Done. I'll message you at {time} on days you have classes.")
    else:
        enabled, time = settings
        status = f"on, at {time}" if enabled else "off"
        await update.message.reply_text(
            f"Morning messages are {status}.\n\n"
            "/notify 07:30 - change the time\n/notify off - turn off\n/notify on - turn on\n"
            "/notify test - see a sample message now"
        )


async def send_test_morning(update: Update) -> None:
    """Send the morning message for the user's next day with classes, right now."""
    saved = await _saved_timetable(update)
    if not saved:
        return
    lessons, sem_start = saved
    day = reminders.next_class_day(lessons, today_sg(), sem_start)
    if day is None:
        await update.message.reply_text("I couldn't find any upcoming classes in your timetable.")
        return
    await update.message.reply_text(
        f"🧪 Test: this is what you'll get on {day:%a %d %b}:\n\n"
        + reminders.morning_text(lessons, day, sem_start)
    )


async def clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if db.delete_user(update.effective_chat.id):
        await update.message.reply_text("Done. I've deleted your saved timetable.")
    else:
        await update.message.reply_text("I didn't have anything saved for you.")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """If anything crashes, log it and tell the user instead of going silent."""
    log.error("Error while handling an update", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(
            "Sorry, something went wrong on my side (NUSMods may be down). Please try again later."
        )


def main() -> None:
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and add your token.")

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("module", module_info))
    app.add_handler(CommandHandler("import", import_timetable))
    app.add_handler(CommandHandler("today", today))
    app.add_handler(CommandHandler("tomorrow", tomorrow))
    app.add_handler(CommandHandler("week", week))
    app.add_handler(CommandHandler("mymodules", my_modules))
    app.add_handler(CommandHandler("notify", notify))
    app.add_handler(CommandHandler("clear", clear))
    # A plain message containing a NUSMods timetable link counts as /import.
    app.add_handler(
        MessageHandler(filters.TEXT & filters.Regex(r"nusmods\.com/timetable/"), import_timetable)
    )
    app.add_error_handler(on_error)

    # Every minute, check whose morning message is due. Checking often (instead of
    # one job per user) means new users and changed times just work, even after a restart.
    app.job_queue.run_repeating(reminders.send_morning_messages, interval=60, first=5)

    # Polling = keep asking Telegram "any new messages?" Runs until you press Ctrl+C.
    app.run_polling()


if __name__ == "__main__":
    main()
