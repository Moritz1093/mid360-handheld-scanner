#!/bin/bash
# Copy the project files from the PC to the VIM3 (e.g. Git Bash on Windows; run from the repo folder).
#   scripts/deploy.sh            copies config, scripts, ros1, ros2, hotspot, web to vim3:~/scanner/
#   scripts/deploy.sh --restart  additionally restarts the scanner-web service afterwards
# Recordings, state and venv on the VIM3 stay untouched. Requirement: "ssh vim3" works (or set HOST=...).
set -euo pipefail
cd "$(dirname "$0")/.."
HOST=${HOST:-vim3}
ssh "$HOST" 'mkdir -p ~/scanner/web'
scp -q -r config scripts ros1 ros2 hotspot "$HOST":~/scanner/
scp -q -r web/app web/static web/tests web/requirements.txt web/scanner-web.service web/stop_hook.sh "$HOST":~/scanner/web/
ssh "$HOST" 'find ~/scanner/web -name __pycache__ -prune -exec rm -rf {} +; chmod +x ~/scanner/scripts/*.sh ~/scanner/web/stop_hook.sh'
echo "Copied to $HOST:~/scanner/"
if [ "${1:-}" = --restart ]; then
  ssh "$HOST" 'sudo systemctl restart scanner-web && sleep 6 && systemctl is-active scanner-web'
fi
