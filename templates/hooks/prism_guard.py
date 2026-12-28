#!/usr/bin/env python3
"""PromptPrism v2 — Cross-Platform Bare-Runner Shell Guard (stdlib only).

Reads hook payload JSON from stdin and redirects bare test/lint/typecheck runners
(`pytest`, `python -m pytest`, `npm test`, `tsc`, `ruff`, `mypy`, `pyright`) to
`python scripts/bb_test.py` so verbose raw logs never flood agent context windows.

Usage:
  python .agents/hooks/prism_guard.py --harness claude
  python .agents/hooks/prism_guard.py --harness cursor

Bypass rules (exit 0 with no output):
  - `PRISM_BB_ACTIVE=1` is set in the environment
  - `scripts/bb_test.py` does not exist in the workspace `cwd`
  - stdin payload is empty, malformed, non-shell, or lacks a command
  - command invokes `bb_test.py` or passes `--version` / `--help`

Read redirect (Claude `Read` tool): un-ranged reads (no `offset`/`limit`) of
`.gcode/.gco/.stl/.step/.stp` files > 32 KB are blocked with a 1-line hint to
`scripts/bb_3d.py --summary` ONLY when `scripts/bb_3d.py` exists in a workspace root.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

RE_ENV_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
RE_PYTHON_EXE = re.compile(r"^python(?:\d+(?:\.\d+)?)?$")

SHELL_TOOL_NAMES = frozenset(
    {
        "bash",
        "shell",
        "terminal",
        "powershell",
        "cmd",
        "run_command",
        "run_shell_command",
        "exec",
    }
)

BLOCKED_DIRECT_RUNNERS = frozenset(
    {"pytest", "ruff", "mypy", "pyright", "ty", "pyrefly", "tsc", "tsgo", "biome", "native-preview"}
)
READ_TOOL_NAMES = frozenset({"read", "read_file", "view_file"})
LARGE_3D_SUFFIXES = frozenset({".gcode", ".gco", ".stl", ".step", ".stp"})
LARGE_3D_MIN_BYTES = 32_768
READ_BLOCK_PREFIX = "Blocked full read of "
HELP_VERSION_FLAGS = frozenset({"--version", "--help", "-h", "-V"})

ENV_VALUE_FLAGS = frozenset({"-u", "--unset", "-C", "--chdir"})
UV_GLOBAL_VALUE_FLAGS = frozenset({"--directory", "--project", "--config-file", "--cache-dir"})
UV_RUN_VALUE_FLAGS = frozenset(
    {
        "--with",
        "-w",
        "--with-editable",
        "--with-requirements",
        "--python",
        "-p",
        "--group",
        "--only-group",
        "--no-group",
        "--extra",
        "--directory",
        "--project",
        "--env-file",
        "--package",
        "--from",
        "-C",
    }
)
NPX_VALUE_FLAGS = frozenset({"-p", "--package", "-c", "--call"})
NPM_VALUE_FLAGS = frozenset({"--prefix", "-C", "--workspace", "-w", "--userconfig", "--cache"})
PYTHON_VALUE_FLAGS = frozenset({"-W", "-X"})

REDIRECT_HINTS: dict[str, str] = {
    "pytest": (
        "Blocked bare pytest: use python scripts/bb_test.py [args...] "
        "(1-line PASS; recall failures via --show 1)."
    ),
    "ruff": (
        'Blocked bare ruff: use python scripts/bb_test.py --kind lint --cmd "ruff ..." '
        "(recall failures via --show 1)."
    ),
    "mypy": (
        'Blocked bare mypy: use python scripts/bb_test.py --kind typecheck --cmd "mypy ..." '
        "(recall failures via --show 1)."
    ),
    "pyright": (
        'Blocked bare pyright: use python scripts/bb_test.py --kind typecheck --cmd "pyright ..." '
        "(recall failures via --show 1)."
    ),
    "tsc": (
        'Blocked bare tsc: use python scripts/bb_test.py --kind typecheck --cmd "tsc ..." '
        "(recall failures via --show 1)."
    ),
    "tsgo": (
        'Blocked bare tsgo: use python scripts/bb_test.py --kind typecheck --cmd "tsgo ..." '
        "(recall failures via --show 1)."
    ),
    "native-preview": (
        'Blocked bare tsgo/native-preview: use python scripts/bb_test.py --kind typecheck --cmd "tsgo ..." '
        "(recall failures via --show 1)."
    ),
    "ty": (
        'Blocked bare ty: use python scripts/bb_test.py --kind typecheck --cmd "ty check --output-format concise ..." '
        "(recall failures via --show 1)."
    ),
    "pyrefly": (
        'Blocked bare pyrefly: use python scripts/bb_test.py --kind typecheck --cmd "pyrefly check --output-format min-text ..." '
        "(recall failures via --show 1)."
    ),
    "biome": (
        'Blocked bare biome: use python scripts/bb_test.py --kind lint --cmd "biome lint ..." '
        "(recall failures via --show 1)."
    ),
    "npm test": (
        'Blocked bare npm test: use python scripts/bb_test.py --kind test --cmd "npm test" '
        "(recall failures via --show 1)."
    ),
}


def split_shell_segments(command: str) -> list[str]:
    """Split a shell command on `;`, `&&`, `||`, `|`, and newlines outside quotes."""
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(command)

    while i < n:
        ch = command[i]
        if in_single:
            buf.append(ch)
            if ch == "'":
                in_single = False
            i += 1
            continue

        if in_double:
            if ch in ("\\", "`") and i + 1 < n and command[i + 1] in ('"', "\\", "`"):
                buf.append(ch)
                buf.append(command[i + 1])
                i += 2
                continue
            buf.append(ch)
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue

        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue

        if ch in ("&", "|") and i + 1 < n and command[i + 1] == ch:
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 2
            continue

        if ch in (";", "|", "\n", "\r"):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 1
            continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return segments


def tokenize_segment(segment: str) -> list[str]:
    """Quote-aware tokenizer preserving Windows path backslashes outside quotes."""
    tokens: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    has_token = False
    i = 0
    n = len(segment)

    while i < n:
        ch = segment[i]
        if in_single:
            if ch == "'":
                in_single = False
            else:
                buf.append(ch)
            i += 1
            continue

        if in_double:
            if ch in ("\\", "`") and i + 1 < n and segment[i + 1] in ('"', "\\", "`"):
                buf.append(segment[i + 1])
                i += 2
                continue
            if ch == '"':
                in_double = False
            else:
                buf.append(ch)
            i += 1
            continue

        if ch in (" ", "\t"):
            if has_token:
                tokens.append("".join(buf))
                buf = []
                has_token = False
            i += 1
            continue

        if ch == "'":
            in_single = True
            has_token = True
            i += 1
            continue

        if ch == '"':
            in_double = True
            has_token = True
            i += 1
            continue

        buf.append(ch)
        has_token = True
        i += 1

    if has_token:
        tokens.append("".join(buf))
    return tokens


def _exe_name(token: str) -> str:
    """Return normalized lowercase executable/script basename."""
    base = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for ext in (".exe", ".cmd", ".bat", ".ps1"):
        if base.endswith(ext):
            return base[: -len(ext)]
    return base


def _is_python_exe(name: str) -> bool:
    return name == "py" or bool(RE_PYTHON_EXE.match(name))


def _skip_flags(tokens: list[str], start: int, value_flags: frozenset[str]) -> int:
    i = start
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok == "--":
            return i + 1
        if not tok.startswith("-") or tok == "-":
            break
        if tok in value_flags:
            i += 2
            continue
        i += 1
    return i


def _detect_segment_bare_runner(segment: str) -> str | None:
    tokens = tokenize_segment(segment)
    if not tokens:
        return None

    # Iteratively strip env prefixes and transparent wrappers (`env`, `uv run`, `npx`, `python -m`).
    for _ in range(16):
        if not tokens:
            return None

        first = tokens[0]
        if first == "&" and len(tokens) > 1:
            tokens = tokens[1:]
            continue

        if RE_ENV_ASSIGN.match(first):
            tokens = tokens[1:]
            continue

        name = _exe_name(first)

        if name == "env":
            idx = _skip_flags(tokens, 1, ENV_VALUE_FLAGS)
            while idx < len(tokens) and RE_ENV_ASSIGN.match(tokens[idx]):
                idx += 1
            tokens = tokens[idx:]
            continue

        if name == "uvx":
            idx = _skip_flags(tokens, 1, UV_RUN_VALUE_FLAGS)
            tokens = tokens[idx:]
            continue

        if name == "uv":
            idx = _skip_flags(tokens, 1, UV_GLOBAL_VALUE_FLAGS)
            if idx < len(tokens) and tokens[idx] == "run":
                idx = _skip_flags(tokens, idx + 1, UV_RUN_VALUE_FLAGS)
                tokens = tokens[idx:]
                continue
            if idx + 1 < len(tokens) and tokens[idx] == "tool" and tokens[idx + 1] == "run":
                idx = _skip_flags(tokens, idx + 2, UV_RUN_VALUE_FLAGS)
                tokens = tokens[idx:]
                continue
            return None

        if name in ("npx", "pnpx"):
            idx = _skip_flags(tokens, 1, NPX_VALUE_FLAGS)
            tokens = tokens[idx:]
            continue

        if _is_python_exe(name):
            i = 1
            n = len(tokens)
            found_module = False
            while i < n:
                tok = tokens[i]
                if tok in HELP_VERSION_FLAGS:
                    return None
                if tok == "-c":
                    return None
                if tok == "-m":
                    if i + 1 < n:
                        tokens = tokens[i + 1 :]
                        found_module = True
                    else:
                        return None
                    break
                if tok in PYTHON_VALUE_FLAGS:
                    i += 2
                    continue
                if tok.startswith("-") and tok != "-":
                    i += 1
                    continue
                # First positional argument is a Python script path (e.g., scripts/bb_test.py).
                return None
            if found_module:
                continue
            return None

        break

    if not tokens:
        return None

    cmd = _exe_name(tokens[0])
    args = tokens[1:]

    if cmd == "bb_test.py":
        return None

    if any(arg in HELP_VERSION_FLAGS for arg in args):
        return None

    if cmd in BLOCKED_DIRECT_RUNNERS:
        return cmd

    if cmd == "npm":
        idx = _skip_flags(tokens, 1, NPM_VALUE_FLAGS)
        if idx >= len(tokens):
            return None
        subcmd = tokens[idx].lower()
        if subcmd == "test":
            return "npm test"
        if subcmd == "run":
            next_idx = _skip_flags(tokens, idx + 1, NPM_VALUE_FLAGS)
            if next_idx < len(tokens) and tokens[next_idx].lower() == "test":
                return "npm test"

    return None


def detect_bare_runner(command: str) -> str | None:
    """Return blocked runner name if any command segment invokes a bare runner, else None."""
    if not command or not command.strip():
        return None
    for segment in split_shell_segments(command):
        blocked = _detect_segment_bare_runner(segment)
        if blocked is not None:
            return blocked
    return None


def format_redirect_message(tool: str) -> str:
    """Return a concise 1-line redirect instructing the agent to use scripts/bb_test.py."""
    if tool.startswith(READ_BLOCK_PREFIX):
        return tool  # Read-redirect results already carry the full 1-line message.
    return REDIRECT_HINTS.get(
        tool,
        f'Blocked bare {tool}: use python scripts/bb_test.py --cmd "{tool} ..." instead.',
    )


def _extract_tool_and_input(payload: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Support Claude/Cursor snake_case and Antigravity camelCase `toolCall` payloads."""
    tc = payload.get("toolCall")
    if isinstance(tc, dict):
        name = str(tc.get("name") or "").strip().lower()
        args = tc.get("args")
        return (name, args if isinstance(args, dict) else {})
    name = str(payload.get("tool_name") or "").strip().lower()
    ti = payload.get("tool_input")
    return (name, ti if isinstance(ti, dict) else {})


