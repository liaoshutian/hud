# HUD

HUD provides two local tools:

- `hud`: a Python CLI that launches coding TUIs while publishing lightweight session snapshots.
- `hud-ui`: a native SwiftUI macOS menu-bar HUD that previews sessions and jumps back to the app where each session started.

Runtime files live in `/tmp/hud`. User logs live in `~/.hud`.

The EdgeOne Pages website source lives in `website/`.

## Development

```bash
uv sync
swift build
```

Or run:

```bash
scripts/install-dev.sh
```

Install the CLI globally in development mode with uv:

```bash
uv tool install -e . --force
uv tool update-shell
```

## CLI

```bash
hud claude -- <claude args>
hud traecli -- <traecli args>
hud ttadk -- <ttadk args>
hud Claude -- <alias args>
hud claude --capture
hud list
hud list --json
hud kill <session-id-or-name>
hud server start
hud server restart
hud server status
hud ui open
```

`list`, `kill`, `ui`, and the hidden test-only `run` command are HUD built-ins. Any other command name is treated as an external TUI command and launched through the user's interactive shell, so shell aliases and functions such as `Claude` can work.

For tests and fake TUI runners:

```bash
uv run hud run --tool traecli --name fake -- python3 -c "print('hello')"
```

Use `--capture` when collecting samples for HUD display tuning. It records PTY traffic, stdin, snapshot decisions, selected `latestText`, and `activityStatus` as JSONL under `~/.hud/captures/<session-id>.jsonl`. The path is also exposed as `captureLogPath` in `hud list --json`.

## App

Development build output:

```bash
.build/debug/hud-ui
```

Create a local debug app bundle:

```bash
scripts/build-app.sh
open dist/HUD.app
```

Create a release app bundle with an embedded `hud` CLI:

```bash
scripts/build-app.sh release
open dist/HUD.app
```

Create a release zip:

```bash
scripts/package-release.sh
```

The release app follows the Ollama-style install flow: `HUD.app` contains `Contents/Resources/hud`, and the app can install `/usr/local/bin/hud` as a symlink to that bundled CLI. Development mode can continue using `uv tool install -e . --force`.

Release artifact:

```bash
dist/HUD-0.1.0-macos.zip
```

The parser server polls `/tmp/hud/registry.json`, reads per-session raw PTY snapshots, and writes `/tmp/hud/display_registry.json`. The UI reads that display registry, shows one row per non-stale session, and activates the recorded originating macOS app when a row is clicked.

Restart the parser after parser upgrades:

```bash
hud server restart
```

## macOS Permissions

`hud` does not use AppleScript to inspect the frontmost app. It infers the originating app from terminal environment variables and the process tree, which avoids the macOS "control System Events" automation prompt.
