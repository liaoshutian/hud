"""Plain-text summary helpers for HUD session rows."""

from __future__ import annotations

import re
from typing import Any

CURSOR_FORWARD_RE = re.compile(r"\x1b\[(?P<count>\d*)C")
OSC_RE = re.compile(r"\x1b\].*?(?:\x07|\x1b\\)")
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
WHITESPACE_RE = re.compile(r"[ \t]+")
CLAUDE_OUTPUT_RE = re.compile(r"^[\s│┃║]*[●⏺⚫•◉◦]\s*(?P<text>.+)$")
RECAP_RE = re.compile(r"^[\s│┃║]*※\s*recap:\s*(?P<text>.+)$", re.IGNORECASE)
QUESTION_PROMPT_RE = re.compile(
    r"^(?P<text>Do you want .+\?|Would you like .+\?|.+\?)$",
    re.IGNORECASE,
)
OPTION_LINE_RE = re.compile(r"^[›>❯]?\s*\d+[.)]\s+.+$")
ACTIVITY_STATUS_RE = re.compile(
    r"^(?:[·✢-✿*]\s*)?"
    r"(?:[A-Za-z]+ing|Churned|Baked|Sautéed|Sauteed)"
    r"(?:\.\.\.| for\b|…|\b).*$",
    re.IGNORECASE,
)
NOISE_PREFIXES = (
    "Bash(",
    "Read(",
    "Edit(",
    "Write(",
    "Update(",
    "Grep(",
    "Glob(",
    "LS(",
    "Task(",
    "TodoWrite(",
    "Searched for ",
    "Read ",
    "Listed ",
    "Opened changes in ",
    "Save file to continue",
    "Esc to cancel",
    "Interrupted · What should Claude do instead?",
    "Press Ctrl-C again",
    "Resume this session with:",
    "Thinking",
    "Processing",
    "Deciphering",
    "Moseying",
    "Baked for ",
    "Churned for ",
    "Sautéed for ",
)
NOISE_CONTAINS = (
    "[Sonnet ",
    "Context ",
    "Usage ",
    "MCPs",
    "bypass permissions on",
    "accept edits on",
    "skill descriptions dropped",
    "git:(",
    " thought for ",
    " tokens",
    "/effort",
    "/eff",
    "Checking for updates",
    "Bash ×",
    "Read ×",
    "AskUserQuestion ×",
    "ctrl+r to search",
    "Ask anything",
    "accept all tools",
    "shell mode",
    "command mode",
    "new line",
    "GLM-",
)
NEEDS_ATTENTION_PATTERNS = (
    "do you want",
    "allow this",
    "permission denied",
    "permission",
    "approval",
    "approve",
    "error:",
    "traceback",
    "failed",
    "failure",
    "blocked",
    "需要",
    "确认",
    "允许",
    "权限",
    "失败",
    "错误",
    "报错",
    "阻塞",
)
COMPLETED_PATTERNS = (
    "completed",
    "complete",
    "done",
    "success",
    "succeeded",
    "passed",
    "build complete",
    "已完成",
    "完成",
    "成功",
    "通过",
)
ACTIVE_PATTERNS = (
    "thinking",
    "processing",
    "wandering",
    "reading ",
    "running ",
    "writing ",
    "editing ",
    "searching",
    "读取",
    "处理中",
    "正在",
)
INPUT_PROMPT_RE = re.compile(r"^[\s│┃║]*[❯>]$")


def clean_text(text: str) -> str:
    """Strip terminal escape codes and collapse whitespace."""
    text = CURSOR_FORWARD_RE.sub(lambda match: " " * int(match.group("count") or "1"), text)
    text = OSC_RE.sub("", text)
    text = ANSI_RE.sub("", text)
    text = text.replace("\r", "\n")
    text = WHITESPACE_RE.sub(" ", text)
    return text.strip()


def inline_text(text: str) -> str:
    return clean_text(text).replace("\n", " ")


