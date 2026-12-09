#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
WATCH_DIR="$ROOT_DIR/watchos"

echo "==> Setting up WatchMuse backend..."
cd "$BACKEND_DIR"
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
playwright install chromium

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "==> Created backend/.env — open it and set GEMINI_API_KEY!"
fi

echo "==> Generating Xcode project for Apple Watch SE (watchOS 10.0+)..."
if command -v xcodegen >/dev/null 2>&1; then
  cd "$WATCH_DIR"
  xcodegen generate
  echo "==> Generated watchos/WatchMuse.xcodeproj!"
else
  echo "Note: Install XcodeGen for one-step Xcode project generation: brew install xcodegen"
  echo "Then run: cd watchos && xcodegen generate && open WatchMuse.xcodeproj"
fi

LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo 'YOUR_MAC_IP')"
echo ""
echo "======================================================"
echo "WatchMuse is ready!"
echo "1. Add GEMINI_API_KEY to: $BACKEND_DIR/.env"
echo "2. Start the backend:"
echo "   cd $BACKEND_DIR && source .venv/bin/activate && uvicorn app.main:app --host 0.0.0.0 --port 8765"
echo "3. Companion Dashboard: http://localhost:8765"
echo "4. Enter this URL in the WatchMuse Settings tab:"
echo "   http://${LAN_IP}:8765"
echo "======================================================"
