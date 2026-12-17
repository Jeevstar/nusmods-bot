"""Owner-only commands, so the bot can be checked and fixed from a phone.

Only the chat whose id is OWNER_CHAT_ID (in .env) can use these. For everyone
else the commands do nothing at all, as if they didn't exist.

/status   is it running? how many users? when did reminders last run?
/logs     the last lines of the bot's log (on the server)
/restart  restart the bot (the server's systemd starts it again)
/update   pull the newest code from GitHub, install packages, restart
/backup   get a copy of the database (also sent automatically every Sunday)
/healthcheck <url>  turn on the dead-bot alarm (healthchecks.io)
"""

import asyncio
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from html import escape

import httpx
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import CommandHandler, ContextTypes

import db
from config import SGT

log = logging.getLogger(__name__)

STARTED_AT = time.monotonic()
last_tick: datetime | None = None  # when the every-minute reminder job last ran

# Don't flood the owner with crash messages: at most one every 10 minutes.
ALERT_GAP = 600
_last_alert: float | None = None


def owner_id() -> int | None:
    value = os.getenv("OWNER_CHAT_ID", "").strip()
    return int(value) if value.lstrip("-").isdigit() else None


def is_owner(update: Update) -> bool:
    return update.effective_chat is not None and update.effective_chat.id == owner_id()


def _commit() -> str:
    """The git commit the bot is running, e.g. '320600f'."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5
        ).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


SENT_LABELS = [("nudge", "⏰"), ("morning", "☀️"), ("deadline", "📝"), ("weekly", "🗓️"), ("exam", "🧪"), ("change", "🔔")]


def sent_line(counts: dict[str, int]) -> str:
    """'📨 5,234 reminders sent (⏰ 3,900 · ☀️ 1,100 · 📝 234)', biggest first, zeros left out."""
    total = sum(counts.values())
    parts = sorted(
        ((counts.get(f"sent:{kind}", 0), emoji) for kind, emoji in SENT_LABELS), reverse=True
    )
    detail = " · ".join(f"{emoji} {n:,}" for n, emoji in parts if n)
    return f"📨 <b>{total:,}</b> reminders sent" + (f" ({detail})" if detail else "")


def _duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    days, minutes = divmod(minutes, 60 * 24)
    hours, minutes = divmod(minutes, 60)
    return f"{days}d {hours}h {minutes}m" if days else f"{hours}h {minutes}m"


async def alert(bot, text: str) -> None:
    """DM the owner about a problem (rate-limited). Never raises."""
    global _last_alert
    owner = owner_id()
    if owner is None or (_last_alert is not None and time.monotonic() - _last_alert < ALERT_GAP):
        return
    _last_alert = time.monotonic()
    try:
        await bot.send_message(owner, f"🚨 <b>Bot problem</b>\n<code>{escape(text[:3000])}</code>", parse_mode=ParseMode.HTML)
    except Exception:
        log.exception("Couldn't send alert to owner")


async def announce_start(bot) -> None:
    """Tell the owner the bot (re)started, so a crash-restart never goes unnoticed."""
    owner = owner_id()
    if owner is None:
        return
    try:
        await bot.send_message(owner, f"🟢 Bot started · <code>{_commit()}</code>", parse_mode=ParseMode.HTML)
    except Exception:
        log.exception("Couldn't send start message to owner")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update):
        return
    today = datetime.now(SGT).date()
    stats = db.stats(today.isoformat(), (today - timedelta(days=6)).isoformat())
    users = stats["users"] or 1  # avoid dividing by zero
    pct = lambda n: f"{round(100 * n / users)}%"  # noqa: E731
    if last_tick is None:
        tick = "not yet"
    else:
        tick = f"{int((datetime.now(SGT) - last_tick).total_seconds())}s ago"
    size_kb = os.path.getsize(db.config.DB_PATH) // 1024 if os.path.exists(db.config.DB_PATH) else 0
    await update.effective_message.reply_text(
        "🛠 <b>Bot status</b>\n"
        f"🟢 Up for {_duration(time.monotonic() - STARTED_AT)} · <code>{_commit()}</code>\n"
        f"⏱ Reminder check ran {tick}\n\n"
        f"👥 <b>{stats['users']}</b> users\n"
        f"🔥 {stats['active_week']} active this week ({pct(stats['active_week'])}) · {stats['active_today']} today\n"
        f"☀️ Morning {pct(stats['morning_on'])} · ⏰ Nudges {pct(stats['nudge_on'])} · "
        f"🗓️ Sunday {pct(stats['weekly_on'])}\n"
        f"➕ {stats['events']} added events\n"
        f"{sent_line(db.counters('sent:'))}\n"
        f"💾 Database {size_kb} KB\n"
        f"🕒 {datetime.now(SGT):%a %d %b %H:%M} SGT",
        parse_mode=ParseMode.HTML,
    )


async def logs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update):
        return
    try:
        out = subprocess.run(
            ["journalctl", "-u", "nusmods-bot", "-n", "25", "--no-pager", "-o", "short"],
            capture_output=True, text=True, timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    text = out.strip()[-3500:] or "No logs found (logs only work on the server)."
    await update.effective_message.reply_text(f"<pre>{escape(text)}</pre>", parse_mode=ParseMode.HTML)


async def restart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update):
        return
    await update.effective_message.reply_text("🔄 Restarting… you'll get a 🟢 message when I'm back.")
    # Stop cleanly; systemd (Restart=always) starts the bot again a few seconds later.
    context.application.stop_running()


STUDENT_UPDATE = (
    "🔁 <b>Changed your timetable?</b> (new tutorial slot, dropped or added a mod)\n\n"
    "Just paste your updated NUSMods share link here. Your deadlines, tests and extra classes stay."
)


async def update_code(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_owner(update):
        # Students try /update to update their timetable, so tell them how.
        await update.effective_message.reply_text(STUDENT_UPDATE, parse_mode=ParseMode.HTML)
        return
    message = await update.effective_message.reply_text("⬇️ Pulling the newest code from GitHub…")
    steps = [
        ["git", "pull", "--ff-only"],
        [sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"],
    ]
    for step in steps:
        result = await asyncio.to_thread(subprocess.run, step, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            await message.edit_text(
                f"❌ <code>{escape(' '.join(step[:3]))}</code> failed, still running the old code:\n"
                f"<pre>{escape((result.stderr or result.stdout)[-2000:])}</pre>",
                parse_mode=ParseMode.HTML,
            )
            return
    await message.edit_text("✅ Updated. Restarting… you'll get a 🟢 message when I'm back.")
    context.application.stop_running()


# ---------- Off-server backup: the database file, to the owner's Telegram ----------


async def send_backup(bot, reason: str = "Weekly backup") -> bool:
    """DM the owner a fresh copy of the database. True if sent."""
    owner = owner_id()
    if owner is None:
        return False
    stamp = datetime.now(SGT).strftime("%Y-%m-%d")
    path = await asyncio.to_thread(db.backup, "backups", stamp)
    users = db.stats()["users"]
    with open(path, "rb") as f:
        await bot.send_document(
            owner, f, filename=os.path.basename(path),
            caption=f"💾 <b>{reason}</b> · {users} users\n<i>Keep it private: it has everyone's timetables. "
                    "How to restore: deploy/README.md</i>",
            parse_mode=ParseMode.HTML,
        )
    return True


async def backup_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/backup: get a copy of the database right now."""
    if not is_owner(update):
        return
    await send_backup(context.bot, "Backup")


