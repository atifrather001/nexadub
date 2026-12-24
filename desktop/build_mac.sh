#!/usr/bin/env bash
# Build macOS .app bundle for NexaDub Desktop
set -euo pipefail

cd "$(dirname "$0")/.."

VENV=".venv"
SPEC="desktop/urudub.spec"
DIST="desktop/dist"

echo "=== Building NexaDub for macOS ==="

# Activate venv if it exists
if [ -d "$VENV" ]; then
    source "$VENV/bin/activate"
fi

# Clean previous builds
rm -rf "$DIST" desktop/build

# Build with PyInstaller
"$VENV/bin/pyinstaller" --clean --noconfirm "$SPEC"

echo ""
echo "=== Build complete ==="
echo "App: $DIST/NexaDub.app"
echo ""
echo "To run: open '$DIST/NexaDub.app'"
echo "To codesign (for distribution):"
echo "  codesign --sign 'Developer ID Application: Your Name' '$DIST/NexaDub.app'"
