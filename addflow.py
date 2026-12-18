"""/add: a short tap-through conversation to add an extra class, a deadline,
or mark a class as cancelled. Plus /events to see and delete what you added.

python-telegram-bot's ConversationHandler remembers which question each user
is on (the "state"), so their next tap or message goes to the right function.
What they've answered so far is kept in context.user_data["add"].
"""

import re
import warnings
from datetime import date, datetime, timedelta
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)
from telegram.warnings import PTBUserWarning

import db
import events
import exams
from config import SEMESTER_START, SGT
from keyboards import BTN_ADD, BTN_HELP, BTN_NEXT, BTN_TODAY, BTN_WEEK
from schedule import lesson_key, lessons_on

# The questions, in the order they can be asked.
TYPE, MODULE, MODULE_TEXT, TITLE, DATE, TIME, VENUE, CANCEL_DATE, CANCEL_PICK = range(9)

B = InlineKeyboardButton
NEVER_MIND = B("✖️ Never mind", callback_data="add:abort")


def _today() -> date:
    return datetime.now(SGT).date()


def _fmt_date(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def _hhmm(hhmm: str) -> str:
    return f"{hhmm[:2]}:{hhmm[2:]}"


async def safe_edit(query, text: str, markup=None) -> None:
    """Edit a message after a button tap. Tapping twice gives Telegram's
    "message is not modified" error, which just means nothing changed: ignore it."""
    try:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    except BadRequest as error:
        if "not modified" not in str(error).lower():
            raise


async def _ask(update: Update, text: str, buttons: list[list[InlineKeyboardButton]] | None = None) -> None:
    """Ask the next question: edit the message if a button was tapped, else send a new one."""
    markup = InlineKeyboardMarkup(buttons) if buttons else None
    if update.callback_query:
        await update.callback_query.answer()
        await safe_edit(update.callback_query, text, markup)
    else:
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


def _date_buttons() -> list[list[InlineKeyboardButton]]:
    today = _today()
    days = [today + timedelta(days=i) for i in range(7)]
    labels = ["Today", "Tomorrow"] + [_fmt_date(d) for d in days[2:]]
    buttons = [B(label, callback_data=f"add:date:{d.isoformat()}") for label, d in zip(labels, days)]
    rows = [buttons[0:2], buttons[2:4], buttons[4:7]]
    return rows + [[NEVER_MIND]]


DATE_HINT = "\n\n<i>…or type one, like</i> <code>20 Jan</code> <i>or</i> <code>fri</code>"


# ---------- Start ----------


async def start_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    saved = db.get_timetable(update.effective_chat.id)
    if saved is None:
        await update.effective_message.reply_text(
            "Add your timetable first (paste your NUSMods share link), then you can add extra classes and deadlines."
        )
        return ConversationHandler.END
    context.user_data["add"] = {"modules": sorted({lesson["module"] for lesson in saved[1]})}
    rows = [
        [B("⭐ Extra class", callback_data="add:type:class"), B("📝 Deadline", callback_data="add:type:deadline")],
        [B("🚫 Class cancelled", callback_data="add:type:cancel")],
        [NEVER_MIND],
    ]
    if exams.enabled_for(update.effective_chat.id):  # hidden until /exams is switched on
        rows[1].append(B("🧪 Test / Midterm", callback_data="add:type:test"))
    await _ask(update, "➕ <b>What do you want to add?</b>", rows)
    return TYPE


async def chose_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    kind = update.callback_query.data.split(":")[2]
    draft = context.user_data["add"]
    draft["kind"] = kind
    if kind == "cancel":
        await _ask(update, "🚫 <b>Which day is the class cancelled?</b>" + DATE_HINT, _date_buttons())
        return CANCEL_DATE

    modules = draft["modules"]
    rows = [
        [B(code, callback_data=f"add:mod:{code}") for code in modules[i : i + 3]]
        for i in range(0, len(modules), 3)
    ]
    rows.append([B("✏️ Other", callback_data="add:mod:__other"), NEVER_MIND])
    what = {"class": "extra class", "deadline": "deadline", "test": "test"}[kind]
    await _ask(update, f"Which module is the {what} for?", rows)
    return MODULE


# ---------- Module and title ----------


async def chose_module(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    code = update.callback_query.data.split(":", 2)[2]
    if code == "__other":
        await _ask(update, "Type the module code (or a short name, like <code>CCA</code>):")
        return MODULE_TEXT
    return await _after_module(update, context, code)


async def typed_module(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()[:20]
    return await _after_module(update, context, text.upper() if " " not in text else text)


async def _after_module(update: Update, context: ContextTypes.DEFAULT_TYPE, module: str) -> int:
    draft = context.user_data["add"]
    draft["module"] = module
    if draft["kind"] == "deadline":
        await _ask(update, f"📝 What's due for <b>{escape(module)}</b>? (e.g. <code>PS3</code>, <code>Lab report</code>)")
        return TITLE
    if draft["kind"] == "test":
        await _ask(
            update,
            f"🧪 <b>What kind of {escape(module)} test?</b>\n\n<i>Tap one, or type a name like</i> <code>Quiz 2</code>",
            [
                [B("Midterm", callback_data="add:title:Midterm"), B("Quiz", callback_data="add:title:Quiz"),
                 B("Test", callback_data="add:title:Test")],
                [NEVER_MIND],
            ],
        )
        return TITLE
    await _ask(update, f"⭐ <b>When is the extra {escape(module)} class?</b>" + DATE_HINT, _date_buttons())
    return DATE


async def typed_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """The deadline's or test's name, typed or (tests) tapped."""
    draft = context.user_data["add"]
    if update.callback_query:
        draft["title"] = update.callback_query.data.split(":", 2)[2]
    else:
        draft["title"] = update.message.text.strip()[:60]
    question = "🧪 <b>Which day is it?</b>" if draft["kind"] == "test" else "📅 <b>Which day is it due?</b>"
    await _ask(update, question + DATE_HINT, _date_buttons())
    return DATE


# ---------- Date ----------


async def _read_date(update: Update) -> date | None:
    """The date from a tapped button or typed text, or None (after telling the user why)."""
    if update.callback_query:
        return date.fromisoformat(update.callback_query.data.split(":")[2])
    picked = events.parse_date(update.message.text, _today())
    if picked is None:
        await update.message.reply_text("🤔 I didn't get that date. Try like 20 Jan, 20/1 or fri.")
        return None
    if picked < _today():
        await update.message.reply_text("That date has already passed. Pick today or later.")
        return None
    return picked


async def chose_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    picked = await _read_date(update)
    if picked is None:
        return DATE
    draft = context.user_data["add"]
    draft["date"] = picked.isoformat()
    if draft["kind"] == "deadline":
        await _ask(
            update,
            f"⏰ <b>What time on {_fmt_date(picked)}?</b>\n\n<i>Tap one, or type a time like</i> <code>17:00</code>",
            [
                [B("23:59", callback_data="add:time:2359"), B("12:00", callback_data="add:time:1200"),
                 B("09:00", callback_data="add:time:0900")],
                [NEVER_MIND],
            ],
        )
        return TIME
    if draft["kind"] == "test":
        await _ask(update, f"⏰ <b>What time on {_fmt_date(picked)}?</b>\n\nType it like <code>10:00-12:00</code>, or just <code>10:00</code>")
        return TIME
    await _ask(update, f"⏰ <b>What time on {_fmt_date(picked)}?</b>\n\nType it like <code>14:00-16:00</code>")
    return TIME


# ---------- Time and venue ----------


async def chose_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    draft = context.user_data["add"]
    if draft["kind"] == "deadline":
        if update.callback_query:
            due = update.callback_query.data.split(":")[2]
        else:
            due = events.parse_single_time(update.message.text)
            if due is None:
                await update.message.reply_text("🤔 I didn't get that time. Try like 23:59 or 5pm.")
                return TIME
        if draft["date"] == _today().isoformat() and due <= datetime.now(SGT).strftime("%H%M"):
            await update.effective_message.reply_text(
                f"⏰ {_hhmm(due)} today has already passed. Type a later time, or /cancel."
            )
            return TIME
        draft["start"] = due
        return await _save(update, context)

    typed = update.message.text if update.message else ""
    times = events.parse_time_range(typed) if typed else None
    if times is None and draft["kind"] == "test" and (single := events.parse_single_time(typed)):
        times = (single, None)  # tests don't need an end time
    if times is None:
        example = "10:00-12:00 or 10:00" if draft["kind"] == "test" else "14:00-16:00 or 2pm-4pm"
        await update.effective_message.reply_text(f"🤔 I didn't get that time. Try like {example}.")
        return TIME
    draft["start"], draft["end_time"] = times
    await _ask(
        update,
        "📍 <b>Where?</b> Type the venue (like <code>COM1-0206</code>), or skip.",
        [[B("Skip", callback_data="add:venue:skip"), NEVER_MIND]],
    )
    return VENUE


async def chose_venue(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if update.message:
        context.user_data["add"]["venue"] = update.message.text.strip()[:30]
    return await _save(update, context)


# ---------- Cancelling a regular class ----------


async def chose_cancel_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    picked = await _read_date(update)
    if picked is None:
        return CANCEL_DATE
    saved = db.get_timetable(update.effective_chat.id)
    sem_start = SEMESTER_START.get(saved[0]) if saved else None
    todays = lessons_on(saved[1], picked, sem_start) if sem_start else []
    if not todays:
        await _ask(
            update,
            f"You have no classes on {_fmt_date(picked)}. Pick another day:" + DATE_HINT,
            _date_buttons(),
        )
        return CANCEL_DATE

    draft = context.user_data["add"]
    draft["date"] = picked.isoformat()
    draft["choices"] = todays
    rows = [
        [B(f"{_hhmm(l['startTime'])} {l['module']} {l['lessonType']}", callback_data=f"add:pick:{i}")]
        for i, l in enumerate(todays)
    ]
    rows.append([NEVER_MIND])
    await _ask(update, f"🚫 <b>Which class on {_fmt_date(picked)} is cancelled?</b>", rows)
    return CANCEL_PICK


async def chose_cancelled_class(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    draft = context.user_data["add"]
    lesson = draft["choices"][int(update.callback_query.data.split(":")[2])]
    draft["module"] = lesson["module"]
    draft["title"] = lesson["lessonType"]
    draft["start"] = lesson["startTime"]
    draft["lesson_key"] = lesson_key(lesson)
    return await _save(update, context)


# ---------- Save / abort ----------


async def _save(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    draft = context.user_data.pop("add")
    db.add_event(
        update.effective_chat.id,
        kind=draft["kind"],
        module=draft["module"],
        date=draft["date"],
        title=draft.get("title", ""),
        start=draft.get("start"),
        end_time=draft.get("end_time"),
        venue=draft.get("venue", ""),
        lesson_key=draft.get("lesson_key"),
    )
    day = date.fromisoformat(draft["date"])
    module = escape(draft["module"])
    if draft["kind"] == "class":
        venue = f" @ {escape(draft['venue'])}" if draft.get("venue") else ""
        text = (
            f"✅ <b>Extra class added!</b>\n⭐ {module}, {_fmt_date(day)}, "
            f"{_hhmm(draft['start'])}–{_hhmm(draft['end_time'])}{venue}\n\n"
            "<i>It'll show in your schedule, and you'll get a reminder before it.</i>"
        )
    elif draft["kind"] == "test":
        venue = f" @ {escape(draft['venue'])}" if draft.get("venue") else ""
        text = (
            f"✅ <b>Test added!</b>\n🧪 {module} {escape(draft['title'])}, {_fmt_date(day)} {_hhmm(draft['start'])}{venue}\n\n"
            "<i>I'll remind you a week before and the night before. See all with /exams.</i>"
        )
    elif draft["kind"] == "deadline":
        text = (
            f"✅ <b>Deadline added!</b>\n📝 {module} {escape(draft.get('title', ''))}, "
            f"due {_fmt_date(day)} {_hhmm(draft['start'])}\n\n"
            "<i>I'll remind you 24 hours and 2 hours before.</i>"
        )
    else:
        text = (
            f"✅ <b>Got it!</b>\n🚫 {module} {escape(draft['title'])} on {_fmt_date(day)} is cancelled.\n\n"
            "<i>It's crossed out in your schedule, and I won't remind you about it.</i>"
        )
    await _ask(
        update,
        text,
        [[B(f"📅 See {_fmt_date(day)}", callback_data=f"day:{day.isoformat()}"), B("📋 All added", callback_data="ev:list")]],
    )
    return ConversationHandler.END


async def abort(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("add", None)
    await _ask(update, "Okay, nothing added.")
    return ConversationHandler.END


# A pasted NUSMods timetable link (full or shortened).
LINK = filters.Regex(r"(?i)nusmods\.com/timetable/|shorten\.nusmods\.com")


def add_conversation(on_link=None) -> ConversationHandler:
    """on_link: what to do with a NUSMods link pasted mid-/add (the normal import)."""
    # Typed answers, but not taps on the bottom menu (those still work mid-/add),
    # and not a pasted timetable link (that ends /add and imports the timetable).
    menu = filters.Regex("^(" + "|".join(re.escape(b) for b in (BTN_TODAY, BTN_NEXT, BTN_WEEK, BTN_ADD, BTN_HELP)) + ")$")
    text = filters.TEXT & ~filters.COMMAND & ~menu & ~LINK

    async def link_pasted(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        context.user_data.pop("add", None)
        if on_link is not None:
            await on_link(update, context)
        return ConversationHandler.END

    tapped = CallbackQueryHandler
    # PTB warns that button taps are tracked per chat, not per message. Per chat is
    # what we want (one /add at a time per person), so hide that warning.
    warnings.filterwarnings("ignore", message="If 'per_message=False'", category=PTBUserWarning)
    return ConversationHandler(
        entry_points=[
            CommandHandler("add", start_add),
            MessageHandler(filters.Regex(f"^{re.escape(BTN_ADD)}$"), start_add),
        ],
        states={
            TYPE: [tapped(chose_type, pattern=r"^add:type:"), MessageHandler(text, tap_please)],
            MODULE: [tapped(chose_module, pattern=r"^add:mod:"), MessageHandler(text, typed_module)],
            MODULE_TEXT: [MessageHandler(text, typed_module)],
            TITLE: [tapped(typed_title, pattern=r"^add:title:"), MessageHandler(text, typed_title)],
            DATE: [tapped(chose_date, pattern=r"^add:date:"), MessageHandler(text, chose_date)],
            TIME: [tapped(chose_time, pattern=r"^add:time:"), MessageHandler(text, chose_time)],
            VENUE: [tapped(chose_venue, pattern=r"^add:venue:skip$"), MessageHandler(text, chose_venue)],
            CANCEL_DATE: [tapped(chose_cancel_date, pattern=r"^add:date:"), MessageHandler(text, chose_cancel_date)],
            CANCEL_PICK: [tapped(chose_cancelled_class, pattern=r"^add:pick:"), MessageHandler(text, tap_please)],
        },
        fallbacks=[
            tapped(abort, pattern=r"^add:abort$"),
            CommandHandler("cancel", abort),
            CommandHandler("add", start_add),
            MessageHandler(LINK, link_pasted),
        ],
        allow_reentry=True,
        conversation_timeout=600,  # forget a half-finished /add after 10 minutes
    )


# ---------- /events: see and delete what you added ----------


def describe(e: dict) -> str:
    d = date.fromisoformat(e["date"])
    if e["kind"] == "class":
        return f"⭐ {e['module']} extra class · {_fmt_date(d)} {_hhmm(e['start'])}"
    if e["kind"] == "deadline":
        return f"📝 {e['module']} {e['title']} · due {_fmt_date(d)} {_hhmm(e['start'] or '2359')}"
    if e["kind"] == "test":
        return f"🧪 {e['module']} {e['title']} · {_fmt_date(d)} {_hhmm(e['start'] or '0900')}"
    return f"🚫 {e['module']} {e['title']} cancelled · {_fmt_date(d)}"


def events_message(chat_id: int) -> tuple[str, InlineKeyboardMarkup | None]:
    today = _today()
    upcoming = db.get_events(chat_id, today.isoformat(), (today + timedelta(days=200)).isoformat())
    if not upcoming:
        return (
            "📋 <b>Things you've added</b>\n\nNothing yet. Use /add for extra classes, deadlines or cancelled classes.",
            None,
        )
    # Full details in the text (buttons get cut off on phones), short numbered 🗑 buttons below.
    shown = upcoming[:30]
    lines = ["📋 <b>Things you've added</b>", ""]
    lines += [f"<b>{i}.</b> {escape(describe(e))}" for i, e in enumerate(shown, 1)]
    lines += ["", "<i>Tap a 🗑 number to delete it.</i>"]
    buttons = [B(f"🗑 {i}", callback_data=f"ev:del:{e['id']}") for i, e in enumerate(shown, 1)]
    rows = [buttons[i : i + 5] for i in range(0, len(buttons), 5)]
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def list_events(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text, markup = events_message(update.effective_chat.id)
    if update.callback_query:
        await update.callback_query.answer()
        await safe_edit(update.callback_query, text, markup)
    else:
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def delete_tapped(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    event_id = int(update.callback_query.data.split(":")[2])
    db.delete_event(update.effective_chat.id, event_id)
    await update.callback_query.answer("Deleted")
    text, markup = events_message(update.effective_chat.id)
    await safe_edit(update.callback_query, text, markup)


async def tap_please(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Typed something where a button tap was expected: stay on the same question."""
    await update.effective_message.reply_text("👆 Tap one of the buttons above (or /cancel to stop).")


async def expired(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """An /add button from a finished or timed-out /add was tapped."""
    await update.callback_query.answer("This /add has expired. Send /add to start again.", show_alert=True)


def events_handlers() -> list:
    return [
        CommandHandler("events", list_events),
        CallbackQueryHandler(list_events, pattern=r"^ev:list$"),
        CallbackQueryHandler(delete_tapped, pattern=r"^ev:del:\d+$"),
        CallbackQueryHandler(expired, pattern=r"^add:"),  # after the conversation, so only stale taps land here
    ]