def _payload_cwd_and_workspaces(payload: dict[str, Any]) -> tuple[Path | None, list[Path]]:
    cwd_val = payload.get("cwd")
    cwd_path = Path(cwd_val) if isinstance(cwd_val, str) and cwd_val.strip() else None
    ws: list[Path] = []
    for key in ("workspacePaths", "workspace_roots"):
        raw = payload.get(key)
        if isinstance(raw, list):
            ws.extend(Path(e) for e in raw if isinstance(e, str) and e.strip())
    return cwd_path, ws


def _candidate_roots(
    cwd_path: Path | None,
    workspaces: list[Path],
    *,
    default_cwd: Path | None = None,
    allow_process_cwd: bool = True,
) -> list[Path]:
    """Resolve ONLY the active cwd (walking up to its containing workspace root); never sibling workspaces."""
    anchor = cwd_path or (workspaces[0] if len(workspaces) == 1 else None)
    if anchor is None:
        if not allow_process_cwd:
            return []
        anchor = default_cwd or Path.cwd()
    try:
        anchor_res = anchor.resolve()
    except OSError:
        anchor_res = anchor
    stop: Path | None = None
    for ws in workspaces:
        try:
            ws_res = ws.resolve()
            anchor_res.relative_to(ws_res)
            if stop is None or len(ws_res.parts) > len(stop.parts):
                stop = ws_res
        except (ValueError, OSError):
            continue
    out: list[Path] = []
    cur = anchor_res
    for _ in range(12):
        out.append(cur)
        if stop is not None and cur == stop:
            break
        if cur == cur.parent:
            break
        if stop is None:
            break
        cur = cur.parent
    return out


