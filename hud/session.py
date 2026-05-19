"""Session registry and runtime path management."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class RuntimePaths:
    runtime_dir: Path
    data_dir: Path

    @property
    def registry_path(self) -> Path:
        return self.runtime_dir / "registry.json"

    @property
    def display_registry_path(self) -> Path:
        return self.runtime_dir / "display_registry.json"

    @property
    def server_pid_path(self) -> Path:
        return self.runtime_dir / "hud-server.pid"

    def session_dir(self, session_id: str) -> Path:
        return self.runtime_dir / "sessions" / session_id

    def snapshot_path(self, session_id: str) -> Path:
        return self.session_dir(session_id) / "snapshot.json"

    def raw_path(self, session_id: str) -> Path:
        return self.session_dir(session_id) / "raw.txt"

    def log_path(self, session_id: str) -> Path:
        return self.data_dir / "logs" / f"{session_id}.log"

    def capture_path(self, session_id: str) -> Path:
        return self.data_dir / "captures" / f"{session_id}.jsonl"


def default_paths() -> RuntimePaths:
    runtime = Path(os.environ.get("HUD_RUNTIME_DIR", "/tmp/hud"))
    data = Path(os.environ.get("HUD_DATA_DIR", str(Path.home() / ".hud")))
    return RuntimePaths(runtime_dir=runtime, data_dir=data)


def ensure_paths(paths: RuntimePaths) -> None:
    paths.runtime_dir.mkdir(parents=True, exist_ok=True)
    (paths.runtime_dir / "sessions").mkdir(parents=True, exist_ok=True)
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    (paths.data_dir / "logs").mkdir(parents=True, exist_ok=True)
    (paths.data_dir / "captures").mkdir(parents=True, exist_ok=True)


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def make_session_name(tool: str, cwd: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    directory = Path(cwd).name or "root"
    stamp = datetime.now().strftime("%m%d_%H%M%S")
    return f"{tool}:{directory}:{stamp}"


def make_session_id(tool: str, cwd: str, name: str) -> str:
    digest = hashlib.sha256(f"{tool}\0{cwd}\0{name}".encode("utf-8")).hexdigest()
    return digest[:16]


def is_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


class SessionRegistry:
    def __init__(self, paths: RuntimePaths | None = None):
        self.paths = paths or default_paths()
        ensure_paths(self.paths)

    def _read_all(self) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self.paths.registry_path.read_text(encoding="utf-8"))
            sessions = payload.get("sessions", [])
            return sessions if isinstance(sessions, list) else []
        except FileNotFoundError:
            return []
        except json.JSONDecodeError:
            return []

    def _write_all(self, sessions: list[dict[str, Any]]) -> None:
        atomic_write_json(self.paths.registry_path, {"sessions": sessions})

    def upsert(self, session: dict[str, Any]) -> dict[str, Any]:
        sessions = [s for s in self._read_all() if s.get("id") != session.get("id")]
        sessions.append(session)
        sessions.sort(key=lambda s: s.get("startedAt", ""))
        self._write_all(sessions)
        return session

    def get(self, selector: str) -> dict[str, Any] | None:
        for session in self.list_sessions(include_exited=True):
            if session.get("id") == selector or session.get("name") == selector:
                return session
        return None

    def list_sessions(self, include_exited: bool = True) -> list[dict[str, Any]]:
        changed = False
        result = []
        for session in self._read_all():
            status = session.get("status")
            pid = int(session.get("pid") or 0)
            if status in {"running", "starting"} and pid and not is_pid_alive(pid):
                session = {**session, "status": "stale", "updatedAt": utc_now()}
                changed = True
            if session.get("status") == "stale":
                changed = True
                continue
            if include_exited or session.get("status") != "exited":
                result.append(session)
        if changed:
            self._write_all(result)
        return result

    def mark_exited(self, session_id: str, latest_text: str = "") -> None:
        sessions = self._read_all()
        for index, session in enumerate(sessions):
            if session.get("id") == session_id:
                sessions[index] = {
                    **session,
                    "status": "exited",
                    "updatedAt": utc_now(),
                    "latestText": latest_text or session.get("latestText", ""),
                }
                break
        self._write_all(sessions)

    def delete(self, selector: str) -> bool:
        sessions = self._read_all()
        kept = [
            session
            for session in sessions
            if session.get("id") != selector and session.get("name") != selector
        ]
        if len(kept) == len(sessions):
            return False
        self._write_all(kept)
        return True

    def kill(self, selector: str) -> bool:
        session = self.get(selector)
        if not session:
            return False
        pid = int(session.get("pid") or 0)
        if pid and is_pid_alive(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        self.mark_exited(session["id"], session.get("latestText", ""))
        return True
