# How it works

Notes for understanding (and explaining) the code. Read this top to bottom, with the files open next to it.

## The big picture

```
Telegram user ──message──▶ Telegram servers ◀──"anything new?"── bot.py (polling)
                                                                    │
                                    nusmods.py ◀────────────────────┤  fetch module data
                                    schedule.py ◀───────────────────┤  which lessons are today
                                    db.py (SQLite file) ◀───────────┘  save / load each user's timetable
```

1. The user pastes their NUSMods share link.
2. `nusmods.py` reads the link: which semester, which modules, which class of each lesson type.
3. It fetches every module from the NUSMods API **at the same time** (`asyncio.gather`), then keeps only the user's classes.
4. `db.py` saves those lessons against the user's chat ID.
5. On `/today`, `schedule.py` works out the teaching week, filters lessons by day and week, and formats a message.

## File by file

| File | What it does | Key idea to understand |
|---|---|---|
| `bot.py` | Connects to Telegram and maps each command to a function | **Handlers**: `CommandHandler("today", today)` means "when someone sends /today, run `today()`" |
| `nusmods.py` | API calls and share-link parsing | **async/await**: the bot can wait for NUSMods without freezing for other users |
| `schedule.py` | Teaching weeks and formatting | Pure functions: same input, same output, no internet. That's why they're easy to test |
| `db.py` | SQLite storage | **Upsert**: `INSERT ... ON CONFLICT DO UPDATE` saves a new user or replaces an existing one in one query |
| `reminders.py` | The daily morning message | A **job** runs every minute and asks "whose time has come?" |
| `keyboards.py` | The ◀ / ▶ buttons under messages | **Callback data**: each button carries a short string like `day:2027-01-12`; when tapped, `on_button` edits the message in place |
| `addflow.py` | `/add` and `/events` | **ConversationHandler**: remembers which question each user is on (a "state machine"), so their next tap or message goes to the right function |
| `events.py` | Reading typed dates/times, deadline timing | Turns messy input ("fri", "20/1", "2pm-4pm") into exact values; pure functions, heavily tested |
| `weekly.py` | Sunday night week preview | Reuses the same day-merging as `/today`, so holidays, extra and cancelled classes are counted correctly |
| `changes.py` | Nightly NUSMods change check | Downloads each module **once** for all users, rebuilds lessons, compares, and explains the difference |
| `exams.py` | `/exams`, test/final reminders, owner `/feature exams on` | Behind a **feature flag** stored in the db, so it ships hidden and is switched on from Telegram later without a deploy. A `sent` table records each reminder so restarts never send twice |
| `venues.py` + `data/venues.json` | Maps links and walking times | **Haversine formula** for distance between two GPS points, × 1.25 for real paths, ÷ 80 m/min walking |
| `weather.py` | Rain line in the morning message | One download shared by everyone (30-min cache); if it fails, the message just goes out without it |
| `demo.py` | `/demo` and `/privacy` | The demo is built by the *real* functions from a fake timetable, so it can never drift from what users actually get |
| `community.py` | `/feedback` and answering it, owner `/broadcast`, `/updates`, activity tracking | Broadcast shows a **preview with a confirm button** first; sends slowly (Telegram rate limits) and stops messaging people who blocked the bot |
| `admin.py` | Owner-only `/status` `/logs` `/restart` `/update`, crash alerts | Checks the chat id against `OWNER_CHAT_ID`; rate-limits alerts |
| `deploy/` | Server setup: systemd service, setup and update scripts | systemd keeps the bot running and restarts it on crash or reboot |
| `config.py` | Settings that change each semester | Semester start dates must be updated every semester |
| `tests/` | Automated checks (`pytest`) | Each test sets up input, runs one function, checks the output |

## Design decisions (likely interview questions)

**Why a share link instead of asking for each module and class?**
Students already have their timetable on NUSMods. One paste beats typing ten class numbers, and fewer steps means more people finish setup.

**How did you know the share link format?**
From NUSMods' open-source code: `deserializeTimetable()` in `website/src/utils/timetables/shareLinks.ts`. Normal links look like `CS1010=TUT:01,SEC:1`. There's also a teaching-assistant format with brackets, which the bot skips for now.