def extract_command_and_roots(
    payload: Any,
    *,
    allow_process_cwd: bool = True,
    default_cwd: Path | None = None,
) -> tuple[str | None, list[Path]]:
    """Extract shell command and active workspace roots from Claude/Cursor/Antigravity hook JSON."""
    if not isinstance(payload, dict):
        return (None, [])

    tool_name, tool_input = _extract_tool_and_input(payload)
    if tool_name and tool_name not in SHELL_TOOL_NAMES:
        return (None, [])

    command: str | None = None
    for key in ("CommandLine", "command", "cmd"):
        raw_cmd = tool_input.get(key)
        if isinstance(raw_cmd, str) and raw_cmd.strip():
            command = raw_cmd
            break
    if command is None:
        for key in ("CommandLine", "command", "cmd"):
            raw_cmd = payload.get(key)
            if isinstance(raw_cmd, str) and raw_cmd.strip():
                command = raw_cmd
                break

    cwd_path, ws = _payload_cwd_and_workspaces(payload)
    roots = _candidate_roots(
        cwd_path, ws, default_cwd=default_cwd, allow_process_cwd=allow_process_cwd
    )
    return (command, roots)


def _has_bb_test(roots: list[Path], default_cwd: Path | None = None) -> bool:
    candidates = roots if roots else ([default_cwd] if default_cwd is not None else [])
    for root in candidates:
        try:
            if (root / "scripts" / "bb_test.py").is_file():
                return True
        except OSError:
            continue
    return False


