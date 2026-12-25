#!/usr/bin/env bash
# Build macOS .app bundle for NexaDub Desktop
set -euo pipefail

cd "$(dirname "$0")/.."

VENV=".venv"
SPEC="desktop/urudub.spec"
DIST="dist"

echo "=== Building NexaDub for macOS ==="

# Activate venv if it exists
if [ -d "$VENV" ]; then
    source "$VENV/bin/activate"
fi

# Clean previous builds
rm -rf "$DIST" build

# Build with PyInstaller
"$VENV/bin/pyinstaller" --clean --noconfirm "$SPEC"

# Copy static files into the bundle (PyInstaller datas doesn't always include them)
echo "Copying static files into bundle..."
mkdir -p "$DIST/NexaDub.app/Contents/Resources/app/static"
cp -r app/static/* "$DIST/NexaDub.app/Contents/Resources/app/static/"
cp -r app/fonts "$DIST/NexaDub.app/Contents/Resources/app/"

echo ""
echo "=== Build complete ==="
echo "App: $DIST/NexaDub.app"
echo ""
echo "To run: open '$DIST/NexaDub.app'"
echo "To codesign (for distribution):"
echo "  codesign --sign 'Developer ID Application: Your Name' '$DIST/NexaDub.app'"
