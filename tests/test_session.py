import json
import os
import subprocess
import sys
import time
from pathlib import Path

from hud.session import RuntimePaths, SessionRegistry, make_session_id, make_session_name
from hud.cli import parse_hud_invocation
from hud.cli import main as cli_main
from hud.runner import PtySessionRunner
from hud.runner import resolve_command
from hud.server import run_once
from hud.summary import (
    classify_activity_status,
    classify_terminal_activity,
    rendered_terminal_lines,
    summarize_claude_snapshot,
    summarize_terminal_text,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def make_test_env(tmp_path):
    env = os.environ.copy()
    env["HUD_RUNTIME_DIR"] = str(tmp_path / "runtime")
    env["HUD_DATA_DIR"] = str(tmp_path / "data")
    env["PYTHONPATH"] = str(REPO_ROOT)
    return env


def test_make_session_id_is_stable_and_path_safe():
    first = make_session_id("claude", "/Users/me/project", "work")
    second = make_session_id("claude", "/Users/me/project", "work")

    assert first == second
    assert "/" not in first
    assert len(first) == 16


def test_make_session_name_defaults_to_directory_and_tool():
    assert make_session_name("claude", "/Users/me/project", None).startswith("claude:project")
    assert make_session_name("traecli", "/", None).startswith("traecli:root")
    assert make_session_name("claude", "/tmp/x", "custom") == "custom"


def test_cli_hud_options_before_tool_and_tool_args_after_tool():
    parsed = parse_hud_invocation(["--capture", "--name", "work", "claude", "--resume", "3e4bfdac", "--model", "sonnet"])

    assert parsed.command == "claude"
    assert parsed.name == "work"
    assert parsed.capture is True
    assert parsed.tool_args == ["--resume", "3e4bfdac", "--model", "sonnet"]


def test_cli_args_after_tool_are_not_hud_options():
    parsed = parse_hud_invocation(["claude", "--capture", "--name", "claude-owned"])

    assert parsed.command == "claude"
    assert parsed.name is None
    assert parsed.capture is False
    assert parsed.tool_args == ["--capture", "--name", "claude-owned"]


def test_cli_unknown_command_is_external_tui_tool():
    parsed = parse_hud_invocation(["--capture", "ttadk", "--foo", "bar"])

    assert parsed.command == "ttadk"
    assert parsed.capture is True
    assert parsed.tool_args == ["--foo", "bar"]


def test_cli_builtin_commands_are_not_external_tui_tools():
    parsed = parse_hud_invocation(["list", "--json"])

    assert parsed.command is None
    assert parsed.tool_args == ["list", "--json"]


def test_cli_server_command_is_not_external_tui_tool():
    parsed = parse_hud_invocation(["server", "restart"])

    assert parsed.command is None
    assert parsed.tool_args == ["server", "restart"]


def test_cli_external_tool_auto_starts_server(monkeypatch):
    calls = []

    class FakeRunner:
        def __init__(self, *args, **kwargs):
            calls.append(("runner", args, kwargs))

        def run(self):
            return 0

    monkeypatch.setattr("hud.cli.ensure_server_running", None, raising=False)
    monkeypatch.setattr("hud.server.ensure_server_running", lambda: calls.append(("server", (), {})))
    monkeypatch.setattr("hud.cli.PtySessionRunner", FakeRunner)
    monkeypatch.setattr("hud.cli.resolve_command", lambda tool, args: [tool, *args])

    assert cli_main(["claude", "--resume", "abc"]) == 0
    assert calls[0][0] == "server"
    assert calls[1][0] == "runner"


def test_resolve_command_uses_interactive_shell_for_alias_support(monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/zsh")

    command = resolve_command("Claude", ["--resume", "abc"])

    assert command == ["/bin/zsh", "-ic", 'Claude "$@"', "Claude", "--resume", "abc"]


def test_registry_writes_and_cleans_stale_sessions(tmp_path):
    paths = RuntimePaths(runtime_dir=tmp_path / "runtime", data_dir=tmp_path / "data")
    registry = SessionRegistry(paths)
    alive = registry.upsert(
        {
            "id": "alive",
            "name": "alive",
            "tool": "claude",
            "cwd": str(tmp_path),
            "pid": os.getpid(),
            "startedAt": "2026-05-13T00:00:00Z",
            "updatedAt": "2026-05-13T00:00:01Z",
            "originBundleId": "com.apple.Terminal",
            "originAppName": "Terminal",
            "status": "running",
            "latestText": "hello",
            "rawSnapshotPath": None,
        }
    )
    registry.upsert({**alive, "id": "stale", "pid": 99999999, "name": "stale"})

    cleaned = registry.list_sessions()

    assert [s["id"] for s in cleaned] == ["alive"]
    assert json.loads(paths.registry_path.read_text())["sessions"][0]["id"] == "alive"


def test_registry_delete_removes_exited_session(tmp_path):
    paths = RuntimePaths(runtime_dir=tmp_path / "runtime", data_dir=tmp_path / "data")
    registry = SessionRegistry(paths)
    registry.upsert(
        {
            "id": "done",
            "name": "done",
            "tool": "claude",
            "cwd": str(tmp_path),
            "pid": os.getpid(),
            "startedAt": "2026-05-13T00:00:00Z",
            "updatedAt": "2026-05-13T00:00:01Z",
            "originBundleId": "com.apple.Terminal",
            "originAppName": "Terminal",
            "status": "exited",
            "activityStatus": "completed",
            "latestText": "done",
            "rawSnapshotPath": None,
        }
    )

    assert registry.delete("done") is True
    assert registry.list_sessions() == []


def test_server_run_once_writes_display_registry_from_raw_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("HUD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("HUD_DATA_DIR", str(tmp_path / "data"))
    paths = RuntimePaths(runtime_dir=tmp_path / "runtime", data_dir=tmp_path / "data")
    registry = SessionRegistry(paths)
    raw_path = paths.raw_path("server-session")
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_text("⏺ server parsed output\n✶ Waddling…\n", encoding="utf-8")
    registry.upsert(
        {
            "id": "server-session",
            "name": "server-session",
            "tool": "claude",
            "cwd": str(tmp_path),
            "pid": os.getpid(),
            "startedAt": "2026-05-13T00:00:00Z",
            "updatedAt": "2026-05-13T00:00:01Z",
            "originBundleId": "com.apple.Terminal",
            "originAppName": "Terminal",
            "status": "running",
            "activityStatus": "working",
            "latestText": "stale cli text",
            "rawSnapshotPath": str(raw_path),
        }
    )

    sessions = run_once()
    payload = json.loads(paths.display_registry_path.read_text(encoding="utf-8"))

    assert sessions[0]["latestText"] == "server parsed output"
    assert payload["sessions"][0]["latestText"] == "server parsed output"
    assert payload["sessions"][0]["displaySource"] == "hud-server"


def test_registry_keeps_sessions_in_start_time_order(tmp_path):
    paths = RuntimePaths(runtime_dir=tmp_path / "runtime", data_dir=tmp_path / "data")
    registry = SessionRegistry(paths)
    base = {
        "tool": "claude",
        "cwd": str(tmp_path),
        "pid": os.getpid(),
        "updatedAt": "2026-05-13T00:00:10Z",
        "originBundleId": "com.apple.Terminal",
        "originAppName": "Terminal",
        "status": "running",
        "activityStatus": "working",
        "latestText": "",
        "rawSnapshotPath": None,
    }
    registry.upsert({**base, "id": "second", "name": "second", "startedAt": "2026-05-13T00:00:02Z"})
    registry.upsert({**base, "id": "first", "name": "first", "startedAt": "2026-05-13T00:00:01Z"})

    assert [session["id"] for session in registry.list_sessions()] == ["first", "second"]


def test_runner_started_at_stays_stable_across_snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("HUD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("HUD_DATA_DIR", str(tmp_path / "data"))

    runner = PtySessionRunner("traecli", ["echo", "ok"], name="stable")
    first = runner._base_session(pid=os.getpid(), status="running", latest_text="one")
    second = runner._base_session(pid=os.getpid(), status="running", latest_text="two")

    assert first["startedAt"] == second["startedAt"]
    assert first["updatedAt"] <= second["updatedAt"]


def test_runner_throttles_running_snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("HUD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("HUD_DATA_DIR", str(tmp_path / "data"))

    runner = PtySessionRunner("traecli", ["echo", "ok"], name="throttle")
    runner.output.extend(b"first output")
    assert runner._write_snapshot(os.getpid(), "running") == "first output"

    runner.output.extend(b" second")
    assert runner._write_snapshot(os.getpid(), "running") == ""

    assert json.loads((tmp_path / "runtime" / "registry.json").read_text())["sessions"][0]["latestText"] == "first output"


def test_runner_force_snapshot_bypasses_throttle(tmp_path, monkeypatch):
    monkeypatch.setenv("HUD_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("HUD_DATA_DIR", str(tmp_path / "data"))

    runner = PtySessionRunner("traecli", ["echo", "ok"], name="force")
    runner.output.extend(b"first output")
    runner._write_snapshot(os.getpid(), "running")
    runner.output.extend(b" second")

    assert runner._write_snapshot(os.getpid(), "running", force=True) == "first output second"


def test_claude_summary_prefers_latest_output_block():
    snapshot = {
        "blocks": [
            {"_type": "UserInput", "text": "write tests"},
            {"_type": "OutputBlock", "content": "older response"},
            {"_type": "OutputBlock", "content": "newer response\nwith detail"},
        ],
        "status_line": {"raw": "thinking"},
    }

    assert summarize_claude_snapshot(snapshot) == "newer response with detail"


def test_generic_terminal_summary_uses_recent_meaningful_lines():
    text = "\x1b[32mWelcome\x1b[0m\n\n> prompt\nlatest answer line\n   \nsecond line"

    assert summarize_terminal_text(text, max_lines=2) == "latest answer line / second line"


def test_terminal_summary_prefers_latest_claude_output_bullet_over_tool_noise():
    text = """
> 总结下 verify skill的进展
● 让我查看 verify skill 的相关文件。
Searched for 1 pattern, read 1 file, listed 2 directories
⏺ 以下是 vne-cdn-config-verify skill 的当前进展：

---
进展总结

已完成

SKILL.md (workflow 定义) - 7 步完整 workflow:
1. 确认域名
"""

    assert summarize_terminal_text(text) == "以下是 vne-cdn-config-verify skill 的当前进展："


def test_terminal_summary_treats_recap_as_valid_assistant_content():
    text = """
● 正在检查 query 路径
Searched for 1 pattern, read 1 file
※ recap: vne-cdn-config-verify skill 已有完整脚本和单测，核心 workflow 跑通。下一步确认 vne-cdn-config-query 路径失效问题是否影响变更历史查询。
"""

    assert (
        summarize_terminal_text(text)
        == "vne-cdn-config-verify skill 已有完整脚本和单测，核心 workflow 跑通。下一步确认 vne-cdn-config-query 路径失效问题是否影响变更历史查询。"
    )


def test_terminal_summary_detects_edit_confirmation_prompt():
    text = """
● Update(business/vne-cdn-config-deploy/SKILL.md)

Opened changes in Visual Studio Code

Save file to continue…

Do you want to make this edit to SKILL.md?
› 1. Yes
  2. Yes, allow all edits during this session (shift+tab)
  3. No

Esc to cancel · Tab to amend
"""

    latest = summarize_terminal_text(text)

    assert latest == "Do you want to make this edit to SKILL.md?"
    assert classify_activity_status(latest, "running") == "needs_attention"


def test_terminal_summary_detects_bash_permission_prompt_with_command_context():
    text = """
────────────────────────────────────────────────────────────────────────
 Bash command

   npm run dev > /tmp/nuxt_dev.log 2>&1 &
   echo "Started with PID $!"
   Start Nuxt dev server from correct app directory

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and always allow access to tmp/ from this project
   3. No
"""

    latest = summarize_terminal_text(text)

    assert latest == 'Do you want to proceed? npm run dev > /tmp/nuxt_dev.log 2>&1 &'
    assert classify_activity_status(latest, "running") == "needs_attention"


def test_terminal_summary_restores_spaces_from_cursor_forward_ansi():
    text = "Do\x1b[1Cyou\x1b[1Cwant\x1b[1Cto\x1b[1Cproceed?\n❯\x1b[1C1. Yes"

    latest = summarize_terminal_text(text)

    assert latest == "Do you want to proceed?"
    assert classify_activity_status(latest, "running") == "needs_attention"


def test_terminal_summary_ignores_interrupted_input_prompt_status():
    text = """
────────────────────────────────────────────────────────────────────────
Bash command

  fornax-cli prompt release create --prompt-id 7590090080943479810
  Create release task

Do you want to proceed?
❯ 1. Yes
  2. Yes, and always allow
  3. No

● BOE 发布完成。

- 版本： 0.0.10
- 变更： 去掉 results 字段输出
- 发布： BOE ✓，online 待你测试后手动执行

online 发布命令备用：
fornax-cli prompt release create --prompt-id 7590090080943479810 --commit-version 0.0.10 --env online

* Baked for 45s

────────────────────────────────────────────────────────────────────────
⏺
Interrupted · What should Claude do instead?
────────────────────────────────────────────────────────────────────────
❯
────────────────────────────────────────────────────────────────────────
[Sonnet 4.6 | Pro] │ evals git:(feat/liaolong.rex*)
Context ██░░░░░░░░ 40% │ Usage █░░░░░░░░░ 6% (4h 5m / 5h)
2 MCPs
◐ Read: .../eval.py | ◐ Skill | ✓ Bash ×9 | ✓ Edit ×11 | ✓ Read ×1
⏵⏵ bypass permissions on (shift+tab to cycle)
"""

    latest = summarize_terminal_text(text)

    assert latest == "BOE 发布完成。"
    assert classify_terminal_activity(text, latest, "running") == "completed"


def test_terminal_summary_prefers_api_error_over_stale_answer():
    text = """
⏺ 我没有启动任何环境。

⎿  API Error: The socket connection was closed unexpectedly. For more information, pass `verbose: true`
✻ Sautéed for 2m 34s
────────────────────────────────────────────────────────────────────────
❯
[Sonnet 4.6 | Pro] │ talebook git:(master)
Context ████░░░░░░ 37% │ Usage ██░░░░░░░░ 18% (4h 1m / 5h)
◐ Write: .../test_talebook_v2.py | ✓ Bash ×17 | ✓ Write ×1 | ✓ Read ×1
⏵⏵ bypass permissions on (shift+tab to cycle)
"""

    latest = summarize_terminal_text(text)

    assert latest.startswith("API Error: The socket connection was closed unexpectedly")
    assert classify_terminal_activity(text, latest, "running") == "needs_attention"


def test_terminal_summary_ignores_claude_activity_status_lines():
    text = """
⏺ BOE 发布完成。
Moseying...
Moseying... 7
Moseying...
✶ Waddling...
Waddling... 7
\x1b[38;2;219;126;79m✽\x1b[1CWaddling… \x1b[28C\x1b[38;2;192;186;167malmost done thinking with xhigh effort\x1b[39m
✢ Waddling…
9
· Waddling… 9
·
8;2;153;153;153m5
3 0s · timeout 10m)
?2026h
3 0s · ↑ 452 tokens · thought for 3s)
Checking for updates
xhigh · /effort
Deciphering…
✢ Tomfoolering… 3
Tomfoolering…
e p
c h
er ng
W d
a l
dd in
g…
↓
"""

    assert summarize_terminal_text(text) == "BOE 发布完成。"


def test_terminal_replay_collapses_cursor_repaint_fragments():
    text = "⏺ 正式输出\n" + "\x1b[2A\x1b[2KW\x1b[1Ba l\x1b[1Addling…\x1b[1B\x1b[2K"

    rendered = rendered_terminal_lines(text)

    assert rendered == ["W ddling…"]
    assert summarize_terminal_text(text) == "正式输出"


def test_terminal_summary_filters_coco_reasoning_lines():
    text = """
⏺ 依赖安装完成。
✢ Thinking... (93s  ↓ 2.0 kB)
  ⎿ ✓ 安装依赖
╭────────────────────────╮
│ > Ask anything...      │
╰────────────────────────╯
Let me parse
User request: "给BOE环境的域名 boe-skill-test01.rexliao.cn 增加UA黑名单：curl"
Let me parse this:
1. **
❋ Thinking... (93s  ↓ 2.0 kB)
"""

    assert summarize_terminal_text(text) == "依赖安装完成。"


def test_activity_status_detects_new_working_completed_attention_and_stopped():
    assert classify_activity_status("", "starting") == "new"
    assert classify_activity_status("● 正在读取文件", "running") == "working"
    assert classify_activity_status("所有测试已完成，10 passed", "running") == "completed"
    assert classify_activity_status("Do you want to allow this command?", "running") == "needs_attention"
    assert classify_activity_status("Permission denied: missing token", "running") == "needs_attention"
    assert classify_activity_status("finished", "exited") == "stopped"


def test_terminal_activity_detects_completed_when_prompt_returns_after_answer():
    text = """
⏺ 核心改动：
- 第 2 步改为状态表驱动的自适应判断

────────────────────────
❯
"""

    latest = summarize_terminal_text(text)

    assert latest == "核心改动："
    assert classify_terminal_activity(text, latest, "running") == "completed"


def test_terminal_activity_stays_working_during_processing():
    text = """
⏺ 核心改动：
✶ Processing… (34s · ↓2.5k tokens)
"""

    latest = summarize_terminal_text(text)

    assert latest == "核心改动："
    assert classify_terminal_activity(text, latest, "running") == "working"


def test_cli_run_fake_tui_updates_snapshot_and_list(tmp_path):
    env = make_test_env(tmp_path)
    fake = (
        "import sys,time;"
        "print('booting fake tui', flush=True);"
        "time.sleep(0.2);"
        "print('latest fake response', flush=True)"
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "hud.cli",
            "run",
            "--tool",
            "traecli",
            "--name",
            "fake",
            "--",
            sys.executable,
            "-c",
            fake,
        ],
        env=env,
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 0
    assert "latest fake response" in result.stdout

    listed = subprocess.run(
        [sys.executable, "-m", "hud.cli", "list", "--json"],
        env=env,
        text=True,
        capture_output=True,
        timeout=5,
    )

    sessions = json.loads(listed.stdout)
    assert sessions[0]["name"] == "fake"
    assert sessions[0]["status"] == "exited"
    assert sessions[0]["activityStatus"] == "stopped"
    assert sessions[0]["latestText"] == "latest fake response"


def test_cli_capture_writes_transmission_jsonl(tmp_path):
    env = make_test_env(tmp_path)
    fake = "import sys,time; print('capture hello', flush=True); time.sleep(0.2)"

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "hud.cli",
            "run",
            "--tool",
            "traecli",
            "--name",
            "capture",
            "--capture",
            "--",
            sys.executable,
            "-c",
            fake,
        ],
        env=env,
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 0
    sessions = json.loads(
        subprocess.run(
            [sys.executable, "-m", "hud.cli", "list", "--json"],
            env=env,
            text=True,
            capture_output=True,
            timeout=5,
        ).stdout
    )
    capture_path = Path(sessions[0]["captureLogPath"])
    records = [json.loads(line) for line in capture_path.read_text().splitlines()]

    assert capture_path.exists()
    assert {record["event"] for record in records} >= {"process_start", "pty_output", "snapshot", "process_exit"}
    assert any(record.get("textPreview") == "capture hello\r\n" for record in records)
    assert any(record.get("latestText") == "capture hello" for record in records)


def test_cli_kill_marks_session_exited(tmp_path):
    env = make_test_env(tmp_path)
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "hud.cli",
            "run",
            "--tool",
            "traecli",
            "--name",
            "sleepy",
            "--",
            sys.executable,
            "-c",
            "import time; print('sleepy ready', flush=True); time.sleep(30)",
        ],
        env=env,
        cwd=tmp_path,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            listed = subprocess.run(
                [sys.executable, "-m", "hud.cli", "list", "--json"],
                env=env,
                text=True,
                capture_output=True,
                timeout=5,
            )
            sessions = json.loads(listed.stdout)
            if sessions:
                break
            time.sleep(0.1)
        assert sessions and sessions[0]["name"] == "sleepy"

        killed = subprocess.run(
            [sys.executable, "-m", "hud.cli", "kill", "sleepy"],
            env=env,
            text=True,
            capture_output=True,
            timeout=5,
        )

        assert killed.returncode == 0
        process.wait(timeout=5)
    finally:
        if process.poll() is None:
            process.kill()