def evaluate_read_payload(
    payload: Any,
    *,
    default_cwd: Path | None = None,
    allow_process_cwd: bool = True,
) -> str | None:
    """Return a 1-line block message for an un-ranged read of a large 3D artifact, else None."""
    if not isinstance(payload, dict):
        return None
    tool_name, tool_input = _extract_tool_and_input(payload)
    if not tool_name or tool_name not in READ_TOOL_NAMES:
        return None
    if any(
        tool_input.get(k) is not None
        for k in ("offset", "limit", "StartLine", "EndLine", "ByteOffset")
    ):
        return None  # Ranged reads are already bounded.
    raw_path = (
        tool_input.get("file_path")
        or tool_input.get("path")
        or tool_input.get("Path")
        or tool_input.get("AbsolutePath")
    )
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    file_path = Path(raw_path.strip())
    if file_path.suffix.lower() not in LARGE_3D_SUFFIXES:
        return None

    cwd_path, ws = _payload_cwd_and_workspaces(payload)
    roots = _candidate_roots(
        cwd_path, ws, default_cwd=default_cwd, allow_process_cwd=allow_process_cwd
    )
    if not any(_is_file(root / "scripts" / "bb_3d.py") for root in roots):
        return None

    candidates = [file_path] if file_path.is_absolute() else [root / file_path for root in roots]
    for cand in candidates:
        try:
            if cand.is_file():
                size = cand.stat().st_size
                break
        except OSError:
            continue
    else:
        return None
    if size <= LARGE_3D_MIN_BYTES:
        return None

    shown = raw_path.strip().replace("\\", "/")
    return (
        f"{READ_BLOCK_PREFIX}{file_path.name} ({size // 1024} KB): use python scripts/bb_3d.py "
        f"--summary {shown} then --slice ... (or Read with offset/limit)."
    )


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def evaluate_payload(
    payload: Any,
    *,
    env: Mapping[str, str] | None = None,
    default_cwd: Path | None = None,
    allow_process_cwd: bool = True,
) -> str | None:
    """Return blocked tool name (or full read-redirect message) if payload should be blocked."""
    active_env = os.environ if env is None else env
    if active_env.get("PRISM_BB_ACTIVE") == "1":
        return None

    read_block = evaluate_read_payload(
        payload, default_cwd=default_cwd, allow_process_cwd=allow_process_cwd
    )
    if read_block is not None:
        return read_block

    command, roots = extract_command_and_roots(
        payload, allow_process_cwd=allow_process_cwd, default_cwd=default_cwd
    )
    if not command:
        return None

    if not _has_bb_test(roots):
        return None

    return detect_bare_runner(command)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prism_guard.py",
        description="Redirect bare test/lint/typecheck runners to scripts/bb_test.py.",
    )
    parser.add_argument(
        "--harness",
        choices=("claude", "cursor", "antigravity"),
        default="claude",
        help="Host hook harness protocol (claude, cursor, or antigravity).",
    )
    return parser


