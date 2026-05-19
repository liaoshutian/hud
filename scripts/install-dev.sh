#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

uv sync
swift build

echo "Synced hud Python environment with uv."
echo "Built hud-ui at $ROOT/.build/debug/hud-ui"
