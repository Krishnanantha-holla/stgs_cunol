#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="$HOME/tvremote-env/bin/python"
URL="http://127.0.0.1:8765"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python venv not found at $PYTHON_BIN" >&2
  exit 1
fi

# Start server if port 8765 is not already listening
if ! curl -sf "$URL/api/status" >/dev/null 2>&1; then
  nohup "$PYTHON_BIN" "$APP_DIR/server.py" >/tmp/tv-remote-ui.log 2>&1 &
  for _ in $(seq 1 30); do
    if curl -sf "$URL/api/status" >/dev/null 2>&1; then
      break
    fi
    sleep 0.2
  done
fi

exec google-chrome --app="$URL"