def _write_utf8(text: str, *, stderr: bool = False) -> None:
    stream = sys.stderr if stderr else sys.stdout
    buf = getattr(stream, "buffer", None)
    if buf is not None:
        buf.write((text + "\n").encode("utf-8", errors="replace"))
        buf.flush()
    else:
        print(text, file=stream)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    is_agy = args.harness == "antigravity"

    def _allow() -> int:
        if is_agy:
            _write_utf8("{}")
        return 0

    if os.environ.get("PRISM_BB_ACTIVE") == "1":
        return _allow()

    try:
        buf = getattr(sys.stdin, "buffer", None)
        raw_stdin = buf.read().decode("utf-8", errors="replace") if buf is not None else sys.stdin.read()
    except OSError:
        return _allow()

    if not raw_stdin or not raw_stdin.strip():
        return _allow()

    try:
        payload = json.loads(raw_stdin)
    except Exception:
        return _allow()

    blocked_tool = evaluate_payload(payload, allow_process_cwd=not is_agy)
    if blocked_tool is None:
        return _allow()

    msg = format_redirect_message(blocked_tool)
    if is_agy:
        _write_utf8(json.dumps({"decision": "deny", "reason": msg}, separators=(",", ":")))
        return 0

    if args.harness == "cursor":
        user_msg = (
            "PromptPrism guard redirected a full 3D artifact read to scripts/bb_3d.py."
            if blocked_tool.startswith(READ_BLOCK_PREFIX)
            else f"PromptPrism guard redirected bare {blocked_tool} to scripts/bb_test.py."
        )
        response = {
            "permission": "deny",
            "user_message": user_msg,
            "agent_message": msg,
        }
        _write_utf8(json.dumps(response, separators=(",", ":")))
        return 0

    _write_utf8(msg, stderr=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