**Why store the lessons, not just the link?**
So `/today` doesn't call the NUSMods API every time. It's faster and still works if NUSMods is down. The trade-off: if NUSMods changes a venue mid-semester, the user has to re-import.

**Why cache modules in memory (`_cache`)?**
Many students take the same modules (CS1010, MA1521). After the first fetch, the module comes from memory. It resets when the bot restarts, which is fine since the data rarely changes.

**How do you work out the teaching week?**
Days since the Monday of Week 1, divided by 7. NUS has a Recess Week after Week 6, so calendar week 8 is teaching Week 7. Each lesson lists the weeks it runs in (tutorials often start in Week 3), so a lesson only shows if the current week is in its list.

**Why SQLite?**
One file, no server, built into Python. Plenty for hundreds of users. If it grew a lot, you'd move to PostgreSQL.

**Why Singapore time (`SGT`)?**
When the bot runs on a cloud server, the server's clock might be on UTC. "Today" has to mean today in Singapore.

**How does the morning message work?**
A job runs every minute (`run_repeating` in `bot.py`, using python-telegram-bot's JobQueue). It loads everyone with notifications on and checks `is_due()`: has their time passed, are we within 2 hours of it, and haven't we already checked today? If so it marks them done for today (in `last_notified`), then sends the message only if they have classes.

**Why check every minute instead of scheduling one job per user at their time?**
Scheduled jobs live in memory and vanish when the bot restarts. Checking the database every minute means the database is the single source of truth: new users, changed times and restarts all just work. The 2-hour catch-up window covers short downtime.

**Why mark as notified *before* sending?**
If sending crashed halfway and we marked afterwards, the next minute would try again and could spam the user. Marking first means the worst case is one missed message, never repeats.

**What if a user blocks the bot?**
Telegram returns a `Forbidden` error. We turn off their notifications so we stop trying, and one user's error never stops the loop for everyone else.

**How did you add columns to an existing database?**
A small migration in `db.py`: on connect, `PRAGMA table_info` lists the existing columns and `ALTER TABLE` adds any missing ones. Existing users keep their data and get the defaults (on, 08:00).

**How do you test something that depends on the time and on Telegram?**
`morning_check(bot, now)` takes the time and the bot as inputs. Tests pass in a fake time (e.g. Monday 08:00) and a `FakeBot` that records messages instead of sending them. This is called *dependency injection*.

**Why edit the message when a button is tapped, instead of sending a new one?**
Flipping through a week would otherwise flood the chat with messages. Editing keeps it to one message that changes, like a mini app.

**Why does the "Today" button say `day:today` instead of a date?**
It's worked out when tapped. A button on last Monday's message should still jump to the real today, not last Monday.

**Why `html.escape` everywhere?**
Messages use Telegram's HTML formatting. If a venue name contained `<` or `&`, it would break the message (or inject formatting). Escaping turns them into safe text. There's a test for this.

**How does the before-class nudge work?**
The same every-minute job (`every_minute` in `reminders.py`) also runs `nudge_check`. For each user it looks at today's lessons and asks: is a class starting within the next N minutes (default 15) that we haven't nudged about yet? It remembers the start time of the last class nudged (`last_nudge`, like `2027-01-11T09:00`). Because those strings sort in time order, "already nudged" is just `key <= last_nudge`. Classes starting at the same time come in one message.

**Why is this the main feature?**
I checked NUS's official app (uNivUS) first. It shows your timetable well, synced from EduRec, but I couldn't find any class reminders. So instead of competing on *viewing* a timetable, the bot focuses on *reminding*: it comes to you, in Telegram, without you opening anything.

**Why run the morning check and the nudge check separately inside `every_minute`?**
Each is wrapped in its own try/except. A bug in one feature should never take down the other.

**What happens when something breaks?**
`on_error` in `bot.py` logs the error and tells the user to try again later, instead of the bot going silent.

**Privacy?**
It only stores the chat ID and lessons. `/clear` deletes everything. The token lives in `.env`, which is never committed.

### Why store user changes as separate "events" instead of editing the saved timetable?

The NUSMods timetable is the "base"; extra classes, cancellations and deadlines are stored in their own `events` table, each for one date. When showing a day, `schedule.day_lessons` merges them: extra classes are added, and cancelled classes are marked `cancelled`. This keeps one-off changes from wiping out the regular timetable, re-importing your timetable doesn't delete them, and the same merge feeds `/today`, `/week`, the morning message and the nudges, so they can never disagree.

### How is a cancelled class matched to the right lesson?

By a key: module + lesson type + start time (`CS1231|Tutorial|1600`), plus the date. It's stable even if the timetable is re-imported.

### How do deadline reminders avoid double-sending?

Each deadline has two flags, `reminded_24h` and `reminded_2h`, set *before* sending (same "mark first" rule as the morning message). If a deadline is added less than 2 hours before it's due, only the 2 h reminder goes out and the 24 h one is marked as skipped.

### Why can't one user delete another user's events?

`DELETE ... WHERE id = ? AND chat_id = ?`. The button only carries the event id, which someone could guess, so the query also checks it belongs to the person tapping.

### How do change alerts work without hammering the NUSMods API?

At 3am, `changes.check_all` collects every module code across all users into a **set** (so CS1231 is downloaded once even if 100 people take it), fetches them at most 4 at a time (a semaphore), bypassing the in-memory cache. For each user it rebuilds their lessons from the class numbers they picked and compares old vs new per class: day/time, venue, weeks. Safety rules: if NUSMods is down, the old lessons are kept (never wipe someone's timetable because of a network error), and a class that disappeared is flagged so the user is told **once**, not every night.

### How does a hidden feature work (feature flags)?

`/exams` was finished before launch but released in Week 4 as a "new feature" drop. The code is live on the server the whole time; a row in the `settings` table (`exams = 0/1`) decides who sees it. While it's off, only the owner (`OWNER_CHAT_ID`) gets it, so it can be tested on the real server. `/feature exams on` flips the row and refreshes the "/" command menu. This is how big apps ship too: deploy first, release later, and switch off instantly if something breaks.

### How are exam reminders kept from repeating?

Finals and tests are checked every minute between 8pm and 10pm (the 2-hour window covers a restart at 8pm). Before sending, `db.send_once(chat_id, "final-eve:CS1231S:2027-04-28")` does `INSERT OR IGNORE` into a table whose primary key is `(chat_id, key)`. Only the first insert succeeds, so each reminder goes out exactly once, even across restarts.

### How does the far-venue warning decide when to warn?

When a reminder fires, `venues.previous_class` finds the class that ends at most 30 min before this one. If the estimated walk is at least 8 minutes **and** longer than the gap between the classes, the reminder adds "~13 min walk from LT27, leave as soon as MA1521 ends". Back-to-back classes in the same building never trigger it.

### Why is a weather failure not an error?

Rain is a nice extra, the schedule is the point. `weather.get_periods` catches every error and returns an empty list, so a data.gov.sg outage can never stop anyone's morning message. Tests replace it with a fake (in `conftest.py`) so they never depend on the internet.

### How do you measure usage without tracking people?

A handler in **group -2** (runs before the normal ones) saves only *today's date* as `last_active` for the user, at most one write per user per day. `/status` then counts users active today and in the last 7 days. No messages, commands or timestamps are stored, so the numbers are honest for a resume ("X% weekly active") without collecting anything personal.

### How does the bottom menu work?

A `ReplyKeyboardMarkup` replaces the phone keyboard with buttons. Tapping one just sends its text (e.g. "📅 Today"), and a `MessageHandler` with an exact-match regex maps it to the same function as `/today`. The `/add` conversation ignores these texts, so tapping the menu mid-/add doesn't get mistaken for an answer.

### How did user testing change the setup flow?

A friend needed help setting up, so I walked through it as a stranger would and fixed three traps:

- **The steps didn't match NUSMods.** They now follow NUSMods' own *Share/Sync → Telegram* button, which sends the link straight to the bot. The steps live in one place (`demo.HOW_TO_IMPORT`), and `bot.reply()` automatically attaches the 🌐 Open NUSMods button whenever a message contains them.
- **Shortened links were ignored.** `shorten.nusmods.com?shortUrl=…` links just redirect to the full link, so `nusmods.resolve_short_link` asks for it *without following the redirect*, reads where it points, and only accepts it if it points back to `nusmods.com` (so a short link can't send the bot somewhere else).
- **Silence.** Anything the bot didn't understand got no reply, which feels broken. Two catch-all handlers are registered **last**, so they only run if nothing else matched: text gets setup help (new users) or "not sure what you mean" (existing users), and unknown commands point to /help.

It also explains common mistakes instead of failing quietly: a link copied from the address bar has no classes in it ("that's the NUSMods page, not your share link"), and a finished semester's link is refused with steps to switch to the current one (`current_semester` picks the semester starting within the next 60 days).

### How did you make it safe for 180 real users before launch?

I went through every feature trying to break it, and fixed what I found (all in `tests/test_launch_proofing.py`):

- **Group chats.** A `gatekeeper` handler runs before everything (group -3). Outside private chats it stops every update, so a group can never get someone's timetable saved or receive everyone's reminders. It only replies when someone talks to the bot directly, so it never spams a group. Edited messages are ignored too, so editing an old message doesn't run it again.
- **Wrong semester.** Sharing a finished semester (NUSMods remembers the last tab you opened) used to *overwrite* the right timetable. Now it isn't saved. Special Terms aren't supported, so they're refused with a clear message.
- **Nothing silent.** Screenshots get "send the link instead", and stickers or voice notes get the normal help. Modules with no classes are listed after import, so a lesson type the bot couldn't read can't go missing unnoticed.
- **/add traps.** Pasting your timetable link mid-/add now imports it, instead of saving it as a module name. Typing where a tap was expected gets a hint. A deadline time that has already passed is refused. Tapping a button twice no longer causes an error.
- **Nightly change alerts** go out silently, since they're sent around 3am. If most modules "change" in one night, that's almost certainly a NUSMods data glitch, so everything is held and the owner is alerted. This is counted **by module, not by user**: a whole cohort takes the same mods, so one real lecture room change should alert nearly everyone.
- **Telegram rate limits.** If Telegram says "slow down", the reminder waits and retries instead of being dropped. A load test with 180 users all due at 08:00 finishes in about 35 seconds, inside the one-minute tick.
- **Early classes.** The default 08:00 morning message would arrive as an 08:00 class starts. Now it comes an hour before the first class (never before 06:00).

### Why does /feedback ask a question instead of taking the text directly?

Tapping a command in Telegram's "/" menu sends it immediately, so nobody gets to type anything after it. `/feedback` and `/module` therefore ask, and store "waiting for feedback" in `context.user_data`. A handler in **group -1** sees the next message first: if the bot is waiting, that message is the answer, and `ApplicationHandlerStop` keeps it from the normal handlers. Sending a command, tapping any button or waiting 10 minutes cancels it, so a later message never goes to the developer by accident.

The owner answers by tapping ↩️ Reply under the feedback or swiping on it. The person's chat ID is stored in that button's `callback_data`, so this still works after a restart.

### How is it hosted, and what happens if it crashes?

A Linux server (Azure VM) runs the bot as a **systemd service** (`deploy/nusmods-bot.service`). systemd starts it on boot and restarts it 10 seconds after any crash (`Restart=always`). That's also how `/restart` works: the bot just exits cleanly, and systemd starts it again. On every start the bot DMs the owner 🟢, so a crash-and-restart never goes unnoticed, and errors DM the owner 🚨 (rate-limited so a repeating bug can't spam).

### Why polling instead of a webhook?

Polling (the bot asks Telegram "anything new?") needs no open ports, no domain and no HTTPS certificate: the server only makes outgoing connections. The only open port is SSH, which only accepts the owner's key, and fail2ban blocks repeated attempts. A webhook would scale better for huge bots, but polling is simpler and safer at this size.

### How is the database protected?

A job at 4am copies the SQLite file to `backups/` with SQLite's **backup API** (a plain file copy could catch the file mid-write and be corrupt), keeping 7 days. The token lives only in `.env` on the server (permissions `600`, never in git).

### Why can only one person use /status, /update?

`admin.is_owner` checks the sender's chat id against `OWNER_CHAT_ID` in `.env`. For anyone else the commands silently do nothing, so they aren't even discoverable.

## Things to try, to check you understand

- Change the `/today` message format in `schedule.format_day`, then run `pytest`. Which test breaks, and why?
- Add a `/exams` command that lists exam dates for the user's modules (hint: reuse `fetch_module`).
- Explain out loud what `asyncio.gather` does in `build_timetable`.
