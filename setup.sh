#!/bin/bash
# Installs or updates the Evergreen Mesh bot. Safe to run again any time.
#   bash setup.sh             install, or restart with the latest code
#   bash setup.sh new-token   type in a new bot token
set -euo pipefail
cd "$(dirname "$0")"

if [ -d .git ]; then
  git pull --ff-only || { echo "Could not get the latest code. Send a screenshot of this."; exit 1; }
fi

if [ ! -s .env ] || [ "${1:-}" = "new-token" ]; then
  echo "Paste the bot token, then press Enter. It stays hidden while you paste."
  read -rs typed; echo
  token=$(printf '%s' "$typed" | grep -oE '[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{25,}' | head -1 || true)
  [ -n "$token" ] || { echo "That does not look like a bot token. Nothing was changed."; exit 1; }
  (umask 077; printf 'DISCORD_TOKEN=%s\n' "$token" > .env)
  echo "Token saved."
fi

mkdir -p data
echo "Building the bot. The first time takes a minute or two..."
sudo docker build -q -t evergreen-bot . > /dev/null
sudo docker rm -f evergreen-bot > /dev/null 2>&1 || true
sudo docker run -d --name evergreen-bot --restart unless-stopped \
  --user "$(id -u):$(id -g)" --memory 256m --memory-swap 384m --cpus 0.5 \
  --cap-drop ALL --security-opt no-new-privileges --read-only --tmpfs /tmp \
  --log-opt max-size=5m --log-opt max-file=3 \
  --env-file .env -v "$PWD/data:/data" evergreen-bot > /dev/null

for _ in $(seq 1 30); do
  sleep 2
  out=$(sudo docker logs evergreen-bot 2>&1)
  if grep -q "BOT IS ONLINE" <<< "$out"; then
    grep "CHECK:" <<< "$out" || true
    echo "BOT SETUP DONE"
    exit 0
  fi
  if grep -q "PROBLEM:" <<< "$out"; then
    grep "PROBLEM:" <<< "$out" | sort -u
    sudo docker stop evergreen-bot > /dev/null
    exit 1
  fi
done
echo "The bot did not come online. Send a screenshot of this:"
tail -15 <<< "$out"
exit 1
