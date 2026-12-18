"""Talking with users after launch: feedback to the owner, owner announcements,
and remembering who's active (for honest usage numbers).

/feedback             anyone: asks for a message (or screenshot) and sends it to the owner.
                      The owner answers by tapping ↩️ Reply under it, or swiping on it
/broadcast <message>  owner: preview, then send to everyone with updates on
/updates on|off       anyone: opt out of announcements
"""

import asyncio
import logging
import re
from datetime import datetime, timedelta
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden, RetryAfter
from telegram.ext import ApplicationHandlerStop, CallbackQueryHandler, CommandHandler, ContextTypes, TypeHandler

import admin
import db
from config import SGT
from keyboards import BTN_ADD, BTN_HELP, BTN_NEXT, BTN_TODAY, BTN_WEEK, main_menu

log = logging.getLogger(__name__)

# Telegram allows about 30 messages a second in total; stay well under it.
SEND_GAP = 0.05


def _rest_of_message(update: Update) -> str:
    """Everything after the command, keeping line breaks: '/feedback hi\\nthere' → 'hi\\nthere'."""
    parts = (update.effective_message.text or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


# ---------- Activity (for /status) ----------


async def track_activity(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs before every other handler: note today's date for this user (nothing else)."""
    if update.effective_chat is not None:
        db.touch(update.effective_chat.id, datetime.now(SGT).date().isoformat())


# ---------- Waiting for an answer ----------
#
# Tapping a command in Telegram's "/" menu sends it straight away, with nothing
# after it. So /feedback and /module ask a question, remember that they're waiting
# (in context.user_data), and the person's next message is the answer.

WAIT_FOR = timedelta(minutes=10)  # after this, a message is just a message again
NEVER_MIND = InlineKeyboardMarkup([[InlineKeyboardButton("✖️ Never mind", callback_data="fb:cancel")]])
MENU_BUTTONS = (BTN_TODAY, BTN_NEXT, BTN_WEEK, BTN_ADD, BTN_HELP)


def wait_for(context, what: str, to: int | None = None) -> None:
    """Treat this person's next message as: 'feedback', 'module', or a 'reply' to chat `to`."""
    context.user_data["waiting"] = {"what": what, "to": to, "since": datetime.now(SGT)}


def _is_an_answer(message) -> bool:
    """False for commands, menu buttons and timetable links: those do their normal job."""
    text = message.text or ""
    return not (text.startswith("/") or text in MENU_BUTTONS or "nusmods.com/timetable/" in text.lower()
                or "shorten.nusmods.com" in text.lower())


def _swiped_reply(update: Update, context) -> dict | None:
    """Swiping to reply also works: the owner on a feedback message, or a user on the developer's reply."""
    original = update.effective_message.reply_to_message
    if original is None or original.from_user is None or original.from_user.id != context.bot.id:
        return None
    for row in original.reply_markup.inline_keyboard if original.reply_markup else ():
        for button in row:
            data = str(button.callback_data or "")
            if data.startswith("fb:to:") and admin.is_owner(update):
                return {"what": "reply", "to": int(data.split(":")[2])}
            if data == "fb:start":
                return {"what": "feedback", "to": None}
    # Feedback from before the ↩️ button existed ends with "/reply <chat id> your message".
    old_style = re.search(r"/reply (-?\d+) your message$", original.text or "")
    if old_style and admin.is_owner(update):
        return {"what": "reply", "to": int(old_style[1])}
    return None


def answers(on_module) -> TypeHandler:
    """Catches the answers. Add it in its own group, before the normal handlers.

    on_module(update, code) looks up a module (it lives in bot.py).
    """
    async def catch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not context.user_data and not (update.message and update.message.reply_to_message):
            return
        # Doing anything else (a command, a button...) also means they've moved on.
        waiting = context.user_data.pop("waiting", None)
        message = update.message
        if message is None or not _is_an_answer(message):
            return
        if waiting and datetime.now(SGT) - waiting["since"] > WAIT_FOR:
            waiting = None
        waiting = _swiped_reply(update, context) or waiting
        if waiting is None:
            return

        if waiting["what"] == "module":
            if not message.text:
                return
            await on_module(update, message.text)
        elif not (message.text or message.photo or message.document or message.video or message.voice):
            wait_for(context, waiting["what"], waiting["to"])  # a sticker, say: keep waiting
            await message.reply_text("Type a message or send a screenshot 🙂", reply_markup=NEVER_MIND)
        elif waiting["what"] == "reply" and admin.is_owner(update):
            await send_reply(context.bot, waiting["to"], message, message.text or message.caption or "")
        else:
            await send_feedback(update, context, message.text or message.caption or "")
        raise ApplicationHandlerStop  # answered, so the normal handlers shouldn't see it

    return TypeHandler(Update, catch)


async def _relay(bot, chat_id: int, title: str, message, text: str, markup) -> None:
    """Send `message` on to another chat under a title. Screenshots and files are copied, with the text as caption."""
    if message.text:
        await bot.send_message(chat_id, f"{title}\n\n{escape(text[:3500])}", parse_mode=ParseMode.HTML, reply_markup=markup)
    else:  # captions can be at most 1024 characters
        await message.copy(chat_id, caption=f"{title}\n\n{escape(text[:800])}", parse_mode=ParseMode.HTML, reply_markup=markup)


# ---------- Feedback ----------


async def feedback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/feedback asks for the message; /feedback <message> sends it straight away."""
    if text := _rest_of_message(update):
        await send_feedback(update, context, text)
        return
    wait_for(context, "feedback")
    await update.effective_message.reply_text(
        "💬 <b>What's your feedback?</b>\n\nType it now, or send a screenshot. Bugs, ideas, anything. "
        "Your next message goes straight to the developer.",
        parse_mode=ParseMode.HTML,
        reply_markup=NEVER_MIND,
    )


async def send_feedback(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    owner = admin.owner_id()
    if owner is None:
        await update.effective_message.reply_text("Sorry, feedback isn't set up right now.")
        return
    user = update.effective_user
    who = escape(user.full_name if user else "someone")
    if user and user.username:
        who += f" (@{escape(user.username)})"
    button = InlineKeyboardButton("↩️ Reply", callback_data=f"fb:to:{update.effective_chat.id}")
    await _relay(context.bot, owner, f"💬 <b>Feedback</b> from {who}", update.effective_message, text,
                 InlineKeyboardMarkup([[button]]))
    await update.effective_message.reply_text("✅ Thanks! Sent to the developer. 🙏")


async def send_reply(bot, chat_id: int, message, text: str) -> None:
    """The owner's answer to someone's feedback. They get a button to answer back."""
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("↩️ Reply", callback_data="fb:start")]])
    try:
        await _relay(bot, chat_id, "💬 <b>Reply from the developer</b>", message, text, markup)
    except Forbidden:
        await message.reply_text("❌ Not sent: they've blocked the bot.")
    except BadRequest as error:
        await message.reply_text(f"❌ Not sent: {error}")
    else:
        await message.reply_text("✅ Sent.")


async def reply_to_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner only: /reply <chat id> <message>. Usually easier: tap ↩️ Reply under the feedback, or swipe it."""
    if not admin.is_owner(update):
        return
    parts = (update.effective_message.text or "").split(maxsplit=2)
    if len(parts) < 3 or not parts[1].lstrip("-").isdigit():
        await update.effective_message.reply_text("Tap ↩️ Reply under someone's feedback, or swipe on it and type your answer.")
        return
    await send_reply(context.bot, int(parts[1]), update.effective_message, parts[2])


async def feedback_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """↩️ Reply (owner: to a user, user: to the developer) and ✖️ Never mind."""
    query = update.callback_query
    await query.answer()
    if query.data == "fb:cancel":  # `answers` already stopped waiting
        await query.edit_message_text("Okay, cancelled.")
        return
    if query.data == "fb:start":
        wait_for(context, "feedback")
    elif admin.is_owner(update):
        wait_for(context, "reply", int(query.data.split(":")[2]))
    else:
        return
    await context.bot.send_message(update.effective_chat.id, "✍️ Type your reply now, or send a screenshot.", reply_markup=NEVER_MIND)


# ---------- Announcements ----------


def announcement(text: str) -> str:
    return f"📣 {escape(text)}\n\n<i>Don't want news like this? /updates off</i>"


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner only: show a preview with a confirm button, so nothing goes out by accident."""
    if not admin.is_owner(update):
        return
    text = _rest_of_message(update)
    if not text:
        await update.effective_message.reply_text("Use: /broadcast <message>  (you'll see a preview first)")
        return
    context.bot_data["broadcast"] = text
    count = len(db.broadcast_targets())
    await update.effective_message.reply_text(
        f"👀 <b>Preview</b> · goes to <b>{count}</b> users\n\n{announcement(text)}",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton(f"✅ Send to {count}", callback_data="bc:send"),
              InlineKeyboardButton("✖️ Cancel", callback_data="bc:cancel")]]
        ),
    )


async def broadcast_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not admin.is_owner(update):
        await query.answer()
        return
    text = context.bot_data.pop("broadcast", None)
    if query.data == "bc:cancel":
        await query.answer()
        await query.edit_message_text("Cancelled. Nothing was sent.")
        return
    if text is None:  # already sent, or the bot restarted since the preview
        await query.answer()
        await query.edit_message_text("That preview expired. Send /broadcast again.")
        return
    await query.answer("Sending…")
    await query.edit_message_text("📤 Sending…")
    sent, blocked, failed = await send_to_all(context.bot, announcement(text))
    await query.edit_message_text(f"✅ Sent to {sent} · 🚫 {blocked} blocked the bot · ❌ {failed} failed")


async def send_to_all(bot, html: str) -> tuple[int, int, int]:
    """Send one announcement to everyone with updates on. Returns (sent, blocked, failed)."""
    sent = blocked = failed = 0
    for chat_id in db.broadcast_targets():
        for attempt in range(2):
            try:
                await bot.send_message(chat_id, html, parse_mode=ParseMode.HTML,
                                       disable_web_page_preview=True, reply_markup=main_menu())
                sent += 1
                break
            except RetryAfter as error:  # Telegram says "slow down": wait, then try once more
                await asyncio.sleep(error.retry_after)
            except Forbidden:
                blocked += 1
                db.set_updates(chat_id, False)
                break
            except Exception:
                log.exception("Broadcast to %s failed", chat_id)
                failed += 1
                break
        else:
            failed += 1
        await asyncio.sleep(SEND_GAP)
    return sent, blocked, failed


async def updates_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    enabled = db.get_updates(chat_id)
    if enabled is None:
        await update.effective_message.reply_text("Add your timetable first, then you can choose this.")
        return
    arg = context.args[0].lower() if context.args else ""
    if arg in ("on", "off"):
        db.set_updates(chat_id, arg == "on")
        enabled = arg == "on"
    status = "✅ <b>On</b>: you'll hear about new features" if enabled else "🔕 <b>Off</b>: no announcements"
    await update.effective_message.reply_text(
        f"📣 <b>Bot news</b>\n{status}\n\n<code>/updates off</code> · <code>/updates on</code>\n"
        "<i>Your class reminders aren't affected.</i>",
        parse_mode=ParseMode.HTML,
    )


def handlers() -> list:
    return [
        CommandHandler("feedback", feedback),
        CommandHandler("reply", reply_to_user),
        CallbackQueryHandler(feedback_button, pattern=r"^fb:(start|cancel|to:-?\d+)$"),
        CommandHandler("broadcast", broadcast),
        CallbackQueryHandler(broadcast_button, pattern=r"^bc:(send|cancel)$"),
        CommandHandler("updates", updates_command),
    ]


def activity_tracker() -> TypeHandler:
    """Add in an early group so it runs before (and never blocks) the real handlers."""
    return TypeHandler(Update, track_activity)
