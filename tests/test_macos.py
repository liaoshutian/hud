import os

from hud import macos


def test_frontmost_app_uses_term_program_without_osascript(monkeypatch):
    monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")

    def fail_if_called(*_args, **_kwargs):
        raise AssertionError("frontmost_app must not invoke subprocess for iTerm")

    monkeypatch.setattr(macos.subprocess, "run", fail_if_called)

    assert macos.frontmost_app() == ("com.googlecode.iterm2", "iTerm")


def test_frontmost_app_maps_vscode_terminal(monkeypatch):
    monkeypatch.setenv("TERM_PROGRAM", "vscode")
    monkeypatch.setenv("VSCODE_CWD", "/Users/me/project")

    assert macos.frontmost_app() == ("com.microsoft.VSCode", "Visual Studio Code")
