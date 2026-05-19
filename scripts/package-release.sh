#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml" | head -n 1)"

"$ROOT/scripts/build-app.sh" release

ZIP="$ROOT/dist/HUD-$VERSION-macos.zip"
rm -f "$ZIP"
(
  cd "$ROOT/dist"
  ditto -c -k --norsrc --keepParent HUD.app "$ZIP"
)

echo "$ZIP"
