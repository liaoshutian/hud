"""Small macOS integration helpers."""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
from pathlib import Path


TERM_PROGRAM_APPS = {
    "Apple_Terminal": ("com.apple.Terminal", "Terminal"),
    "iTerm.app": ("com.googlecode.iterm2", "iTerm"),
    "vscode": ("com.microsoft.VSCode", "Visual Studio Code"),
    "WarpTerminal": ("dev.warp.Warp-Stable", "Warp"),
    "WezTerm": ("com.github.wez.wezterm", "WezTerm"),
}

PROCESS_NAME_APPS = {
    "Terminal": ("com.apple.Terminal", "Terminal"),
    "iTerm2": ("com.googlecode.iterm2", "iTerm"),
    "Code": ("com.microsoft.VSCode", "Visual Studio Code"),
    "Code Helper": ("com.microsoft.VSCode", "Visual Studio Code"),
    "Cursor": ("com.todesktop.230313mzl4w4u92", "Cursor"),
    "Warp": ("dev.warp.Warp-Stable", "Warp"),
    "WezTerm": ("com.github.wez.wezterm", "WezTerm"),
}


def frontmost_app() -> tuple[str | None, str | None]:
    """Return the likely originating app without AppleScript automation prompts."""
    env_app = _app_from_environment()
    if env_app != (None, None):
        return env_app
    return _app_from_process_tree(os.getpid())


def _app_from_environment() -> tuple[str | None, str | None]:
    term_program = os.environ.get("TERM_PROGRAM")
    if term_program in TERM_PROGRAM_APPS:
        return TERM_PROGRAM_APPS[term_program]

    bundle_id = os.environ.get("__CFBundleIdentifier")
    if bundle_id:
        name = bundle_id.rsplit(".", 1)[-1]
        return bundle_id, name

    return None, None


def _app_from_process_tree(pid: int) -> tuple[str | None, str | None]:
    seen = set()
    current = pid
    while current and current not in seen:
        seen.add(current)
        info = _process_info(current)
        if info is None:
            return None, None
        ppid, command = info
        app = _app_from_command(command)
        if app != (None, None):
            return app
        current = ppid
    return None, None


def _process_info(pid: int) -> tuple[int, str] | None:
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "ppid=", "-o", "comm="],
            text=True,
            capture_output=True,
            timeout=1,
        )
    except Exception:
        return None
    if result.returncode != 0:
        return None
    line = result.stdout.strip()
    if not line:
        return None
    parts = line.split(maxsplit=1)
    if not parts:
        return None
    try:
        ppid = int(parts[0])
    except ValueError:
        return None
    command = parts[1] if len(parts) > 1 else ""
    return ppid, command


def _app_from_command(command: str) -> tuple[str | None, str | None]:
    path = Path(command)
    for parent in [path, *path.parents]:
        if parent.suffix == ".app":
            info = parent / "Contents" / "Info.plist"
            try:
                payload = plistlib.loads(info.read_bytes())
            except Exception:
                return None, None
            bundle_id = payload.get("CFBundleIdentifier")
            name = payload.get("CFBundleDisplayName") or payload.get("CFBundleName") or parent.stem
            return bundle_id, name

    name = path.name
    for process_name, app in PROCESS_NAME_APPS.items():
        if name == process_name or name.startswith(process_name + " "):
            return app
    return None, None


def open_hud_ui() -> int:
    """Best-effort launch/focus of HUD.app."""
    if shutil.which("hud-ui"):
        return subprocess.call(["hud-ui"])
    if shutil.which("open"):
        for app_name in ("HUD", "hud-ui"):
            result = subprocess.call(["open", "-a", app_name])
            if result == 0:
                return 0
    return 1
