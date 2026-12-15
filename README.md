# NUSMods Bot (unofficial)

A Telegram bot that sends NUS students their class schedule and deadline reminders, built on the public [NUSMods API](https://api.nusmods.com/v2/).

> Unofficial student project. Not affiliated with NUS or NUSMods.
> Venue locations from the open-source [NUSMods](https://github.com/nusmodifications/nusmods) project (MIT licence); weather from [data.gov.sg](https://data.gov.sg).

## Features

- Paste your NUSMods share link and the bot saves your timetable
- `/today`, `/tomorrow`, `/week`: your lessons, aware of teaching weeks and Recess Week
- `/module CS1010`: title, units and exam date for any module
- ⏰ Reminder before each class with the venue (`/nudge 10`, `/nudge off`), default 15 min
- Morning message with your classes for the day, only on days you have classes (`/notify 07:30`, `/notify off`)
- ➕ `/add` for changes NUSMods doesn't know about: ⭐ extra classes (shown in your schedule, with reminders), 🚫 cancelled classes (crossed out, no reminder) and 📝 deadlines (reminders 24 h and 2 h before). `/events` lists and deletes them
- 🗓️ Sunday 8pm preview of the week ahead: class count, busiest day, public holidays, deadlines (`/weekly`)
- 🔔 Change alerts: every night the bot re-checks NUSMods, and if a class's room or time changed it updates your schedule and tells you
- 🎉 Knows Singapore public holidays: no wrong reminders
- 📝 `/exams`: countdown to every final (from NUSMods) and midterm/quiz (added with `/add`), with clash check; reminders a week before and the night before
- 🗺️ Every class reminder has an **Open in Maps** button to the exact venue
- ⚠️ Far-venue warning: "~13 min walk from LT27, leave as soon as MA1521 ends"
- ⛈️ Rain alert in the morning message, from Singapore's official forecast (data.gov.sg)
- 👀 `/demo` shows a sample day before you set anything up; `/privacy` explains what's stored
- ⏭ `/next`: the class you're in now and the next one, with time left and venue
- One-tap menu at the bottom of the chat: Today · Next class · Week · Add · Help
- 💬 `/feedback` goes straight to the developer; `/updates off` mutes feature announcements
- `/mymodules`, `/clear` (deletes your data)

## Status

✅ Running 24/7 on a Linux server (Azure, systemd service with auto-restart, nightly backups, crash alerts to the owner). See [deploy/README.md](deploy/README.md).

## Tests

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

See [HOW_IT_WORKS.md](HOW_IT_WORKS.md) for how the code fits together.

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
