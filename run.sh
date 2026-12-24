#!/usr/bin/env bash
# One-shot setup + launch for Urdu Dub.
set -euo pipefail
cd "$(dirname "$0")"

# faster-whisper's PyAV dependency has no wheels for the very newest Python,
# so prefer a well-supported interpreter when creating the virtualenv.
PY=""
for candidate in python3.12 python3.13 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then PY="$candidate"; break; fi
done
if [ -z "$PY" ]; then
  echo "error: no python3 found (need 3.11–3.13)" >&2
  exit 1
fi
echo "Using $PY ($("$PY" --version 2>&1))"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "error: ffmpeg not found. Install it first:" >&2
  echo "  macOS:  brew install ffmpeg" >&2
  echo "  Debian/Ubuntu: sudo apt install ffmpeg" >&2
  exit 1
fi

if [ ! -d .venv ]; then
  echo "Creating virtual environment…"
  "$PY" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
python -m pip install -r requirements.txt

echo "Starting Urdu Dub at http://127.0.0.1:8000"
exec uvicorn app.main:app --host 127.0.0.1 --port 8000
