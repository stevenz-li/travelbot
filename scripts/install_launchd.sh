#!/usr/bin/env bash
# Make travelbot start at login and keep running (macOS launchd).
#   bash scripts/install_launchd.sh          install / update
#   bash scripts/install_launchd.sh remove   uninstall
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
ROOT="$(pwd)"
LABEL="com.travelbot.watch"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ "${1:-}" = "remove" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "removed $LABEL"
  exit 0
fi

[ -x .venv/bin/travelbot ] || { echo "Run scripts/install.sh first."; exit 1; }
mkdir -p "$HOME/Library/LaunchAgents" data
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string><string>$ROOT/scripts/run_local.sh</string>
  </array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    <key>SCAN_INTERVAL_MIN</key><string>${SCAN_INTERVAL_MIN:-120}</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$ROOT/data/launchd.out.log</string>
  <key>StandardErrorPath</key><string>$ROOT/data/launchd.err.log</string>
</dict></plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL — dashboard at http://127.0.0.1:8787, logs in data/. Remove with: bash scripts/install_launchd.sh remove"