# ---------- Dead-bot alarm: ping healthchecks.io; if the pings stop, it emails the owner ----------

HEALTH_SETTING = "healthcheck_url"
PING_EVERY = 5  # minutes (set the check's period to 5 min on healthchecks.io)


_last_ping: datetime | None = None


async def ping_health(now: datetime) -> None:
    """Called every minute; pings once PING_EVERY minutes have passed since the last ping. Never raises.

    (Not "when the minute is :00, :05…": if a busy minute like 8:00 is skipped,
    that would leave a 10-minute gap. This way a skip only delays the ping a minute.)
    """
    global _last_ping
    if _last_ping is not None and now - _last_ping < timedelta(minutes=PING_EVERY) - timedelta(seconds=30):
        return
    url = db.get_setting(HEALTH_SETTING)
    if not url:
        return
    _last_ping = now
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.get(url)
    except Exception as error:  # their outage must never break reminders
        log.warning("Health ping failed: %r", error)


async def healthcheck_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/healthcheck <ping url> · /healthcheck off · /healthcheck (show)."""
    if not is_owner(update):
        return
    arg = context.args[0] if context.args else ""
    if arg.lower() == "off":
        db.set_setting(HEALTH_SETTING, None)
        await update.effective_message.reply_text("🔕 Dead-bot alarm off.")
        return
    if arg:
        if not arg.startswith("https://hc-ping.com/"):
            await update.effective_message.reply_text("That doesn't look like a ping URL (https://hc-ping.com/...).")
            return
        db.set_setting(HEALTH_SETTING, arg)
        global _last_ping
        _last_ping = None
        await ping_health(datetime.now(SGT))  # ping right away so the check turns green
        await update.effective_message.reply_text(
            "✅ Dead-bot alarm on. I ping every 5 min; if I go quiet, healthchecks.io emails you."
        )
        return
    state = "on ✅" if db.get_setting(HEALTH_SETTING) else "off"
    await update.effective_message.reply_text(f"Dead-bot alarm is {state}.\nUse: /healthcheck <ping url> · /healthcheck off")


def handlers() -> list:
    return [
        CommandHandler("status", status),
        CommandHandler("logs", logs),
        CommandHandler("restart", restart),
        CommandHandler("update", update_code),
        CommandHandler("backup", backup_command),
        CommandHandler("healthcheck", healthcheck_command),
    ]
