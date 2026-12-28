#!/usr/bin/env bash
# Installs the PointsYeah bridge (free award search) into the project folder:
#   .tools/node_modules/pointsyeah-mcp-server  + Playwright Chromium in your user cache.
# No admin rights needed. Re-run any time to update. Remove with: rm -rf .tools
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

if ! command -v node >/dev/null 2>&1; then
  echo "Node.js 18+ is required for the PointsYeah bridge. Install from https://nodejs.org (LTS) or 'brew install node', then rerun."
  exit 1
fi
MAJOR="$(node -p 'process.versions.node.split(".")[0]')"
if [ "$MAJOR" -lt 18 ]; then echo "Node $MAJOR found; need 18+."; exit 1; fi

echo "→ Installing pointsyeah-mcp-server into .tools (Node $(node --version))"
mkdir -p .tools
( cd .tools && [ -f package.json ] || npm init -y >/dev/null )
( cd .tools && npm install --no-fund --no-audit pointsyeah-mcp-server@latest )
echo "→ Installing Playwright Chromium for the bridge (one-time download)"
( cd .tools && npx --yes playwright install chromium )
echo "✓ PointsYeah bridge ready: .tools/node_modules/.bin/pointsyeah-mcp-server"
echo "  Next: paste your PointsYeah refresh token into the dashboard Setup page (http://127.0.0.1:8787/setup)."
