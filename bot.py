"""Unofficial NUSMods Telegram bot (not affiliated with NUS or NUSMods)."""

import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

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


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs whenever someone sends /start."""
    name = update.effective_user.first_name
    await update.message.reply_text(
        f"Hi {name}! I'm an unofficial NUSMods bot.\n"
        "Soon I'll send you your class schedule and deadline reminders."
    )


def main() -> None:
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and add your token.")

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))

    # Polling = keep asking Telegram "any new messages?" Runs until you press Ctrl+C.
    app.run_polling()


if __name__ == "__main__":
    main()
