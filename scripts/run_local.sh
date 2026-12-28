#!/usr/bin/env bash
# Start the dashboard + the Telegram approve/skip bot + a periodic scanner, all in one terminal.
# Usage:  bash scripts/run_local.sh            (Ctrl-C stops everything)
#   env:  PORT=8787  SCAN_INTERVAL_MIN=120  NO_SCAN=1 (dashboard+bot only)
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -f .venv/bin/activate ] && source .venv/bin/activate

PORT="${PORT:-8787}"
INTERVAL="${SCAN_INTERVAL_MIN:-120}"
mkdir -p data
pids=()
cleanup() { echo; echo "stopping…"; kill "${pids[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup INT TERM EXIT

echo "▸ dashboard  → http://127.0.0.1:${PORT}"
travelbot serve --port "$PORT" > data/dashboard.log 2>&1 &
pids+=($!)

if grep -qE '^TELEGRAM_BOT_TOKEN=.+' .env 2>/dev/null; then
  echo "▸ telegram bot (approve/skip taps)"
  travelbot bot > data/bot.log 2>&1 &
  pids+=($!)
else
  echo "· telegram bot skipped (TELEGRAM_BOT_TOKEN not set)"
fi

if [ "${NO_SCAN:-0}" != "1" ]; then
  echo "▸ scanner every ${INTERVAL} min (logs: data/scanner.log)"
  # First pass only if the last scan is older than half the interval (restarts shouldn't hammer sources).
  ( travelbot scan --if-stale $((INTERVAL / 2)) >> data/scanner.log 2>&1 || true
    while true; do sleep $((INTERVAL * 60)); travelbot scan >> data/scanner.log 2>&1 || true; done ) &
  pids+=($!)
fi

echo "Ctrl-C to stop. Logs in data/*.log"
wait
