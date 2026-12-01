#!/usr/bin/env bash
# Pull the latest code/config from GitHub and restart the ticker if anything changed.
# Run by led-ticker-update.timer, or manually:  sudo ./update.sh
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OWNER="$(stat -c %U "$REPO_DIR")"

before="$(sudo -u "$OWNER" git -C "$REPO_DIR" rev-parse HEAD)"
sudo -u "$OWNER" git -C "$REPO_DIR" pull --ff-only --quiet
after="$(sudo -u "$OWNER" git -C "$REPO_DIR" rev-parse HEAD)"

if [[ "$before" != "$after" ]]; then
  echo "Updated $before -> $after; restarting led-ticker"
  systemctl restart led-ticker.service
else
  echo "Already up to date"
fi
