#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG="${1:-debug}"
APP_DIR="$ROOT/dist/HUD.app"
CONTENTS="$APP_DIR/Contents"
MACOS="$CONTENTS/MacOS"
RESOURCES="$CONTENTS/Resources"

BUILD_ARGS=(--package-path "$ROOT")
if [ "$CONFIG" = "release" ]; then
  BUILD_ARGS+=(--configuration release)
elif [ "$CONFIG" != "debug" ]; then
  echo "usage: scripts/build-app.sh [debug|release]" >&2
  exit 2
fi

swift build "${BUILD_ARGS[@]}"

rm -rf "$APP_DIR"
mkdir -p "$MACOS" "$RESOURCES"
cp "$ROOT/.build/$CONFIG/hud-ui" "$MACOS/HUD"

if [ "$CONFIG" = "release" ]; then
  uv run pyinstaller \
    --clean \
    --onefile \
    --name hud \
    --distpath "$RESOURCES" \
    --workpath "$ROOT/.build/pyinstaller" \
    --specpath "$ROOT/.build/pyinstaller" \
    "$ROOT/scripts/hud_pyinstaller_entry.py"
fi

cat > "$CONTENTS/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>HUD</string>
  <key>CFBundleIdentifier</key>
  <string>dev.agent-hud.HUD</string>
  <key>CFBundleName</key>
  <string>HUD</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.1.0</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>LSUIElement</key>
  <true/>
</dict>
</plist>
PLIST

echo "$APP_DIR"
