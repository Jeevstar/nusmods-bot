#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu server. Run from your home folder:
#   bash setup.sh
# Then copy .env (and optionally the database) into ~/nusmods-bot and run:
#   sudo systemctl start nusmods-bot
set -euo pipefail

REPO="https://github.com/Jeevstar/nusmods-bot.git"
DIR="$HOME/nusmods-bot"

echo "==> Installing Python and git"
sudo apt-get update -q
sudo apt-get install -y -q python3 python3-venv python3-pip git

echo "==> Getting the code"
if [ -d "$DIR/.git" ]; then
    git -C "$DIR" pull --ff-only
else
    git clone "$REPO" "$DIR"
fi

echo "==> Installing Python packages"
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install -q --upgrade pip
"$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt"

echo "==> Installing the service (auto-start on boot, auto-restart on crash)"
sed "s/USER/$USER/g" "$DIR/deploy/nusmods-bot.service" | sudo tee /etc/systemd/system/nusmods-bot.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable nusmods-bot

echo
echo "Done. Next: put your .env in $DIR, then: sudo systemctl start nusmods-bot"
