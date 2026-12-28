#!/usr/bin/env bash
# travelbot installer — macOS + Linux.   Usage:  bash scripts/install.sh
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"

say()  { printf "\033[1;34m▸\033[0m %s\n" "$*"; }
ok()   { printf "\033[1;32m✓\033[0m %s\n" "$*"; }
warn() { printf "\033[1;33m!\033[0m %s\n" "$*"; }

# ── Python ───────────────────────────────────────────────────────────────────
# Double-clicked .command files get a minimal PATH; add the usual places.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/Current/bin:$PATH"

PY="${PYTHON:-}"
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if [ -z "$PY" ] && command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then PY="$c"; fi
  fi
done

if [ -d .venv ] && [ ! -x .venv/bin/python ]; then rm -rf .venv; fi

if [ -n "$PY" ]; then
  say "Using $($PY --version)"
  if [ ! -d .venv ]; then
    say "Creating virtualenv .venv"
    "$PY" -m venv .venv
  fi
  # shellcheck disable=SC1091
  source .venv/bin/activate
  python -m pip install --quiet --upgrade pip
  say "Installing travelbot"
  pip install --quiet -e ".[dev]"
else
  # No system Python ≥3.10: bootstrap uv (user-local, no sudo) and let it fetch Python.
  warn "Python 3.10+ not found — installing a private Python with uv (no admin rights needed)."
  if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1 || { warn "Could not download uv. Install Python 3.12 from https://python.org and rerun."; exit 1; }
    export PATH="$HOME/.local/bin:$PATH"
  fi
  command -v uv >/dev/null 2>&1 || { warn "uv installed but not on PATH; open a new terminal and rerun."; exit 1; }
  say "Fetching Python 3.12 via uv"
  uv python install 3.12 >/dev/null 2>&1 || true
  [ -d .venv ] || uv venv --python 3.12 .venv >/dev/null
  # shellcheck disable=SC1091
  source .venv/bin/activate
  say "Installing travelbot"
  uv pip install --quiet -e ".[dev]"
fi
ok "travelbot installed ($(travelbot --help >/dev/null 2>&1 && echo 'CLI ok' || echo 'CLI check failed'))"

# ── .env ─────────────────────────────────────────────────────────────────────
if [ ! -f .env ]; then
  cp .env.example .env
  ok "Created .env from .env.example — fill in the keys you have (everything is optional)."
else
  ok ".env already exists, leaving it alone."
fi
mkdir -p data

# ── Optional: PointsYeah bridge (free award search) ──────────────────────────
if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1; then
  NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]')"
  if [ "$NODE_MAJOR" -ge 18 ]; then
    if [ "${SKIP_POINTSYEAH:-0}" = "1" ]; then
      warn "SKIP_POINTSYEAH=1 — skipping PointsYeah bridge."
    else
      say "Node $NODE_MAJOR found — installing the PointsYeah bridge (free award search)."
      if npm install -g pointsyeah-mcp-server >/dev/null 2>&1 || sudo npm install -g pointsyeah-mcp-server >/dev/null 2>&1; then
        ok "pointsyeah-mcp-server installed"
        say "Installing Playwright Chromium (one-time, ~150MB)…"
        npx --yes playwright install chromium >/dev/null 2>&1 && ok "Chromium ready" || warn "Playwright install failed — run: npx playwright install chromium"
      else
        warn "Could not install pointsyeah-mcp-server globally. Run manually: npm i -g pointsyeah-mcp-server"
      fi
    fi
  else
    warn "Node $NODE_MAJOR is too old for the PointsYeah bridge (needs 18+). Cash-fare tracking still works."
  fi
else
  warn "Node.js not found — PointsYeah (free award search) will be unavailable until you install Node 18+ and rerun."
fi

# ── Done ─────────────────────────────────────────────────────────────────────
cat <<EOF

$(printf "\033[1;32mInstalled.\033[0m") Next:

  1. Edit .env           →  add POINTSYEAH_REFRESH_TOKEN (free awards), Telegram, Duffel test token…
  2. source .venv/bin/activate
  3. travelbot scan --demo        # fills the dashboard with synthetic data so you can see it work
  4. travelbot serve              # http://127.0.0.1:8787  → open /setup for the guided walkthrough
  5. travelbot scan               # first real scan (Google Flights needs no keys)

Run 24/7:  bash scripts/run_local.sh    |   docker compose up -d    |   see README "Running it 24/7"
EOF
