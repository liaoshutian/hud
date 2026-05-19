"""Command-line entrypoint for HUD."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass

from .runner import PtySessionRunner, resolve_command, run_command_for_tests, run_ui_open
from .session import SessionRegistry


@dataclass
class ToolInvocation:
    name: str | None
    capture: bool
    command: str | None
    tool_args: list[str]


def _add_tool_parser(subparsers, tool: str) -> None:
    parser = subparsers.add_parser(tool, help=f"run {tool} under HUD")
    parser.add_argument("args", nargs=argparse.REMAINDER)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hud")
    parser.add_argument("--name", help="session display name for the next TUI command")
    parser.add_argument("--capture", action="store_true", help="record PTY traffic and HUD decisions to JSONL")
    subparsers = parser.add_subparsers(dest="command", required=True)
    _add_tool_parser(subparsers, "claude")
    _add_tool_parser(subparsers, "traecli")

    run_parser = subparsers.add_parser("run", help=argparse.SUPPRESS)
    run_parser.add_argument("--tool", required=True)
    run_parser.add_argument("--name")
    run_parser.add_argument("--capture", action="store_true")
    run_parser.add_argument("cmd", nargs=argparse.REMAINDER)

    list_parser = subparsers.add_parser("list", help="list HUD sessions")
    list_parser.add_argument("--json", action="store_true")

    kill_parser = subparsers.add_parser("kill", help="kill a HUD session")
    kill_parser.add_argument("selector")

    server_parser = subparsers.add_parser("server", help="manage hud-server")
    server_sub = server_parser.add_subparsers(dest="server_command", required=True)
    for command in ("start", "stop", "restart", "status", "run", "run-once"):
        server_sub.add_parser(command, help=f"{command} hud-server")

    ui_parser = subparsers.add_parser("ui", help="manage hud-ui")
    ui_sub = ui_parser.add_subparsers(dest="ui_command", required=True)
    ui_sub.add_parser("open", help="open hud-ui")
    return parser


def _strip_separator(args: list[str]) -> list[str]:
    return args[1:] if args and args[0] == "--" else args


def parse_hud_invocation(args: list[str]) -> ToolInvocation:
    """Parse `hud [hud-options] <tool> [tool-options]`."""
    name = None
    capture = False
    index = 0
    builtin_commands = {"list", "kill", "server", "ui", "run", "-h", "--help"}
    while index < len(args):
        arg = args[index]
        if arg in builtin_commands:
            return ToolInvocation(name=name, capture=capture, command=None, tool_args=args[index:])
        if not arg.startswith("-"):
            return ToolInvocation(name=name, capture=capture, command=arg, tool_args=args[index + 1 :])
        if arg == "--capture":
            capture = True
            index += 1
            continue
        if arg == "--name":
            if index + 1 >= len(args):
                raise SystemExit("hud: --name requires a value")
            name = args[index + 1]
            index += 2
            continue
        if arg.startswith("--name="):
            name = arg.split("=", 1)[1]
            index += 1
            continue
        break
    return ToolInvocation(name=name, capture=capture, command=None, tool_args=args[index:])


def parse_tool_invocation(args: list[str]) -> ToolInvocation:
    """Backward-compatible helper: parse args after a tool as pure passthrough."""
    return ToolInvocation(name=None, capture=False, command=None, tool_args=_strip_separator(args))


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    invocation = parse_hud_invocation(argv)
    if invocation.command:
        from .server import ensure_server_running

        ensure_server_running()
        command = resolve_command(invocation.command, invocation.tool_args)
        return PtySessionRunner(invocation.command, command, invocation.name, capture=invocation.capture).run()

    parser = build_parser()
    args = parser.parse_args(argv)
    registry = SessionRegistry()

    if args.command == "run":
        command = _strip_separator(args.cmd)
        return run_command_for_tests(args.tool, command, args.name, capture=args.capture)

    if args.command == "list":
        sessions = registry.list_sessions()
        if args.json:
            print(json.dumps(sessions, ensure_ascii=False))
        elif sessions:
            for session in sessions:
                print(
                    f"{session['id']}  {session['status']:<7} "
                    f"{session['tool']:<7} {session['name']}  {session.get('latestText', '')}"
                )
        else:
            print("No HUD sessions.")
        return 0

    if args.command == "kill":
        if registry.kill(args.selector):
            print(f"killed {args.selector}")
            return 0
        print(f"session not found: {args.selector}", file=sys.stderr)
        return 1

    if args.command == "ui" and args.ui_command == "open":
        return run_ui_open()

    if args.command == "server":
        from .server import (
            print_run_once_json,
            restart_server,
            serve_forever,
            start_server,
            status_server,
            stop_server,
        )

        if args.server_command == "start":
            return start_server()
        if args.server_command == "stop":
            return stop_server()
        if args.server_command == "restart":
            return restart_server()
        if args.server_command == "status":
            return status_server()
        if args.server_command == "run":
            return serve_forever()
        if args.server_command == "run-once":
            return print_run_once_json()

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