def summarize_terminal_text(text: str, max_lines: int = 3, max_chars: int = 260) -> str:
    """Return the latest meaningful terminal lines as one compact row string."""
    screen_lines = rendered_terminal_lines(text)
    raw_lines = cleaned_lines(text)
    lines = screen_lines or raw_lines
    if not lines and not raw_lines:
        return ""

    hud_line = latest_hud_line(raw_lines) or latest_hud_line(lines)
    if hud_line:
        return hud_line[:max_chars].rstrip()

    meaningful = [line for line in lines if is_meaningful_fallback_line(line)]
    summary = " / ".join(meaningful[-max_lines:])
    return summary[:max_chars].rstrip()


def classify_activity_status(latest_text: str, process_status: str) -> str:
    """Classify the useful HUD state independently from process lifetime."""
    lowered = clean_text(latest_text).lower()
    if any(pattern in lowered for pattern in NEEDS_ATTENTION_PATTERNS):
        return "needs_attention"
    if process_status == "starting":
        return "new"
    if process_status in {"exited", "stale", "stopped"}:
        return "stopped"
    if any(pattern in lowered for pattern in COMPLETED_PATTERNS):
        return "completed"
    return "working"


def classify_terminal_activity(text: str, latest_text: str, process_status: str) -> str:
    """Classify activity using both the selected content and terminal context."""
    basic = classify_activity_status(latest_text, process_status)
    if basic in {"needs_attention", "completed", "new", "stopped"}:
        return basic

    lines = cleaned_lines(text)
    tail = " ".join(lines[-12:]).lower()
    if any(pattern in tail for pattern in ACTIVE_PATTERNS):
        return "working"
    if latest_text and any(INPUT_PROMPT_RE.match(line) for line in lines[-8:]):
        return "completed"
    return "working"


def cleaned_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        cleaned = clean_text(raw)
        if cleaned:
            lines.append(cleaned)
    return lines


def rendered_terminal_lines(text: str, rows: int = 120, cols: int = 240) -> list[str]:
    """Replay common terminal cursor controls into a final screen buffer."""
    pyte_lines = rendered_terminal_lines_pyte(text, rows=rows, cols=cols)
    if pyte_lines:
        return pyte_lines

    return rendered_terminal_lines_basic(text, rows=rows, cols=cols)


def rendered_terminal_lines_pyte(text: str, rows: int = 120, cols: int = 240) -> list[str]:
    """Replay terminal output with pyte when available."""
    try:
        import pyte
    except ImportError:
        return []

    try:
        screen = pyte.Screen(cols, rows)
        stream = pyte.Stream(screen)
        stream.feed(text)
        return [clean_text(line.rstrip()) for line in screen.display if clean_text(line.rstrip())]
    except Exception:
        return []


def rendered_terminal_lines_basic(text: str, rows: int = 120, cols: int = 240) -> list[str]:
    """Fallback replay for common terminal cursor controls."""
    screen = [[" "] * cols]
    row = 0
    col = 0
    index = 0

    def ensure_row(target: int) -> None:
        nonlocal row
        if target >= rows:
            overflow = target - rows + 1
            for _ in range(min(overflow, len(screen))):
                screen.pop(0)
            while len(screen) < rows:
                screen.append([" "] * cols)
            row = rows - 1
            return
        while target >= len(screen):
            screen.append([" "] * cols)

    def newline() -> None:
        nonlocal row, col
        row += 1
        col = 0
        ensure_row(row)

    def parse_params(sequence: str) -> list[int]:
        body = sequence[:-1]
        if body.startswith("?"):
            body = body[1:]
        values = []
        for part in body.split(";"):
            if not part:
                values.append(0)
            else:
                try:
                    values.append(int(part))
                except ValueError:
                    values.append(0)
        return values or [0]

    def apply_csi(sequence: str) -> None:
        nonlocal row, col, screen
        if not sequence:
            return
        final = sequence[-1]
        params = parse_params(sequence)
        count = params[0] or 1
        if final == "A":
            row = max(0, row - count)
        elif final == "B":
            row = min(rows - 1, row + count)
            ensure_row(row)
        elif final == "C":
            col = min(cols - 1, col + count)
        elif final == "D":
            col = max(0, col - count)
        elif final == "G":
            col = min(cols - 1, max(0, count - 1))
        elif final in {"H", "f"}:
            row = min(rows - 1, max(0, (params[0] or 1) - 1))
            col = min(cols - 1, max(0, (params[1] if len(params) > 1 and params[1] else 1) - 1))
            ensure_row(row)
        elif final == "K":
            mode = params[0]
            ensure_row(row)
            if mode == 1:
                for c in range(0, col + 1):
                    screen[row][c] = " "
            elif mode == 2:
                screen[row] = [" "] * cols
            else:
                for c in range(col, cols):
                    screen[row][c] = " "
        elif final == "J" and params[0] == 2:
            screen = [[" "] * cols]
            row = 0
            col = 0

    while index < len(text):
        char = text[index]
        if char == "\x1b":
            if index + 1 < len(text) and text[index + 1] == "[":
                end = index + 2
                while end < len(text) and not ("@" <= text[end] <= "~"):
                    end += 1
                if end < len(text):
                    apply_csi(text[index + 2 : end + 1])
                    index = end + 1
                    continue
            if index + 1 < len(text) and text[index + 1] == "]":
                end = index + 2
                while end < len(text):
                    if text[end] == "\x07":
                        end += 1
                        break
                    if text[end] == "\x1b" and end + 1 < len(text) and text[end + 1] == "\\":
                        end += 2
                        break
                    end += 1
                index = end
                continue
            index += 1
            continue
        if char == "\r":
            col = 0
        elif char == "\n":
            newline()
        elif char == "\b":
            col = max(0, col - 1)
        elif char >= " ":
            ensure_row(row)
            screen[row][col] = char
            if col < cols - 1:
                col += 1
            else:
                newline()
        index += 1

    return [clean_text("".join(line).rstrip()) for line in screen if clean_text("".join(line).rstrip())]


