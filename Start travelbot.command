#!/usr/bin/env bash
# Double-click me on a Mac. First run installs everything; every run starts the
# dashboard + Telegram bot + scanner and opens the dashboard in your browser.
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
clear
echo "✈︎ travelbot"
echo
if [ ! -x .venv/bin/travelbot ]; then
  echo "First run — installing (1–3 minutes)…"
  echo
  SKIP_POINTSYEAH="${SKIP_POINTSYEAH:-0}" bash scripts/install.sh || { echo; echo "Install failed. See messages above."; read -r -p "Press Enter to close."; exit 1; }
fi
source .venv/bin/activate
# Stop any previous instance started from this folder, then make sure deps are current.
pkill -f "scripts/run_local.sh" 2>/dev/null; pkill -f "travelbot serve" 2>/dev/null; pkill -f "travelbot bot" 2>/dev/null; pkill -f "travelbot scan" 2>/dev/null; sleep 1
if command -v uv >/dev/null 2>&1; then uv pip install --quiet -e ".[dev]" 2>/dev/null || true; else python -m pip install --quiet -e ".[dev]" 2>/dev/null || true; fi
# PointsYeah bridge (free award search): install once when Node is available. Output is shown.
if [ ! -x .tools/node_modules/.bin/pointsyeah-mcp-server ] && [ ! -f data/.pointsyeah_install_attempted ]; then
  touch data/.pointsyeah_install_attempted
  echo "Installing the PointsYeah award-search bridge (one-time)…"
  bash scripts/install_pointsyeah.sh || echo "PointsYeah bridge install failed — see above. Everything else still runs."
fi
mkdir -p data
( sleep 3; open "http://127.0.0.1:${PORT:-8787}" ) &
echo
echo "Leave this window open to keep the watch running (Ctrl-C stops it)."
echo "For always-on even after reboot: bash scripts/install_launchd.sh"
echo
exec bash scripts/run_local.sh
