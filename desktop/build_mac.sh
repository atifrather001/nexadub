#!/usr/bin/env bash
# Build the Mac installer. Run on an Apple Silicon Mac: bash desktop/build_mac.sh [speech.wav]
# With a recording that contains the word "video", the test also transcribes it.
set -euo pipefail
cd "$(dirname "$0")/.."

[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || { echo "Run this on an Apple Silicon Mac."; exit 1; }
[[ -d .venv ]] || "${PYTHON:-python3.12}" -m venv .venv
PY=.venv/bin/python
"$PY" -m pip install -q -r desktop/requirements-build.txt
"$PY" desktop/fetch_ffmpeg.py
"$PY" -m unittest discover -s tests
"$PY" -m PyInstaller --clean --noconfirm desktop/nexadub.spec

APP=dist/NexaDub.app
VERSION="$("$PY" desktop/version.py)"
DMG="dist/NexaDub-$VERSION-macOS-arm64.dmg"
codesign --verify --deep --strict "$APP"
TEMP="$(mktemp -d "$PWD/dist/.package.XXXXXX")"
trap 'rm -rf "$TEMP"' EXIT
# The test gets its own data folder, so it never touches real settings.
XDG_CONFIG_HOME="$TEMP/data" NEXADUB_SMOKE_LOG="$TEMP/smoke.log" "$APP/Contents/MacOS/NexaDub" --smoke-test "$@" ||
  { cat "$TEMP/smoke.log"; exit 1; }
cat "$TEMP/smoke.log"

mkdir "$TEMP/stage"
ditto "$APP" "$TEMP/stage/NexaDub.app"
ln -s /Applications "$TEMP/stage/Applications"
if [[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 27 ]]; then
  diskutil image create from --format UDZO --volumeName NexaDub "$TEMP/stage" "$TEMP/NexaDub.dmg"
else
  hdiutil create -volname NexaDub -srcfolder "$TEMP/stage" -format UDZO "$TEMP/NexaDub.dmg"
fi
hdiutil verify -quiet "$TEMP/NexaDub.dmg"
mv -f "$TEMP/NexaDub.dmg" "$DMG"
echo "Created $DMG"
