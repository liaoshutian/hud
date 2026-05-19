"""HUD parser server that turns raw PTY snapshots into display sessions."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .session import SessionRegistry, atomic_write_json, default_paths, ensure_paths, is_pid_alive, utc_now
from .summary import classify_terminal_activity, summarize_terminal_text


POLL_INTERVAL_SECONDS = 0.8


def _read_raw(session: dict[str, Any]) -> str:
    raw_path = session.get("rawSnapshotPath")
    if not raw_path:
        return ""
    try:
        return Path(raw_path).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def build_display_session(session: dict[str, Any]) -> dict[str, Any]:
    """Return a session decorated with server-computed display fields."""
    text = _read_raw(session)
    process_status = session.get("status", "")
    if text:
        latest = summarize_terminal_text(text, max_lines=1 if process_status == "exited" else 3)
        activity = classify_terminal_activity(text, latest, process_status)
    else:
        latest = session.get("latestText", "")
        activity = session.get("activityStatus") or ("stopped" if process_status == "exited" else "working")

    return {
        **session,
        "latestText": latest,
        "activityStatus": activity,
        "displayUpdatedAt": utc_now(),
        "displaySource": "hud-server",
    }


def run_once() -> list[dict[str, Any]]:
    paths = default_paths()
    ensure_paths(paths)
    registry = SessionRegistry(paths)
    sessions = [build_display_session(session) for session in registry.list_sessions()]
    atomic_write_json(paths.display_registry_path, {"sessions": sessions, "updatedAt": utc_now()})
    return sessions


def _server_pid() -> int | None:
    paths = default_paths()
    try:
        return int(paths.server_pid_path.read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        return None


def is_server_running() -> bool:
    pid = _server_pid()
    return bool(pid and is_pid_alive(pid))


def serve_forever() -> int:
    paths = default_paths()
    ensure_paths(paths)
    paths.server_pid_path.write_text(str(os.getpid()), encoding="utf-8")
    try:
        while True:
            run_once()
            time.sleep(POLL_INTERVAL_SECONDS)
    finally:
        try:
            if paths.server_pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                paths.server_pid_path.unlink()
        except FileNotFoundError:
            pass
    return 0


def start_server() -> int:
    if is_server_running():
        print("hud-server already running")
        return 0
    _spawn_server()
    return 0


def ensure_server_running() -> None:
    """Start the parser server silently if it is not already running."""
    if not is_server_running():
        _spawn_server(quiet=True)


def _spawn_server(quiet: bool = False) -> None:
    paths = default_paths()
    ensure_paths(paths)
    log_path = paths.data_dir / "hud-server.log"
    with open(log_path, "a", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "hud.cli", "server", "run"],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    paths.server_pid_path.write_text(str(process.pid), encoding="utf-8")
    if not quiet:
        print(f"hud-server started pid={process.pid}")


def stop_server() -> int:
    pid = _server_pid()
    paths = default_paths()
    if not pid or not is_pid_alive(pid):
        try:
            paths.server_pid_path.unlink()
        except FileNotFoundError:
            pass
        print("hud-server not running")
        return 0
    os.kill(pid, signal.SIGTERM)
    deadline = time.time() + 3
    while time.time() < deadline:
        if not is_pid_alive(pid):
            break
        time.sleep(0.1)
    try:
        paths.server_pid_path.unlink()
    except FileNotFoundError:
        pass
    print(f"hud-server stopped pid={pid}")
    return 0


def restart_server() -> int:
    stop_server()
    return start_server()


def status_server() -> int:
    pid = _server_pid()
    if pid and is_pid_alive(pid):
        print(f"hud-server running pid={pid}")
        return 0
    print("hud-server not running")
    return 1


def print_run_once_json() -> int:
    sessions = run_once()
    print(json.dumps(sessions, ensure_ascii=False))
    return 0
