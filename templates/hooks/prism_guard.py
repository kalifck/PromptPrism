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

BLOCKED_DIRECT_RUNNERS = frozenset({"pytest", "ruff", "mypy", "pyright", "tsc"})
READ_TOOL_NAMES = frozenset({"read"})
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
            if ch == "\\" and i + 1 < n and command[i + 1] in ('"', "\\"):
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
            if ch == "\\" and i + 1 < n and segment[i + 1] in ('"', "\\"):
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

        if name == "uv":
            idx = _skip_flags(tokens, 1, UV_GLOBAL_VALUE_FLAGS)
            if idx < len(tokens) and tokens[idx] == "run":
                idx = _skip_flags(tokens, idx + 1, UV_RUN_VALUE_FLAGS)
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


def extract_command_and_roots(payload: Any) -> tuple[str | None, list[Path]]:
    """Extract shell command and explicit workspace roots from Claude/Cursor hook JSON."""
    if not isinstance(payload, dict):
        return (None, [])

    tool_name = payload.get("tool_name")
    if isinstance(tool_name, str) and tool_name.strip():
        if tool_name.strip().lower() not in SHELL_TOOL_NAMES:
            return (None, [])

    command: str | None = None
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        raw_cmd = tool_input.get("command") or tool_input.get("cmd")
        if isinstance(raw_cmd, str) and raw_cmd.strip():
            command = raw_cmd
    if command is None:
        raw_cmd = payload.get("command") or payload.get("cmd")
        if isinstance(raw_cmd, str) and raw_cmd.strip():
            command = raw_cmd

    roots: list[Path] = []
    cwd_val = payload.get("cwd")
    if isinstance(cwd_val, str) and cwd_val.strip():
        roots.append(Path(cwd_val))

    ws_roots = payload.get("workspace_roots")
    if isinstance(ws_roots, list):
        for entry in ws_roots:
            if isinstance(entry, str) and entry.strip():
                roots.append(Path(entry))

    return (command, roots)


def _has_bb_test(roots: list[Path], default_cwd: Path | None = None) -> bool:
    candidates = roots if roots else [default_cwd or Path.cwd()]
    for root in candidates:
        try:
            if (root / "scripts" / "bb_test.py").is_file():
                return True
        except OSError:
            continue
    return False


def _payload_roots(payload: dict[str, Any]) -> list[Path]:
    roots: list[Path] = []
    cwd_val = payload.get("cwd")
    if isinstance(cwd_val, str) and cwd_val.strip():
        roots.append(Path(cwd_val))
    ws_roots = payload.get("workspace_roots")
    if isinstance(ws_roots, list):
        roots.extend(Path(e) for e in ws_roots if isinstance(e, str) and e.strip())
    return roots


def evaluate_read_payload(payload: Any, *, default_cwd: Path | None = None) -> str | None:
    """Return a 1-line block message for an un-ranged read of a large 3D artifact, else None."""
    if not isinstance(payload, dict):
        return None
    tool_name = payload.get("tool_name")
    if not isinstance(tool_name, str) or tool_name.strip().lower() not in READ_TOOL_NAMES:
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    if tool_input.get("offset") is not None or tool_input.get("limit") is not None:
        return None  # Ranged reads are already bounded.
    raw_path = tool_input.get("file_path") or tool_input.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    file_path = Path(raw_path.strip())
    if file_path.suffix.lower() not in LARGE_3D_SUFFIXES:
        return None

    roots = _payload_roots(payload) or [default_cwd or Path.cwd()]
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
) -> str | None:
    """Return blocked tool name (or full read-redirect message) if payload should be blocked."""
    active_env = os.environ if env is None else env
    if active_env.get("PRISM_BB_ACTIVE") == "1":
        return None

    read_block = evaluate_read_payload(payload, default_cwd=default_cwd)
    if read_block is not None:
        return read_block

    command, roots = extract_command_and_roots(payload)
    if not command:
        return None

    if not _has_bb_test(roots, default_cwd=default_cwd):
        return None

    return detect_bare_runner(command)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prism_guard.py",
        description="Redirect bare test/lint/typecheck runners to scripts/bb_test.py.",
    )
    parser.add_argument(
        "--harness",
        choices=("claude", "cursor"),
        default="claude",
        help="Host hook harness protocol (claude or cursor).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if os.environ.get("PRISM_BB_ACTIVE") == "1":
        return 0

    try:
        raw_stdin = sys.stdin.read()
    except OSError:
        return 0

    if not raw_stdin or not raw_stdin.strip():
        return 0

    try:
        payload = json.loads(raw_stdin)
    except Exception:
        return 0

    blocked_tool = evaluate_payload(payload)
    if blocked_tool is None:
        return 0

    msg = format_redirect_message(blocked_tool)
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
        print(json.dumps(response, separators=(",", ":")))
        return 0

    print(msg, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