def latest_assistant_line(lines: list[str]) -> str:
    """Extract the newest Claude-style assistant output line from terminal text."""
    for line in reversed(lines):
        candidate = assistant_text(line)
        if candidate:
            return candidate
    return ""


def latest_hud_line(lines: list[str]) -> str:
    """Find the newest terminal event worth showing in the HUD row."""
    for index in range(len(lines) - 1, -1, -1):
        candidate = clean_text(lines[index])
        if not candidate or not is_meaningful_content_line(candidate):
            continue
        if OPTION_LINE_RE.match(candidate):
            continue

        if QUESTION_PROMPT_RE.match(candidate):
            context = prompt_context(lines, index)
            return f"{candidate} {context}" if context else candidate

        error = error_text(candidate)
        if error:
            return error

        assistant = assistant_text(candidate)
        if assistant:
            return assistant
    return ""


def latest_attention_line(lines: list[str]) -> str:
    """Extract the newest user-action prompt or terminal error."""
    for index in range(len(lines) - 1, -1, -1):
        candidate = clean_text(lines[index])
        if not candidate or not is_meaningful_content_line(candidate):
            continue
        if not OPTION_LINE_RE.match(candidate) and QUESTION_PROMPT_RE.match(candidate):
            context = prompt_context(lines, index)
            return f"{candidate} {context}" if context else candidate

        error = error_text(candidate)
        if error:
            return error
    return ""


def assistant_text(line: str) -> str:
    recap = RECAP_RE.match(line)
    if recap:
        candidate = clean_text(recap.group("text"))
        return candidate if candidate else ""

    match = CLAUDE_OUTPUT_RE.match(line)
    if not match:
        return ""
    candidate = clean_text(match.group("text"))
    if candidate and is_meaningful_content_line(candidate):
        return candidate
    return ""


def latest_prompt_line(lines: list[str]) -> str:
    """Extract the newest visible user-action prompt from terminal text."""
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        candidate = clean_text(line)
        if not candidate or not is_meaningful_content_line(candidate):
            continue
        if OPTION_LINE_RE.match(candidate):
            continue
        if QUESTION_PROMPT_RE.match(candidate):
            context = prompt_context(lines, index)
            return f"{candidate} {context}" if context else candidate
    return ""


def latest_error_line(lines: list[str]) -> str:
    """Extract the newest meaningful error line from terminal text."""
    for line in reversed(lines):
        candidate = error_text(line)
        if candidate:
            return candidate
    return ""


def error_text(line: str) -> str:
    candidate = strip_terminal_prefix(line)
    lowered = candidate.lower()
    if not is_meaningful_content_line(candidate):
        return ""
    if "api error:" in lowered or lowered.startswith("error:") or "permission denied" in lowered:
        return candidate
    return ""


