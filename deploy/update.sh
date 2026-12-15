#!/usr/bin/env bash
# Update the server to the newest code on GitHub and restart the bot.
# (From Telegram, the owner can do the same with /update.)
set -euo pipefail
cd "$HOME/nusmods-bot"
git pull --ff-only
.venv/bin/pip install -q -r requirements.txt
sudo systemctl restart nusmods-bot
sleep 3
systemctl --no-pager --lines=5 status nusmods-bot
