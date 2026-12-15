"""Talking with users after launch: feedback to the owner, owner announcements,
and remembering who's active (for honest usage numbers).

/feedback <message>   anyone: sends the message to the owner
/reply <id> <message> owner: answer someone's feedback
/broadcast <message>  owner: preview, then send to everyone with updates on
/updates on|off       anyone: opt out of announcements
"""

import asyncio
import logging
from datetime import datetime
from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import Forbidden, RetryAfter
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, TypeHandler

import admin
import db
from config import SGT
from keyboards import main_menu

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


# ---------- Feedback ----------


async def feedback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = _rest_of_message(update)
    if not text:
        await update.effective_message.reply_text(
            "💬 Type your message after /feedback, like:\n<code>/feedback the week view is confusing</code>\n\n"
            "Bugs, ideas, anything. It goes straight to the developer.",
            parse_mode=ParseMode.HTML,
        )
        return
    owner = admin.owner_id()
    if owner is None:
        await update.effective_message.reply_text("Sorry, feedback isn't set up right now.")
        return
    user = update.effective_user
    who = escape(user.full_name if user else "someone")
    if user and user.username:
        who += f" (@{escape(user.username)})"
    chat_id = update.effective_chat.id
    await context.bot.send_message(
        owner,
        f"💬 <b>Feedback</b> from {who}\n\n{escape(text[:3500])}\n\n"
        f"<i>Reply with</i> <code>/reply {chat_id} your message</code>",
        parse_mode=ParseMode.HTML,
    )
    await update.effective_message.reply_text("✅ Thanks! Sent to the developer. 🙏")


async def reply_to_user(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner only: /reply <chat id> <message>"""
    if not admin.is_owner(update):
        return
    parts = (update.effective_message.text or "").split(maxsplit=2)
    if len(parts) < 3 or not parts[1].lstrip("-").isdigit():
        await update.effective_message.reply_text("Use: /reply <chat id> <message>")
        return
    try:
        await context.bot.send_message(
            int(parts[1]), f"💬 <b>Reply from the developer</b>\n\n{escape(parts[2])}", parse_mode=ParseMode.HTML
        )
        await update.effective_message.reply_text("✅ Sent.")
    except Forbidden:
        await update.effective_message.reply_text("❌ They've blocked the bot.")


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
        CommandHandler("broadcast", broadcast),
        CallbackQueryHandler(broadcast_button, pattern=r"^bc:(send|cancel)$"),
        CommandHandler("updates", updates_command),
    ]


def activity_tracker() -> TypeHandler:
    """Add in group -1 so it runs before (and never blocks) the real handlers."""
    return TypeHandler(Update, track_activity)