def prompt_context(lines: list[str], prompt_index: int) -> str:
    """Find compact context for a permission prompt."""
    for index in range(prompt_index - 1, max(-1, prompt_index - 10), -1):
        if clean_text(lines[index]) == "Bash command":
            for command_index in range(index + 1, prompt_index):
                candidate = clean_text(lines[command_index])
                if candidate and is_shell_command(candidate):
                    return candidate
            return ""

    for index in range(prompt_index - 1, max(-1, prompt_index - 8), -1):
        line = clean_text(lines[index])
        if not line or not is_meaningful_content_line(line):
            continue
        if is_shell_command(line):
            return line
    return ""


def strip_terminal_prefix(line: str) -> str:
    return re.sub(r"^[\s│┃║⎿└├─✓✗•●⏺◐·✢-✿*›>❯-]+", "", clean_text(line)).strip()


def is_meaningful_content_line(line: str) -> bool:
    candidate = clean_text(line)
    if not candidate:
        return False
    if candidate.startswith(NOISE_PREFIXES):
        return False
    if ACTIVITY_STATUS_RE.match(candidate):
        return False
    if re.fullmatch(r"\d{1,3}", candidate):
        return False
    if re.fullmatch(r"(?:\d+;){2,}\d+m\d*", candidate):
        return False
    if re.fullmatch(r"\??\d+[A-Za-z]", candidate):
        return False
    if re.fullmatch(r"\d+\s*\d*s\s*·\s*timeout\s+\d+m\)?", candidate):
        return False
    if re.fullmatch(r"\d+\s*\d*s\s*·\s*[↑↓]\s*[\d.]+[kKmM]?\s*tokens\s*·\s*thought for .*", candidate):
        return False
    compact = re.sub(r"\s+", "", candidate).lower()
    if compact and set(compact) <= set("waddling…↓0123456789") and len(compact) <= len("waddling") + 3:
        return False
    if compact and set(compact) <= set("deciphering…") and len(compact) <= len("deciphering"):
        return False
    if len(candidate) <= 5 and re.fullmatch(r"[A-Za-z ]+", candidate):
        return False
    if any(token in candidate for token in NOISE_CONTAINS):
        return False
    if set(candidate) <= {"─", "╌", "━", "═", "-", " "}:
        return False
    if candidate == "·":
        return False
    if is_coco_reasoning_line(candidate):
        return False
    return True


def is_coco_reasoning_line(candidate: str) -> bool:
    lowered = candidate.lower()
    prefixes = (
        "let me ",
        "user request:",
        "let's ",
        "i need to ",
        "i should ",
        "i'll ",
        "now i ",
    )
    if lowered.startswith(prefixes):
        return True
    if re.fullmatch(r"\d+\.\s*\*{0,2}", candidate):
        return True
    return False


def is_meaningful_fallback_line(line: str) -> bool:
    candidate = strip_terminal_prefix(line)
    if not is_meaningful_content_line(candidate):
        return False
    if OPTION_LINE_RE.match(candidate):
        return False
    if INPUT_PROMPT_RE.match(candidate):
        return False
    if candidate.startswith("claude --resume "):
        return False
    return True


def is_shell_command(line: str) -> bool:
    return bool(
        re.search(r"\b(npm|pnpm|yarn|node|python|python3|uv|swift|git|make|cargo)\b", line)
        or any(token in line for token in (" > ", " 2>&1", " && ", " | ", "$!"))
    )


def summarize_claude_snapshot(snapshot: dict[str, Any], max_chars: int = 180) -> str:
    """Prefer the latest assistant-style output block from a structured snapshot."""
    for block in reversed(snapshot.get("blocks", [])):
        block_type = block.get("_type") or block.get("type")
        if block_type in {"OutputBlock", "SystemBlock", "PlanBlock"}:
            content = block.get("content") or block.get("title") or ""
            cleaned = inline_text(content)
            if cleaned:
                return cleaned[:max_chars].rstrip()
    status = snapshot.get("status_line") or {}
    status_text = status.get("raw") or status.get("content") or ""
    return inline_text(status_text)[:max_chars].rstrip()
