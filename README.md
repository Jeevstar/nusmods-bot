# NUSMods Bot (unofficial)

A Telegram bot that sends NUS students their class schedule and deadline reminders, built on the public [NUSMods API](https://api.nusmods.com/v2/).

> Unofficial student project. Not affiliated with NUS or NUSMods.

## Status

🚧 Week 1: bot replies to `/start`.

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token.
2. Clone this repo, then:
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   copy .env.example .env   # then paste your token into .env
   python bot.py
   ```
3. Message your bot `/start` on Telegram.

## What I learned

_(Fill this in as you go.)_
