# Running the bot 24/7

The bot runs on a small Linux server (Azure for Students, Ubuntu 24.04, `Standard_B2ats_v2`,
region East Asia) as a **systemd service**: it starts when the server boots and restarts
within 10 seconds if it crashes.

## From your phone (Telegram, owner only)

| Command | What it does |
|---|---|
| `/status` | Is it up? Uptime, users, when reminders last ran |
| `/logs` | Last 25 log lines |
| `/restart` | Restart the bot |
| `/update` | `git pull` the newest code from GitHub, install packages, restart |
| `/backup` | Send me a copy of the database now |
| `/healthcheck <url>` | Turn on the dead-bot alarm (see below) · `/healthcheck off` |
| `/feature exams on` | Release a hidden feature (`off` hides it again) |

You also get a 🟢 message every time the bot starts, and a 🚨 message if something crashes
(at most one every 10 minutes). Only the chat id in `OWNER_CHAT_ID` (in `.env`) can use these.

**Dead-bot alarm:** a crashed *bot* restarts itself, but if the whole *server* dies, the bot can't
tell you. So it pings [healthchecks.io](https://healthchecks.io) every 5 minutes; if the pings stop
for 15 minutes, healthchecks.io emails you.

**Off-server backup:** every Sunday at 4am the bot DMs you the database file. To restore it onto a
server (new or old), from your laptop:

```powershell
scp -i $HOME\.ssh\nusmods_azure .\nusmods_bot-2027-01-17.db azureuser@<server-ip>:~/nusmods-bot/nusmods_bot.db
ssh -i $HOME\.ssh\nusmods_azure azureuser@<server-ip> "sudo systemctl restart nusmods-bot"
```

**If the bot stops answering completely:** open the Azure app or portal.azure.com on your phone →
Virtual machines → `nusmods-bot` → **Restart**. The bot starts by itself after the reboot.

## From a laptop (SSH)

```powershell
ssh -i $HOME\.ssh\nusmods_azure azureuser@<server-ip>
```

```bash
sudo systemctl status nusmods-bot      # running?
journalctl -u nusmods-bot -f           # live logs (Ctrl+C to stop watching)
bash ~/nusmods-bot/deploy/update.sh    # pull newest code + restart
ls ~/nusmods-bot/backups/              # nightly database backups (last 7 days)
```

## Setting up a new server from scratch

1. Ubuntu 24.04 server with your SSH key, port 22 open.
2. `git clone https://github.com/Jeevstar/nusmods-bot.git && bash nusmods-bot/deploy/setup.sh`
3. Copy `.env` (token + OWNER_CHAT_ID) and optionally `nusmods_bot.db` into `~/nusmods-bot/`
   with `scp`. Never commit `.env`.
4. `sudo systemctl start nusmods-bot`

Only **one** copy of the bot may run at a time (Telegram allows one poller per token), so stop
any copy on your laptop first.

## Also on the server

- 1 GB swap file, so the 1 GB-RAM server never runs out of memory.
- `fail2ban`, which blocks IPs that keep failing SSH logins (logins only work with the SSH key anyway).
- Ubuntu installs security updates automatically (unattended-upgrades).
