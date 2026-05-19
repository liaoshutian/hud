"""PTY runner that mirrors a TUI while updating HUD snapshots."""

from __future__ import annotations

import base64
import json
import os
import pty
import shlex
import select
import signal
import subprocess
import sys
import termios
import time
import tty
from typing import Sequence

from .macos import frontmost_app
from .session import (
    SessionRegistry,
    atomic_write_json,
    default_paths,
    make_session_id,
    make_session_name,
    utc_now,
)
from .summary import summarize_terminal_text

MAX_OUTPUT_BYTES = 200_000
RAW_SNAPSHOT_BYTES = 80_000
SNAPSHOT_INTERVAL_SECONDS = 0.75


def _set_winsize(fd: int) -> None:
    try:
        import fcntl
        import struct

        size = fcntl.ioctl(sys.stdin.fileno(), termios.TIOCGWINSZ, b"\0" * 8)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, size)
    except Exception:
        pass


class CaptureLogger:
    def __init__(self, path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = open(self.path, "a", encoding="utf-8", buffering=1)

    def write(self, event: str, **payload) -> None:
        record = {"ts": utc_now(), "event": event, **payload}
        self._handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def write_bytes(self, event: str, data: bytes, **payload) -> None:
        self.write(
            event,
            byteCount=len(data),
            bytesBase64=base64.b64encode(data).decode("ascii"),
            textPreview=data.decode("utf-8", errors="replace")[:2000],
            **payload,
        )

    def close(self) -> None:
        self._handle.close()


class PtySessionRunner:
    def __init__(
        self,
        tool: str,
        command: Sequence[str],
        name: str | None = None,
        capture: bool = False,
    ):
        self.tool = tool
        self.command = list(command)
        self.cwd = os.getcwd()
        self.name = make_session_name(tool, self.cwd, name)
        self.session_id = make_session_id(tool, self.cwd, self.name)
        self.paths = default_paths()
        self.registry = SessionRegistry(self.paths)
        self.output = bytearray()
        self.started_at = utc_now()
        self.last_snapshot_at = 0.0
        self.origin_bundle_id, self.origin_app_name = frontmost_app()
        self.capture_logger = CaptureLogger(self.paths.capture_path(self.session_id)) if capture else None

    def _base_session(self, pid: int, status: str, latest_text: str = "") -> dict:
        now = utc_now()
        return {
            "id": self.session_id,
            "name": self.name,
            "tool": self.tool,
            "cwd": self.cwd,
            "pid": pid,
            "startedAt": self.started_at,
            "updatedAt": now,
            "originBundleId": self.origin_bundle_id,
            "originAppName": self.origin_app_name,
            "status": status,
            "activityStatus": "new" if status == "starting" else ("stopped" if status == "exited" else "working"),
            "latestText": latest_text,
            "rawSnapshotPath": str(self.paths.raw_path(self.session_id)),
            "captureLogPath": str(self.capture_logger.path) if self.capture_logger else None,
        }

    def _compact_output_buffer(self) -> None:
        if len(self.output) > MAX_OUTPUT_BYTES:
            del self.output[: len(self.output) - MAX_OUTPUT_BYTES]

    def _write_snapshot(self, pid: int, status: str, force: bool = False) -> str:
        now_monotonic = time.monotonic()
        if not force and status == "running" and now_monotonic - self.last_snapshot_at < SNAPSHOT_INTERVAL_SECONDS:
            return ""
        self.last_snapshot_at = now_monotonic
        self._compact_output_buffer()
        text = self.output.decode("utf-8", errors="replace")
        latest = summarize_terminal_text(text, max_lines=1 if status == "exited" else 3)
        raw_path = self.paths.raw_path(self.session_id)
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(text[-RAW_SNAPSHOT_BYTES:], encoding="utf-8", errors="replace")
        session = self._base_session(pid, status, latest)
        session["updatedAt"] = utc_now()
        atomic_write_json(self.paths.snapshot_path(self.session_id), session)
        self.registry.upsert(session)
        if self.capture_logger:
            self.capture_logger.write(
                "snapshot",
                processStatus=status,
                activityStatus=session["activityStatus"],
                latestText=latest,
                rawSnapshotPath=session["rawSnapshotPath"],
            )
        return latest

    def _collect_exit_code(self, pid: int, wait: bool = False) -> tuple[bool, int]:
        try:
            waited_pid, status = os.waitpid(pid, 0 if wait else os.WNOHANG)
        except ChildProcessError:
            return True, 0
        if waited_pid != pid:
            return False, 1
        if os.WIFEXITED(status):
            return True, os.WEXITSTATUS(status)
        if os.WIFSIGNALED(status):
            return True, 128 + os.WTERMSIG(status)
        return False, 1

    def run(self) -> int:
        if not self.command:
            print("hud: missing command", file=sys.stderr)
            return 2

        pid, master_fd = pty.fork()
        if pid == 0:
            os.execvp(self.command[0], self.command)

        if self.capture_logger:
            self.capture_logger.write(
                "process_start",
                sessionId=self.session_id,
                name=self.name,
                tool=self.tool,
                command=self.command,
                cwd=self.cwd,
                pid=pid,
                originBundleId=self.origin_bundle_id,
                originAppName=self.origin_app_name,
            )
        self._write_snapshot(pid, "starting", force=True)
        old_tty = None
        if sys.stdin.isatty():
            old_tty = termios.tcgetattr(sys.stdin.fileno())
            tty.setraw(sys.stdin.fileno())
        _set_winsize(master_fd)

        def resize_handler(_signum, _frame):
            _set_winsize(master_fd)

        previous_winch = signal.signal(signal.SIGWINCH, resize_handler)
        exit_code = 1
        try:
            while True:
                readable, _, _ = select.select([master_fd, sys.stdin.fileno()], [], [], 0.2)
                if master_fd in readable:
                    try:
                        data = os.read(master_fd, 4096)
                    except OSError:
                        data = b""
                    if not data:
                        break
                    self.output.extend(data)
                    if self.capture_logger:
                        self.capture_logger.write_bytes("pty_output", data)
                    os.write(sys.stdout.fileno(), data)
                    self._write_snapshot(pid, "running")
                if sys.stdin.fileno() in readable:
                    data = os.read(sys.stdin.fileno(), 4096)
                    if data:
                        if self.capture_logger:
                            self.capture_logger.write_bytes("stdin_input", data)
                        os.write(master_fd, data)
                try:
                    exited, collected_code = self._collect_exit_code(pid)
                    if exited:
                        exit_code = collected_code
                        break
                except ChildProcessError:
                    break
        finally:
            if exit_code == 1:
                exited, collected_code = self._collect_exit_code(pid, wait=True)
                if exited:
                    exit_code = collected_code
            signal.signal(signal.SIGWINCH, previous_winch)
            if old_tty is not None:
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_tty)
            try:
                os.close(master_fd)
            except OSError:
                pass
            latest = self._write_snapshot(pid, "exited", force=True)
            self.registry.mark_exited(self.session_id, latest)
            if self.capture_logger:
                self.capture_logger.write("process_exit", exitCode=exit_code, latestText=latest)
                self.capture_logger.close()
        return exit_code


def resolve_command(tool: str, args: Sequence[str]) -> list[str]:
    shell = os.environ.get("SHELL") or "/bin/sh"
    quoted_tool = shlex.quote(tool)
    return [shell, "-ic", f"{quoted_tool} \"$@\"", tool, *args]


def run_ui_open() -> int:
    from .macos import open_hud_ui

    return open_hud_ui()


def run_command_for_tests(tool: str, command: Sequence[str], name: str | None, capture: bool = False) -> int:
    return PtySessionRunner(tool=tool, command=command, name=name, capture=capture).run()
