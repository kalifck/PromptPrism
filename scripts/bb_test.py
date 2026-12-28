#!/usr/bin/env python3
"""PromptPrism v2 — Multi-Kind Silent-Pass Blackbox Verification Wrapper (stdlib only).

Runs pytest (default `kind="test"`), typecheck/lint/build/cmd runners, or smart-collapsing
`git diff` (`--kind diff`), archives full raw output into `.blackbox/latest_raw.log` and
structured indexed failures into `.blackbox/latest_fail.json`, and enforces a minimal
stdout contract:
- Test exit code 0 -> strictly 1 line: `PASS [<summary> | <elapsed>s]`
- Non-test exit code 0 -> strictly 1 line: `PASS [<kind> | <summary> | <elapsed>s]`
- `--kind 3d` without --cmd/profile runs `python scripts/bb_3d.py --check [args...]`
  (wire: `<file>:<line>: [<CODE>] <msg>`; exit 2 if scripts/bb_3d.py is missing).
- Nothing proven (all tests skipped, exit code hidden by a pipe, no test mapped) -> exit 3:
  `UNVERIFIED [<reason> | <elapsed>s]`. This is never a pass.
- Non-zero exit -> strictly <= 3 lines (+ optional <= 12-line Strike-2 auto-slice on
  consecutive un-recalled identical failure within 30 minutes):
    NO PASS [<failed_count> failed | <elapsed>s]              (test)
    NO PASS [<kind> | <failed_count> failed | <elapsed>s]     (typecheck|lint|build|cmd)
    First fail: <id> -> <1-line error> (@ <file>:<line>)
    Slice: python scripts/bb_test.py --show 1 --max-lines 40 --run <id>
- `--kind diff` -> emits normal source diffs under byte cap and collapses lockfiles,
  snapshots, minified/bundled artifacts, over-cap files, and >2,000-char-line files into
  1-line `[COLLAPSED #<idx>] ... -> Slice: python scripts/bb_test.py --show <idx> --max-lines 40`.
- `--show <index_or_substring> [--max-lines 40]` -> prints only the matching failure/diff slice.
"""

from __future__ import annotations

import json
import locale
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
from typing import Any

DEFAULT_MAX_LINES = 40
EXIT_UNVERIFIED = 3
MAX_KEPT_RUNS = 20
ADAPTIVE_MAX_SLICE_LINES = 80
DEFAULT_DIFF_CAP_BYTES = 12_000
DEFAULT_DIFF_MAX_LINE_CHARS = 2_000
STRIKE2_WINDOW_S = 1800.0
STRIKE2_TAIL_LINES = 10
STRIKE2_LINE_CHARS = 240
COLLAPSE_HTML_BYTES = 65_536

VALID_KINDS = ("test", "typecheck", "lint", "build", "diff", "cmd", "3d", "gate")

COLLAPSE_LOCKFILE_NAMES = frozenset(
    {
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "poetry.lock",
        "cargo.lock",
        "uv.lock",
        "composer.lock",
        "gemfile.lock",
        "pipfile.lock",
        "bun.lock",
        "bun.lockb",
        "pdm.lock",
        "flake.lock",
        "go.sum",
        "packages.lock.json",
        "pubspec.lock",
        "mix.lock",
        "podfile.lock",
        "package.resolved",
    }
)
COLLAPSE_BUNDLED_NAMES = frozenset({"bundle.js", "bundle.css"})
COLLAPSE_SUFFIXES = (
    ".lock",
    ".snap",
    ".snap.new",
    ".snapshot",
    ".min.js",
    ".min.css",
    ".min.mjs",
    ".bundle.js",
    ".bundle.css",
    ".js.map",
    ".css.map",
)

RE_ANSI = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])"
)
RE_SECTION_HEADER = re.compile(r"^_{3,}\s+(.+?)\s+_{3,}$")
RE_SUMMARY_FAIL = re.compile(
    r"^(FAILED|ERROR)\s+([^\s\[]+(?:\[[^\]]*\])?|\S+)(?:\s+-\s+(.*))?$"
)
RE_PYTEST_STATS = re.compile(
    r"=+\s+((?:\d+\s+(?:failed|passed|skipped|xfailed|xpassed|error|errors|deselected|warnings?)(?:,\s*)?)+)\s+in\s+[0-9.]+s"
)
# Footer in both the normal (`=== 1 failed in 0.1s ===`) and the `-q` (`1 failed in 0.1s`) form.
RE_PYTEST_FOOTER = re.compile(r"^(?:=+ )?(\d+ (?:failed|passed|skipped|xfailed|xpassed|errors?|deselected|warnings?)\b.*) in [0-9.]+s\b", re.MULTILINE)
RE_FILE_LINE_PYTEST = re.compile(r"^([^\s:][^:\n]*\.py):(\d+):(?:\s*(.*))?$")
RE_FILE_LINE_TB = re.compile(r'File "([^"]+)", line (\d+)')
RE_DIAG_COLON = re.compile(
    r"^\s*(?:-->\s+|(?:ERROR|WARN(?:ING)?|INFO)\s+)?"
    r"(?P<file>(?:[A-Za-z]:[\\/])?[^:\r\n]+?)"
    r":(?P<line>\d+)(?::(?P<col>\d+))?"
    r"(?:(?::|\s+-|\s+)\s*(?P<msg>.*)|\s*)$"
)
RE_DIAG_GITHUB = re.compile(
    r"^::(?P<level>error|warning)\s+(?P<meta>[^:]+)::(?P<msg>.*)$"
)
RE_DIAG_PAREN = re.compile(
    r"^\s*"
    r"(?P<file>(?:[A-Za-z]:[\\/])?[^():\r\n]+?)"
    r"\((?P<line>\d+)(?:,\s*(?P<col>\d+))?\)"
    r"\s*:\s*(?P<msg>.*)$"
)
RE_DIFF_GIT_HDR = re.compile(
    r'^diff --git (?:"a/([^"]+)"|a/(\S+)) (?:"b/([^"]+)"|b/(\S+))$'
)
RE_SUCCESS_SUMMARY = re.compile(
    r"^(?:Success:.*|All checks passed!?|Found 0 errors.*|0 errors.*)$",
    re.IGNORECASE,
)


def strip_ansi(text: str) -> str:
    """Remove ANSI CSI/OSC escape sequences."""
    return RE_ANSI.sub("", text)


def _clean_single_line(text: str, max_len: int = 120) -> str:
    single = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    if len(single) > max_len:
        return single[: max_len - 3] + "..."
    return single


def _index_failures(failures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for idx, item in enumerate(failures, start=1):
        item["index"] = idx
    return failures


def _extract_location(block_lines: list[str], fallback_id: str) -> tuple[str, int]:
    """Find best (file, line) from a pytest or Python traceback block."""
    last_match: tuple[str, int] | None = None
    for ln in block_lines:
        stripped = ln.strip()
        m1 = RE_FILE_LINE_PYTEST.match(stripped)
        if m1:
            last_match = (m1.group(1).replace("\\", "/"), int(m1.group(2)))
            continue
        m2 = RE_FILE_LINE_TB.search(stripped)
        if m2:
            last_match = (m2.group(1).replace("\\", "/"), int(m2.group(2)))
    if last_match:
        return last_match
    if "::" in fallback_id:
        return (fallback_id.split("::", 1)[0].replace("\\", "/"), 0)
    return ("unknown", 0)


def _extract_error_line(block_lines: list[str], fallback: str = "") -> str:
    e_lines = [ln[2:].strip() for ln in block_lines if ln.startswith("E ")]
    if e_lines:
        return _clean_single_line(e_lines[-1])
    for ln in reversed(block_lines):
        s = ln.strip()
        if s and not s.startswith(("=", "_", "-", ">")):
            return _clean_single_line(s)
    return _clean_single_line(fallback or "test failed")


def _looks_like_path(raw: str) -> bool:
    """Return True if `raw` plausibly represents a file path (Windows drive-letter safe)."""
    s = raw.strip().strip('"').strip("'")
    if not s or "://" in s:
        return False
    if any(ch in s for ch in ("<", ">", "|", "*", "?", "\t")):
        return False
    if s.startswith("-"):
        return False
    has_drive = len(s) >= 3 and s[0].isalpha() and s[1] == ":" and s[2] in ("/", "\\")
    if " " in s:
        # Allow spaces only in explicit absolute/relative paths without prose operators.
        if not (has_drive or s.startswith(("/", "./", "../", ".\\", "..\\"))):
            return False
        if " = " in s or " -> " in s:
            return False
    norm = s.replace("\\", "/")
    if "/" in norm:
        tail = norm.rsplit("/", 1)[-1]
        return bool(tail) and not tail.isdigit()
    # Bare filename must carry a realistic file extension (e.g. app.py, main.ts).
    if "." not in norm or norm.startswith(".") or norm.endswith("."):
        return False
    stem, ext = norm.rsplit(".", 1)
    return bool(stem) and 1 <= len(ext) <= 12 and ext.isalnum() and not ext.isdigit()


def parse_test_output(raw_output: str, exit_code: int) -> dict[str, Any]:
    """Parse pytest (or generic runner) output into summary + indexed structured failures."""
    clean_output = strip_ansi(raw_output)
    lines = clean_output.splitlines()

    # 1. Extract summary counts from pytest footer if present.
    summary = ""
    for ln in reversed(lines):
        m = RE_PYTEST_STATS.search(ln)
        if m:
            summary = m.group(1).strip().rstrip(",")
            break
    if not summary:
        summary = "ok" if exit_code == 0 else f"exit {exit_code}"

    if exit_code == 0:
        return {"summary": summary, "failed_count": 0, "failures": []}

    # 2. Extract detailed failure/error blocks delimited by `____ name ____`.
    blocks: list[tuple[str, list[str]]] = []
    in_detail = False
    cur_name: str | None = None
    cur_lines: list[str] = []

    for ln in lines:
        if ln.startswith("=") and ("FAILURES" in ln or "ERRORS" in ln):
            in_detail = True
            continue
        if in_detail and ln.startswith("=") and (
            "short test summary" in ln
            or "warnings summary" in ln
            or RE_PYTEST_STATS.search(ln)
        ):
            if cur_name is not None:
                blocks.append((cur_name, cur_lines))
                cur_name = None
                cur_lines = []
            in_detail = False
            continue
        if in_detail:
            m_hdr = RE_SECTION_HEADER.match(ln)
            if m_hdr:
                if cur_name is not None:
                    blocks.append((cur_name, cur_lines))
                cur_name = m_hdr.group(1).strip()
                cur_lines = [ln]
            elif cur_name is not None:
                cur_lines.append(ln)
    if cur_name is not None:
        blocks.append((cur_name, cur_lines))

    # 3. Extract short test summary lines (`FAILED path::test - msg`).
    short_entries: list[tuple[str, str]] = []
    for ln in lines:
        m_sum = RE_SUMMARY_FAIL.match(ln.strip())
        if m_sum:
            test_id = m_sum.group(2).strip()
            msg = (m_sum.group(3) or "").strip()
            short_entries.append((test_id, msg))

    failures: list[dict[str, Any]] = []
    if short_entries:
        used_blocks: set[int] = set()
        for test_id, msg in short_entries:
            matched_idx: int | None = None
            short_tail = test_id.split("::")[-1]
            # Prefer matching block name to nodeid tail or dotted class.method
            dot_tail = ".".join(test_id.split("::")[1:])
            for idx, (bname, _) in enumerate(blocks):
                if idx in used_blocks:
                    continue
                if (
                    bname == short_tail
                    or bname == dot_tail
                    or bname.endswith(short_tail)
                    or short_tail in bname
                    or test_id in bname
                ):
                    matched_idx = idx
                    break
            if matched_idx is not None:
                used_blocks.add(matched_idx)
                _, blines = blocks[matched_idx]
            else:
                blines = [f"{test_id}: {msg}"] if msg else [test_id]
            fpath, lineno = _extract_location(blines, test_id)
            err = _clean_single_line(msg) if msg else _extract_error_line(blines)
            failures.append(
                {
                    "test_id": test_id,
                    "file": fpath,
                    "line": lineno,
                    "error": err,
                    "traceback": "\n".join(blines).rstrip(),
                }
            )
    elif blocks:
        for bname, blines in blocks:
            fpath, lineno = _extract_location(blines, bname)
            err = _extract_error_line(blines)
            failures.append(
                {
                    "test_id": bname,
                    "file": fpath,
                    "line": lineno,
                    "error": err,
                    "traceback": "\n".join(blines).rstrip(),
                }
            )
    else:
        # Generic non-pytest failure (e.g. collection crash, unittest, custom --cmd)
        fpath, lineno = _extract_location(lines, "command")
        err = _extract_error_line(lines, fallback=f"exit code {exit_code}")
        failures.append(
            {
                "test_id": "command_failure",
                "file": fpath,
                "line": lineno,
                "error": err,
                "traceback": clean_output.rstrip(),
            }
        )

    _index_failures(failures)
    return {
        "summary": summary,
        "failed_count": len(failures),
        "failures": failures,
    }


def _match_diagnostic_line(line: str) -> tuple[str, int, int | None, str] | None:
    """Match generic `file:line(:col)`, `file(line,col)`, or GitHub `::error ...::msg` lines."""
    mg = RE_DIAG_GITHUB.match(line.strip())
    if mg:
        kv = dict(part.split("=", 1) for part in mg.group("meta").split(",") if "=" in part)
        raw_file = kv.get("file", "").strip()
        raw_line = kv.get("line", "").strip()
        if raw_file and raw_line.isdigit() and _looks_like_path(raw_file):
            col_s = kv.get("col", "").strip()
            col = int(col_s) if col_s.isdigit() else None
            title = kv.get("title", "").strip()
            msg = mg.group("msg").strip()
            full_msg = f"[{title}] {msg}" if title and title not in msg else msg
            return (raw_file.replace("\\", "/"), int(raw_line), col, full_msg)
    for pattern in (RE_DIAG_PAREN, RE_DIAG_COLON):
        m = pattern.match(line)
        if not m:
            continue
        raw_file = m.group("file").strip().strip('"').strip("'")
        if not _looks_like_path(raw_file):
            continue
        fpath = raw_file.replace("\\", "/")
        lineno = int(m.group("line"))
        col_str = m.group("col")
        col = int(col_str) if col_str is not None else None
        msg = (m.group("msg") or "").strip()
        return (fpath, lineno, col, msg)
    return None


def parse_generic_diagnostics(raw_output: str, exit_code: int) -> dict[str, Any]:
    """Parse `typecheck|lint|build|cmd` output into summary + indexed diagnostic failures."""
    clean_output = strip_ansi(raw_output)
    lines = clean_output.splitlines()

    if exit_code == 0:
        summary = "ok"
        for ln in reversed(lines):
            s = ln.strip()
            if s and RE_SUCCESS_SUMMARY.match(s):
                summary = _clean_single_line(s, 72)
                break
        return {"summary": summary, "failed_count": 0, "failures": []}

    diagnostics: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    cur_lines: list[str] = []

    for i, ln in enumerate(lines):
        parsed_diag = _match_diagnostic_line(ln)
        if parsed_diag is not None:
            fpath, lineno, col, msg = parsed_diag
            # Attach trailing mypy/compiler `note:` lines to the current diagnostic.
            if cur is not None and msg.lower().startswith("note:"):
                cur_lines.append(ln)
                continue
            if cur is not None:
                cur["traceback"] = "\n".join(cur_lines).rstrip()
                diagnostics.append(cur)

            diag_id = f"{fpath}:{lineno}:{col}" if col is not None else f"{fpath}:{lineno}"
            err_msg = msg
            block_start: list[str] = [ln]
            # Rustc-style `error[...]: msg` followed by `--> file:line:col`
            if not err_msg and i > 0:
                prev_ln = lines[i - 1].strip()
                if prev_ln.lower().startswith(("error", "warning")):
                    err_msg = prev_ln
                    block_start = [lines[i - 1], ln]

            cur = {
                "test_id": diag_id,
                "file": fpath,
                "line": lineno,
                "error": _clean_single_line(err_msg or f"exit code {exit_code}"),
                "traceback": "",
            }
            if col is not None:
                cur["col"] = col
            cur_lines = block_start
        elif cur is not None:
            cur_lines.append(ln)

    if cur is not None:
        cur["traceback"] = "\n".join(cur_lines).rstrip()
        diagnostics.append(cur)

    if not diagnostics:
        fpath, lineno = _extract_location(lines, "command")
        err = _extract_error_line(lines, fallback=f"exit code {exit_code}")
        diagnostics.append(
            {
                "test_id": "command_failure",
                "file": fpath,
                "line": lineno,
                "error": err,
                "traceback": clean_output.rstrip(),
            }
        )

    _index_failures(diagnostics)
    return {
        "summary": f"{len(diagnostics)} failed",
        "failed_count": len(diagnostics),
        "failures": diagnostics,
    }


def _strip_diff_prefix(token: str, prefix: str) -> str:
    cleaned = token.strip().split("\t", 1)[0].strip()
    if len(cleaned) >= 2 and cleaned[0] == '"' and cleaned[-1] == '"':
        cleaned = cleaned[1:-1]
    cleaned = cleaned.replace("\\", "/")
    if cleaned.startswith(prefix):
        return cleaned[len(prefix) :]
    if cleaned.startswith(("a/", "b/")):
        return cleaned[2:]
    return cleaned


def _extract_diff_path(section_lines: list[str]) -> str:
    for ln in section_lines[1:12]:
        if ln.startswith("+++ ") and not ln.startswith("+++ /dev/null"):
            return _strip_diff_prefix(ln[4:], "b/")
    for ln in section_lines[1:12]:
        if ln.startswith("--- ") and not ln.startswith("--- /dev/null"):
            return _strip_diff_prefix(ln[4:], "a/")
    if section_lines:
        m = RE_DIFF_GIT_HDR.match(section_lines[0])
        if m:
            raw_b = m.group(3) or m.group(4) or m.group(1) or m.group(2) or "unknown"
            return raw_b.replace("\\", "/")
        parts = section_lines[0].split()
        if parts:
            return _strip_diff_prefix(parts[-1], "b/")
    return "unknown"


def _should_collapse_diff_file(
    path: str,
    section_lines: list[str],
    section_bytes: int,
    diff_cap: int,
    max_line_chars: int = DEFAULT_DIFF_MAX_LINE_CHARS,
) -> bool:
    norm = path.replace("\\", "/").lower()
    basename = norm.rsplit("/", 1)[-1]
    if basename in COLLAPSE_LOCKFILE_NAMES or basename in COLLAPSE_BUNDLED_NAMES:
        return True
    if norm.endswith(COLLAPSE_SUFFIXES):
        return True
    if norm.endswith("/ui/dashboard.html") or norm == "ui/dashboard.html":
        return True
    # Pre-bundled single-file HTML apps (inlined JS/CSS) collapse even under a raised diff cap.
    if norm.endswith((".html", ".htm")) and section_bytes > COLLAPSE_HTML_BYTES:
        return True
    if section_bytes > diff_cap:
        return True
    if any(len(ln) > max_line_chars for ln in section_lines):
        return True
    if any(ln.startswith("GIT binary patch") for ln in section_lines):
        return True
    return False


def process_diff_output(
    raw_output: str,
    *,
    diff_cap: int = DEFAULT_DIFF_CAP_BYTES,
    max_line_chars: int = DEFAULT_DIFF_MAX_LINE_CHARS,
) -> dict[str, Any]:
    """Split `git diff` by file, keeping normal diffs verbatim and collapsing heavy artifacts."""
    lines = raw_output.splitlines()
    preamble: list[str] = []
    sections: list[list[str]] = []
    cur_section: list[str] | None = None

    for ln in lines:
        if ln.startswith("diff --git "):
            if cur_section is not None:
                sections.append(cur_section)
            cur_section = [ln]
        elif cur_section is not None:
            cur_section.append(ln)
        else:
            preamble.append(ln)
    if cur_section is not None:
        sections.append(cur_section)

    out_parts: list[str] = []
    collapsed_failures: list[dict[str, Any]] = []

    if not sections:
        clean_text = raw_output.strip()
        if not clean_text:
            return {
                "is_empty": True,
                "has_sections": False,
                "total_files": 0,
                "collapsed_count": 0,
                "emitted": "",
                "failures": [],
                "summary": "0 files changed",
            }
        raw_bytes = len(raw_output.encode("utf-8"))
        if raw_bytes > diff_cap or any(len(ln) > max_line_chars for ln in lines):
            idx = 1
            collapsed_line = (
                f"[COLLAPSED #{idx}] diff_output (0 hunks, +0/-0, {raw_bytes} B) "
                f"-> Slice: python scripts/bb_test.py --show {idx} --max-lines {DEFAULT_MAX_LINES}"
            )
            collapsed_failures.append(
                {
                    "index": idx,
                    "test_id": "diff_output",
                    "file": "diff_output",
                    "line": 0,
                    "error": f"collapsed diff (0 hunks, +0/-0, {raw_bytes} B)",
                    "summary": collapsed_line,
                    "traceback": raw_output.rstrip(),
                }
            )
            emitted_text = collapsed_line
        else:
            emitted_text = raw_output.rstrip("\n")
        return {
            "is_empty": False,
            "has_sections": False,
            "total_files": 0,
            "collapsed_count": len(collapsed_failures),
            "emitted": emitted_text,
            "failures": collapsed_failures,
            "summary": "diff output",
        }

    preamble_text = "\n".join(preamble).strip()
    if preamble_text:
        out_parts.append(preamble_text)

    for sec_lines in sections:
        sec_text = "\n".join(sec_lines)
        sec_bytes = len((sec_text + "\n").encode("utf-8"))
        fpath = _extract_diff_path(sec_lines)
        hunks = sum(1 for ln in sec_lines if ln.startswith("@@ "))
        adds = sum(1 for ln in sec_lines if ln.startswith("+") and not ln.startswith("+++ "))
        dels = sum(1 for ln in sec_lines if ln.startswith("-") and not ln.startswith("--- "))

        if _should_collapse_diff_file(fpath, sec_lines, sec_bytes, diff_cap, max_line_chars):
            idx = len(collapsed_failures) + 1
            collapsed_line = (
                f"[COLLAPSED #{idx}] {fpath} ({hunks} hunks, +{adds}/-{dels}, {sec_bytes} B) "
                f"-> Slice: python scripts/bb_test.py --show {idx} --max-lines {DEFAULT_MAX_LINES}"
            )
            out_parts.append(collapsed_line)
            collapsed_failures.append(
                {
                    "index": idx,
                    "test_id": fpath,
                    "file": fpath,
                    "line": 0,
                    "error": f"collapsed diff ({hunks} hunks, +{adds}/-{dels}, {sec_bytes} B)",
                    "summary": collapsed_line,
                    "traceback": sec_text.rstrip(),
                }
            )
        else:
            out_parts.append(sec_text)

    summary = (
        f"{len(sections)} files changed ({len(collapsed_failures)} collapsed)"
        if collapsed_failures
        else f"{len(sections)} files changed"
    )
    return {
        "is_empty": False,
        "has_sections": True,
        "total_files": len(sections),
        "collapsed_count": len(collapsed_failures),
        "emitted": "\n".join(out_parts),
        "failures": collapsed_failures,
        "summary": summary,
    }


def _load_config(root: Path) -> dict[str, Any]:
    cfg_path = root / ".agents" / "bb_test.json"
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _load_configured_cmd(root: Path) -> str | None:
    data = _load_config(root)
    cmd = data.get("cmd")
    return str(cmd) if cmd else None


def _has_unquoted_shell_ops(cmd_str: str) -> bool:
    """Detect shell chaining/redirection operators outside single or double quotes."""
    in_quote: str | None = None
    i = 0
    n = len(cmd_str)
    while i < n:
        ch = cmd_str[i]
        if in_quote:
            if ch == in_quote:
                in_quote = None
            elif ch == "\\" and in_quote == '"' and os.name != "nt" and i + 1 < n:
                i += 1
        else:
            if ch in ('"', "'"):
                in_quote = ch
            elif ch in ("|", ";", ">", "<"):
                return True
            elif ch == "&" and i + 1 < n and cmd_str[i + 1] == "&":
                return True
        i += 1
    return False


def _split_cmd_string(cmd_str: str, extra_args: list[str]) -> tuple[str | list[str], bool]:
    if _has_unquoted_shell_ops(cmd_str):
        return (cmd_str, True)
    raw_tokens = shlex.split(cmd_str, posix=(os.name != "nt"))
    if os.name == "nt":
        tokens = [
            tok[1:-1]
            if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'")
            else tok
            for tok in raw_tokens
        ]
    else:
        tokens = raw_tokens
    if extra_args:
        tokens.extend(extra_args)
    return (tokens, False)


def _validate_kind(kind: str) -> str:
    cleaned = str(kind).strip().lower()
    if cleaned not in VALID_KINDS:
        allowed = ", ".join(VALID_KINDS)
        raise ValueError(f"Invalid --kind {kind!r}. Must be one of: {allowed}")
    return cleaned


def _resolve_invocation(
    root: Path,
    *,
    custom_cmd: str | None,
    kind: str | None,
    profile: str | None,
    diff_cap: int | None,
    extra_args: list[str],
) -> tuple[str, str | list[str], bool, str, int, int]:
    """Resolve effective kind, command, shell mode, normalized target, and diff caps."""
    cfg = _load_config(root)
    explicit_kind = _validate_kind(kind) if kind is not None else None

    # Resolve diff byte/line caps: CLI --diff-cap > config diff.max_file_bytes > defaults
    diff_cfg = cfg.get("diff") if isinstance(cfg.get("diff"), dict) else {}
    cfg_diff_cap = diff_cfg.get("max_file_bytes")
    if diff_cap is not None:
        resolved_diff_cap = max(1, int(diff_cap))
    elif isinstance(cfg_diff_cap, int) and cfg_diff_cap > 0:
        resolved_diff_cap = cfg_diff_cap
    else:
        resolved_diff_cap = DEFAULT_DIFF_CAP_BYTES

    cfg_max_line = diff_cfg.get("max_line_chars")
    resolved_max_line_chars = (
        cfg_max_line if isinstance(cfg_max_line, int) and cfg_max_line > 0 else DEFAULT_DIFF_MAX_LINE_CHARS
    )

    profiles = cfg.get("profiles") if isinstance(cfg.get("profiles"), dict) else {}
    resolved_cmd_str: str | None = custom_cmd
    resolved_kind: str

    if profile is not None:
        if profile not in profiles:
            raise ValueError(f"Unknown profile {profile!r} in .agents/bb_test.json")
        entry = profiles[profile]
        if isinstance(entry, str):
            prof_cmd = entry
            prof_kind = profile.lower() if profile.lower() in VALID_KINDS else "cmd"
        elif isinstance(entry, dict):
            raw_pcmd = entry.get("cmd")
            prof_cmd = str(raw_pcmd) if raw_pcmd else None
            raw_pkind = entry.get("kind")
            if raw_pkind:
                prof_kind = _validate_kind(str(raw_pkind))
            else:
                prof_kind = profile.lower() if profile.lower() in VALID_KINDS else "cmd"
        else:
            raise ValueError(f"Invalid profile entry for {profile!r} in .agents/bb_test.json")

        resolved_kind = explicit_kind or prof_kind
        if resolved_cmd_str is None:
            resolved_cmd_str = prof_cmd
        if not resolved_cmd_str and resolved_kind not in ("diff", "3d", "gate"):
            raise ValueError(f"Profile {profile!r} has no command configured")
    elif custom_cmd is not None:
        resolved_kind = explicit_kind or "cmd"
    elif explicit_kind is not None:
        resolved_kind = explicit_kind
        if resolved_kind == "test":
            top_cmd = cfg.get("cmd")
            resolved_cmd_str = str(top_cmd) if top_cmd else None
        elif resolved_kind == "diff":
            resolved_cmd_str = None
        else:
            # Check if a profile matching the requested kind exists in .agents/bb_test.json
            entry = profiles.get(resolved_kind)
            if isinstance(entry, str) and entry.strip():
                resolved_cmd_str = entry
            elif isinstance(entry, dict) and entry.get("cmd"):
                resolved_cmd_str = str(entry["cmd"])
            elif resolved_kind == "3d":
                resolved_cmd_str = None  # built-in default: scripts/bb_3d.py --check
            elif resolved_kind == "gate":
                resolved_cmd_str = None  # built-in default: scripts/prism_gate.py --check
            else:
                raise ValueError(
                    f"No command configured for --kind {resolved_kind!r}; "
                    f"pass --cmd or configure .agents/bb_test.json profiles"
                )
    else:
        top_cmd = cfg.get("cmd")
        top_kind = cfg.get("kind")
        resolved_kind = _validate_kind(str(top_kind)) if top_kind else "test"
        resolved_cmd_str = str(top_cmd) if top_cmd else None

    if resolved_cmd_str:
        cmd, use_shell = _split_cmd_string(resolved_cmd_str, extra_args)
    elif resolved_kind == "diff":
        cmd = ["git", "diff", *extra_args]
        use_shell = False
    elif resolved_kind == "3d":
        bb_3d = root / "scripts" / "bb_3d.py"
        if not bb_3d.is_file():
            raise ValueError(
                f"--kind 3d needs scripts/bb_3d.py (not found under {root.as_posix()}); "
                "install it via prism_init.py --with-3d or pass --cmd"
            )
        cmd = [sys.executable, str(bb_3d), "--check", *extra_args]
        use_shell = False
    elif resolved_kind == "gate":
        gate = root / "scripts" / "prism_gate.py"
        if not gate.is_file():
            raise ValueError(
                f"--kind gate needs scripts/prism_gate.py (not found under {root.as_posix()}); "
                "install it via prism_init.py or pass --cmd"
            )
        cmd = [sys.executable, str(gate), "--check", *extra_args]
        use_shell = False
    else:
        has_tb = any(a == "--tb" or a.startswith("--tb=") for a in extra_args)
        cmd = [sys.executable, "-m", "pytest"]
        if not has_tb:
            cmd.append("--tb=short")
        cmd.extend(["-r", "fE", *extra_args])
        use_shell = False

    cmd_target = _normalize_cmd_target(resolved_cmd_str, extra_args, kind=resolved_kind)
    return (
        resolved_kind,
        cmd,
        use_shell,
        cmd_target,
        resolved_diff_cap,
        resolved_max_line_chars,
    )


def _log_metric(root: Path, **kwargs: Any) -> None:
    """Silently append telemetry to .blackbox/prism_metrics.db (zero stdout/stderr)."""
    try:
        script_dir = str(Path(__file__).resolve().parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import prism_gain  # type: ignore[import-not-found]

        prism_gain.log_event(root, **kwargs)
    except Exception:
        pass


def _normalize_cmd_target(
    custom_cmd: str | None,
    extra_args: list[str],
    *,
    kind: str = "test",
) -> str:
    """Normalize bb_test target so identical invocations share recovery episodes."""
    if custom_cmd:
        base = " ".join(custom_cmd.strip().split())
        if extra_args:
            tail = " ".join(arg.replace("\\", "/") for arg in extra_args)
            return f"{base} {tail}"
        return base
    if kind == "diff":
        if extra_args:
            return " ".join(["git", "diff", *(arg.replace("\\", "/") for arg in extra_args)])
        return "git diff"
    if kind == "3d":
        tail = " ".join(arg.replace("\\", "/") for arg in extra_args)
        return f"bb_3d --check {tail}".rstrip()
    if kind == "gate":
        tail = " ".join(arg.replace("\\", "/") for arg in extra_args)
        return f"prism_gate --check {tail}".rstrip()
    targets: list[str] = []
    skip_next = False
    for arg in extra_args:
        if skip_next:
            skip_next = False
            continue
        if arg in ("-c", "-o", "--tb", "-r"):
            skip_next = True
            continue
        if arg in ("-k", "-m"):
            targets.append(arg)
            continue
        if arg.startswith(("--tb=", "--maxfail=", "--color")) or arg in ("-q", "-v", "-vv", "-s"):
            continue
        cleaned = arg.replace("\\", "/")
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        targets.append(cleaned)
    return " ".join(targets) if targets else "pytest (all)"


def _read_previous_fail(fail_path: Path) -> dict[str, Any] | None:
    if not fail_path.is_file():
        return None
    try:
        data = json.loads(fail_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _footer_counts(output: str) -> dict[str, int]:
    """Return the last pytest footer as {"passed": 3, "failed": 1}, or {} when there is none."""
    footers = RE_PYTEST_FOOTER.findall(strip_ansi(output))
    if not footers:
        return {}
    return {word.rstrip("s"): int(n) for n, word in re.findall(r"(\d+) ([a-z]+)", footers[-1])}


RE_RUNS_PYTEST = re.compile(r"(?:^|[;&|]\s*|-m\s+|\brun\s+)(?:\S*[\\/])?pytest(?:\.exe)?(?=\s|$)")


def _hides_exit_code(cmd: str | list[str]) -> bool:
    """True when a shell command can exit 0 although its test runner failed (`|`, `||`, `;`)."""
    if not isinstance(cmd, str):
        return False
    unquoted = re.sub(r"\"[^\"]*\"|'[^']*'", "", cmd)
    return "|" in unquoted or ";" in unquoted


def _why_unverified(kind: str, cmd: str | list[str], counts: dict[str, int]) -> str:
    """Explain why an exit code of 0 proves nothing, or return an empty string when it does."""
    if counts and not counts.get("passed") and not counts.get("xpassed"):
        return "no test passed: " + ", ".join(f"{n} {word}" for word, n in counts.items())
    if kind != "diff" and not counts and _hides_exit_code(cmd):
        return "a pipe, || or ; hides the exit code; run the command directly"
    line = cmd if isinstance(cmd, str) else " ".join(cmd)
    if kind in ("test", "cmd") and not counts and RE_RUNS_PYTEST.search(line) and not re.search(r"\s(?:-h|--help|--version)\b", line):
        return "pytest printed no result line; it ran nothing, was cut short, or -qq hid it"
    return ""


def _decode(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode(locale.getpreferredencoding(False), errors="replace")
    return text.replace("\r\n", "\n")


def _save_run(blackbox_dir: Path, payload: dict[str, Any]) -> str:
    """Write latest_fail.json, and keep failing runs separately so parallel runs cannot erase them."""
    text = json.dumps(payload, indent=2)
    (blackbox_dir / "latest_fail.json").write_text(text, encoding="utf-8", newline="\n")
    if not payload["failures"]:
        return ""
    run_id = f"{time.time_ns() // 1_000_000:x}-{os.getpid():x}"
    runs = blackbox_dir / "runs"
    runs.mkdir(exist_ok=True)
    (runs / f"{run_id}.json").write_text(text, encoding="utf-8", newline="\n")
    for old in sorted(runs.glob("*.json"))[:-MAX_KEPT_RUNS]:
        old.unlink(missing_ok=True)
    return run_id


def _should_trigger_strike2(
    prev: dict[str, Any] | None,
    *,
    kind: str,
    first_fail_id: str,
    now_ts: float,
) -> bool:
    if not isinstance(prev, dict) or not first_fail_id:
        return False
    if prev.get("exit_code", 0) == 0:
        return False
    prev_kind = str(prev.get("kind", "test") or "test")
    if prev_kind != kind:
        return False
    prev_first = str(prev.get("first_fail_id", "") or "")
    if not prev_first:
        prev_failures = prev.get("failures")
        if isinstance(prev_failures, list) and prev_failures and isinstance(prev_failures[0], dict):
            prev_first = str(prev_failures[0].get("test_id", "") or "")
    if prev_first != first_fail_id:
        return False
    if bool(prev.get("recalled_since_fail", False)):
        return False
    prev_ts = prev.get("ts")
    if not isinstance(prev_ts, (int, float)):
        return False
    delta = now_ts - float(prev_ts)
    return 0.0 <= delta <= STRIKE2_WINDOW_S


def _build_strike2_lines(traceback_text: str) -> list[str]:
    """Header + <= STRIKE2_TAIL_LINES lines, preferring assertion-bearing lines over a blind tail."""
    non_empty = [ln.rstrip() for ln in traceback_text.splitlines() if ln.strip()]
    if not non_empty:
        return []
    picked: set[int] = set()
    for i, ln in enumerate(non_empty):
        if ln.startswith("E ") or ln.lstrip().startswith("assert "):
            picked.add(i)
            # Pytest `>` source line feeding this assertion, and the file:line footer after it.
            for j in range(i - 1, max(-1, i - 6), -1):
                if non_empty[j].startswith(">"):
                    picked.add(j)
                    break
            if i + 1 < len(non_empty) and RE_FILE_LINE_PYTEST.match(non_empty[i + 1].strip()):
                picked.add(i + 1)
    if picked:
        body = [non_empty[i] for i in sorted(picked)]
        if len(body) > STRIKE2_TAIL_LINES:  # a long diff must not push out the error message, its first `E` line
            headline = next((ln for ln in body if ln.startswith("E ")), body[0])
            tail = body[-(STRIKE2_TAIL_LINES - 1) :]
            body = tail if headline in tail else [headline, *tail]
    else:
        body = non_empty[-STRIKE2_TAIL_LINES:]
    body = [_clean_single_line(ln, STRIKE2_LINE_CHARS) if len(ln) > STRIKE2_LINE_CHARS else ln for ln in body]
    return ["Auto-slice (strike 2):", *body]


def _recommended_slice_lines(traceback_text: str) -> int:
    """Keep DEFAULT_MAX_LINES (40) for normal failures; auto-bump up to 80 for deep tracebacks."""
    tb_lines = len(traceback_text.splitlines())
    if tb_lines <= DEFAULT_MAX_LINES:
        return DEFAULT_MAX_LINES
    return min(ADAPTIVE_MAX_SLICE_LINES, ((tb_lines + 9) // 10) * 10)


def _git_changed_files(root: Path, *, base_ref: str | None = None) -> list[str]:
    """Return repo-relative changed/untracked files from git status (+ optional base_ref diff)."""
    changed: set[str] = set()
    try:
        st = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, shell=False,
        )
        if st.returncode:
            raise ValueError("cannot determine changed files from git status")
        changed.update(line[3:] for line in st.stdout.split("\0") if line)
        if base_ref:
            df = subprocess.run(
                ["git", "-C", str(root), "diff", "--name-only", "-z", "--no-renames", "--end-of-options", base_ref, "--"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, shell=False,
            )
            if df.returncode:
                raise ValueError(f"cannot determine changed files against {base_ref}")
            changed.update(filter(None, df.stdout.split("\0")))
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("cannot determine changed files from Git") from exc
    return sorted(changed)


def _select_changed_tests(root: Path, *, base_ref: str | None = None) -> tuple[list[str], list[str], list[str]]:
    """Return (changed files, tests that depend on them, changed code no test maps to)."""
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    import prism_diff  # type: ignore[import-not-found]
    import repo_graph  # type: ignore[import-not-found]

    changed = _git_changed_files(root, base_ref=base_ref or prism_diff.default_base(root))
    unmapped: list[str] = []
    if not changed:
        return [], [], []

    def is_test(rel: str) -> bool:
        name = Path(rel).name
        return rel.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")) and name != "bb_test.py"

    ghosts = [c for c in changed if prism_diff._is_source(c) and not (root / c).is_file()]
    graph = repo_graph.RepoGraph(root=root, use_cache=True, ghosts=ghosts)
    graph.build()

    impacted: set[str] = set()
    all_tests = [f for f in sorted(graph.files) if is_test(f) and (root / f).is_file()]
    test_texts: dict[str, str] | None = None

    for ch in changed:
        if is_test(ch) and (root / ch).is_file():
            impacted.add(ch)
            continue
        # Full reverse-dependency walk across AST/multilang edges + couplings.json
        frontier = {ch}
        seen = {ch}
        found_for_ch: set[str] = set()
        while frontier:
            nxt: set[str] = set()
            for node in frontier:
                nxt.update(graph.imported_by.get(node, ()))
                nxt.update(e["target"] for e in graph.couplings if e["source"] == node)
                nxt.update(e["source"] for e in graph.couplings if e["target"] == node)
            nxt -= seen
            seen |= nxt
            for cand in nxt:
                if is_test(cand) and (root / cand).is_file():
                    found_for_ch.add(cand)
            frontier = nxt

        # Also catch tests referencing non-imported scripts/templates/assets by filename or stem.
        is_flat_py = ch.endswith(".py") and not (root / Path(ch).parent / "__init__.py").is_file()
        if (not found_for_ch or is_flat_py) and all_tests:
            if test_texts is None:
                test_texts = {}
                for tf in all_tests:
                    try:
                        test_texts[tf] = (root / tf).read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        test_texts[tf] = ""
            fname = Path(ch).name
            stem = Path(ch).stem
            needles = [fname] + ([stem] if len(stem) >= 4 and stem not in ("__init__", "main", "index", "utils") else [])
            for tf, body in test_texts.items():
                if any(n in body for n in needles):
                    found_for_ch.add(tf)
        impacted.update(found_for_ch)
        if not found_for_ch and not prism_diff.is_doc(ch):
            unmapped.append(ch)

    return changed, sorted(impacted), unmapped


def show_failure_slice(root: Path, query: str, max_lines: int, run_id: str | None = None) -> int:
    blackbox_dir = root.resolve() / ".blackbox"
    latest = blackbox_dir / "latest_fail.json"
    fail_path = blackbox_dir / "runs" / f"{Path(run_id).name}.json" if run_id else latest
    if not fail_path.is_file():
        print(f"No failure log found at {fail_path.as_posix()}", file=sys.stderr)
        return 1
    try:
        data = json.loads(fail_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"Could not parse {fail_path.as_posix()}: {exc}", file=sys.stderr)
        return 1

    failures = data.get("failures", [])
    if not failures:
        print("No recorded failures in latest run.")
        return 0

    match: dict[str, Any] | None = None
    # 1. Resolve 1-based numeric index first.
    q_stripped = query.strip()
    if q_stripped.isascii() and q_stripped.isdigit():
        q_idx = int(q_stripped)
        if q_idx >= 1:
            match = next((f for f in failures if f.get("index") == q_idx), None)
            if match is None and q_idx <= len(failures):
                match = failures[q_idx - 1]
    # 2. Fallback: case-sensitive then case-insensitive substring on test_id.
    if match is None:
        match = next((f for f in failures if query in str(f.get("test_id", ""))), None)
    if match is None:
        ql = query.lower()
        match = next((f for f in failures if ql in str(f.get("test_id", "")).lower()), None)
    if match is None:
        avail = ", ".join(str(f.get("test_id", "?")) for f in failures[:5])
        print(f"No failure matching {query!r}. Available: {avail}", file=sys.stderr)
        return 1

    kind = str(data.get("kind", "test") or "test")
    # Mark recalled_since_fail = True so Strike-2 auto-slice suppresses on the next run.
    data["recalled_since_fail"] = True
    current = _read_previous_fail(latest)
    if current and current.get("ts") == data.get("ts"):
        try:
            latest.write_text(json.dumps(data, indent=2), encoding="utf-8", newline="\n")
        except OSError as exc:
            print(f"Could not update {latest.as_posix()}: {exc}", file=sys.stderr)

    limit = max(1, int(max_lines))
    if kind == "diff" and not match.get("line"):
        loc = str(match.get("file", "unknown"))
    else:
        loc = f"{match.get('file', 'unknown')}:{match.get('line', 0)}"
    header = f"SLICE: {match['test_id']} (@ {loc}) -> {match.get('error', '')}"
    tb_lines = str(match.get("traceback", "")).splitlines()
    all_lines = [header] + tb_lines

    if len(all_lines) > limit:
        if limit == 1:
            out_lines = [header]
        else:
            kept = all_lines[: limit - 1]
            kept.append(
                f"... [truncated: showing {len(kept)}/{len(all_lines)} lines — full log: .blackbox/latest_raw.log]"
            )
            out_lines = kept
    else:
        out_lines = all_lines

    emitted = "\n".join(out_lines)
    print(emitted)
    raw_fail_bytes = len(str(match.get("traceback", "")).encode("utf-8"))
    _log_metric(
        root,
        tool="bb_recall",
        target=str(match["test_id"]),
        raw_bytes=raw_fail_bytes,
        emitted_bytes=len((emitted + "\n").encode("utf-8")),
        max_lines=limit,
        kind=kind,
    )
    return 0


def run_blackbox(
    root: Path,
    custom_cmd: str | None,
    extra_args: list[str],
    *,
    kind: str | None = None,
    profile: str | None = None,
    diff_cap: int | None = None,
) -> int:
    root = root.resolve()
    blackbox_dir = root / ".blackbox"
    blackbox_dir.mkdir(parents=True, exist_ok=True)
    fail_path = blackbox_dir / "latest_fail.json"

    (
        resolved_kind,
        cmd,
        use_shell,
        cmd_target,
        resolved_diff_cap,
        resolved_max_line_chars,
    ) = _resolve_invocation(
        root,
        custom_cmd=custom_cmd,
        kind=kind,
        profile=profile,
        diff_cap=diff_cap,
        extra_args=extra_args,
    )

    prev_fail = _read_previous_fail(fail_path)

    env = os.environ.copy()
    env["PRISM_BB_ACTIVE"] = "1"

    t0 = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(root),
        shell=use_shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    elapsed = time.monotonic() - t0
    now_ts = time.time()
    raw_output = _decode(proc.stdout or b"")
    exit_code = int(proc.returncode)
    counts = _footer_counts(raw_output) if resolved_kind in ("test", "cmd") else {}
    if exit_code == 0 and (counts.get("failed") or counts.get("error")):
        exit_code = 1  # the command swallowed the runner's exit code; its footer still says it failed
    unverified = _why_unverified(resolved_kind, cmd, counts) if exit_code == 0 else ""
    if resolved_kind == "gate" and exit_code == EXIT_UNVERIFIED:
        unverified = raw_output.strip().removeprefix("UNVERIFIED [").split("\n")[0].rsplit(" | ", 1)[0]

    cmd_display = cmd if isinstance(cmd, str) else " ".join(cmd)
    raw_log = (
        f"# cmd: {cmd_display}\n"
        f"# cwd: {root.as_posix()}\n"
        f"# kind: {resolved_kind}\n"
        f"# exit_code: {exit_code}\n"
        f"# elapsed_s: {elapsed:.2f}\n"
        f"{raw_output}"
    )
    (blackbox_dir / "latest_raw.log").write_text(raw_log, encoding="utf-8", newline="\n")

    raw_bytes = len(raw_output.encode("utf-8"))
    elapsed_ms = int(round(elapsed * 1000))

    if resolved_kind == "diff":
        diff_res = process_diff_output(
            raw_output,
            diff_cap=resolved_diff_cap,
            max_line_chars=resolved_max_line_chars,
        )
        # If git diff itself errored out with no diff sections, report structured NO PASS.
        if exit_code != 0 and not diff_res["has_sections"]:
            parsed = parse_generic_diagnostics(raw_output, exit_code)
            first = parsed["failures"][0]
            raw_first_id = str(first["test_id"])
            fail_payload = {
                "kind": "diff",
                "ts": now_ts,
                "first_fail_id": raw_first_id,
                "recalled_since_fail": False,
                "command": cmd_display,
                "exit_code": exit_code,
                "elapsed_s": round(elapsed, 2),
                "summary": parsed["summary"],
                "failed_count": parsed["failed_count"],
                "failures": parsed["failures"],
            }
            fail_path.write_text(json.dumps(fail_payload, indent=2), encoding="utf-8", newline="\n")

            test_id = _clean_single_line(raw_first_id, 96)
            err = _clean_single_line(str(first["error"]), 100)
            loc = f"{first['file']}:{first['line']}" if first.get("line") else str(first["file"])
            out_lines = [
                f"NO PASS [diff | {parsed['failed_count']} failed | {elapsed:.2f}s]",
                f"First fail: {test_id} -> {err} (@ {loc})",
                f"Slice: python scripts/bb_test.py --show 1 --max-lines {DEFAULT_MAX_LINES}",
            ]
            emitted = "\n".join(out_lines)
            print(emitted)
            _log_metric(
                root,
                tool="bb_test",
                target=cmd_target,
                raw_bytes=raw_bytes,
                emitted_bytes=len((emitted + "\n").encode("utf-8")),
                exit_code=exit_code,
                elapsed_ms=elapsed_ms,
                first_fail_id=raw_first_id,
                kind="diff",
            )
            return exit_code

        collapsed_failures = diff_res["failures"]
        first_fail_id = str(collapsed_failures[0]["test_id"]) if collapsed_failures else ""
        fail_payload = {
            "kind": "diff",
            "ts": now_ts,
            "first_fail_id": first_fail_id,
            "recalled_since_fail": False,
            "command": cmd_display,
            "exit_code": exit_code,
            "elapsed_s": round(elapsed, 2),
            "summary": diff_res["summary"],
            "failed_count": len(collapsed_failures),
            "failures": collapsed_failures,
        }
        fail_path.write_text(json.dumps(fail_payload, indent=2), encoding="utf-8", newline="\n")

        if diff_res["is_empty"]:
            emitted = f"PASS [diff | 0 files changed | {elapsed:.2f}s]"
        else:
            emitted = diff_res["emitted"]
        print(emitted)
        _log_metric(
            root,
            tool="bb_test",
            target=cmd_target,
            raw_bytes=raw_bytes,
            emitted_bytes=len((emitted + "\n").encode("utf-8")),
            exit_code=exit_code,
            elapsed_ms=elapsed_ms,
            first_fail_id=first_fail_id,
            kind="diff",
        )
        return exit_code

    if resolved_kind == "test":
        parsed = parse_test_output(raw_output, exit_code)
    else:
        parsed = parse_generic_diagnostics(raw_output, exit_code)

    raw_first_id = str(parsed["failures"][0]["test_id"]) if parsed["failures"] else ""
    fail_payload = {
        "kind": resolved_kind,
        "ts": now_ts,
        "first_fail_id": raw_first_id,
        "recalled_since_fail": False,
        "command": cmd_display,
        "exit_code": exit_code,
        "elapsed_s": round(elapsed, 2),
        "summary": parsed["summary"],
        "failed_count": parsed["failed_count"],
        "failures": parsed["failures"],
    }
    if unverified:
        fail_payload.update(exit_code=EXIT_UNVERIFIED, summary=unverified, failed_count=0, failures=[], first_fail_id="")
    run_id = _save_run(blackbox_dir, fail_payload)

    if unverified:
        out_line = f"UNVERIFIED [{unverified} | {elapsed:.2f}s]"
        print(out_line)
        _log_metric(
            root, tool="bb_test", target=cmd_target, raw_bytes=raw_bytes,
            emitted_bytes=len((out_line + "\n").encode("utf-8")), exit_code=None, elapsed_ms=elapsed_ms, kind=resolved_kind,
        )
        return EXIT_UNVERIFIED

    if exit_code == 0:
        if resolved_kind == "test":
            out_line = f"PASS [{parsed['summary']} | {elapsed:.2f}s]"
        else:
            out_line = f"PASS [{resolved_kind} | {parsed['summary']} | {elapsed:.2f}s]"
        print(out_line)
        _log_metric(
            root,
            tool="bb_test",
            target=cmd_target,
            raw_bytes=raw_bytes,
            emitted_bytes=len((out_line + "\n").encode("utf-8")),
            exit_code=0,
            elapsed_ms=elapsed_ms,
            first_fail_id="",
            kind=resolved_kind,
        )
        return 0

    first = parsed["failures"][0]
    test_id = _clean_single_line(raw_first_id, 96)
    err = _clean_single_line(str(first["error"]), 100)
    loc = f"{first['file']}:{first['line']}" if first.get("line") else str(first["file"])

    if resolved_kind == "test":
        header = f"NO PASS [{parsed['failed_count']} failed | {elapsed:.2f}s]"
    else:
        header = f"NO PASS [{resolved_kind} | {parsed['failed_count']} failed | {elapsed:.2f}s]"

    rec_lines = _recommended_slice_lines(str(first.get("traceback", "")))
    out_lines = [
        header,
        f"First fail: {test_id} -> {err} (@ {loc})",
        f"Slice: python scripts/bb_test.py --show 1 --max-lines {rec_lines} --run {run_id}",
    ]

    strike2_meta: dict[str, Any] | None = None
    if _should_trigger_strike2(
        prev_fail,
        kind=resolved_kind,
        first_fail_id=raw_first_id,
        now_ts=now_ts,
    ):
        strike_lines = _build_strike2_lines(str(first.get("traceback", "")))
        if strike_lines:
            out_lines.extend(strike_lines)
            # Bytes the excerpt adds to stdout (incl. its joining newlines); already in emitted_bytes.
            strike2_meta = {
                "strike2_bytes": sum(len(("\n" + ln).encode("utf-8")) for ln in strike_lines),
                "strike2_lines": len(strike_lines),
            }

    emitted = "\n".join(out_lines)
    print(emitted)
    _log_metric(
        root,
        tool="bb_test",
        target=cmd_target,
        raw_bytes=raw_bytes,
        emitted_bytes=len((emitted + "\n").encode("utf-8")),
        exit_code=exit_code,
        elapsed_ms=elapsed_ms,
        first_fail_id=raw_first_id,
        kind=resolved_kind,
        **({"meta_json": strike2_meta} if strike2_meta else {}),
    )
    return exit_code


def _parse_cli(argv: list[str]) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "root": Path.cwd(),
        "cmd": None,
        "kind": None,
        "profile": None,
        "diff_cap": None,
        "show": None,
        "run": None,
        "max_lines": DEFAULT_MAX_LINES,
        "changed": False,
        "changed_base": None,
        "extra_args": [],
        "help": False,
    }
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            opts["extra_args"].extend(argv[i + 1 :])
            break
        if tok in ("-h", "--help") and not opts["extra_args"]:
            opts["help"] = True
            return opts
        if tok == "--root":
            if i + 1 >= len(argv):
                raise ValueError("--root requires a directory path")
            opts["root"] = Path(argv[i + 1])
            i += 2
            continue
        if tok.startswith("--root="):
            opts["root"] = Path(tok.split("=", 1)[1])
            i += 1
            continue
        if tok == "--cmd":
            if i + 1 >= len(argv):
                raise ValueError("--cmd requires a command string")
            opts["cmd"] = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--cmd="):
            opts["cmd"] = tok.split("=", 1)[1]
            i += 1
            continue
        if tok == "--kind":
            if i + 1 >= len(argv):
                raise ValueError("--kind requires a verification kind")
            opts["kind"] = _validate_kind(argv[i + 1])
            i += 2
            continue
        if tok.startswith("--kind="):
            opts["kind"] = _validate_kind(tok.split("=", 1)[1])
            i += 1
            continue
        if tok == "--profile":
            if i + 1 >= len(argv):
                raise ValueError("--profile requires a profile name")
            opts["profile"] = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--profile="):
            opts["profile"] = tok.split("=", 1)[1]
            i += 1
            continue
        if tok == "--diff-cap":
            if i + 1 >= len(argv):
                raise ValueError("--diff-cap requires a positive integer byte cap")
            cap_val = int(argv[i + 1])
            if cap_val <= 0:
                raise ValueError("--diff-cap must be a positive integer")
            opts["diff_cap"] = cap_val
            i += 2
            continue
        if tok.startswith("--diff-cap="):
            cap_val = int(tok.split("=", 1)[1])
            if cap_val <= 0:
                raise ValueError("--diff-cap must be a positive integer")
            opts["diff_cap"] = cap_val
            i += 1
            continue
        if tok == "--changed":
            opts["changed"] = True
            i += 1
            continue
        if tok == "--changed-base":
            if i + 1 >= len(argv):
                raise ValueError("--changed-base requires a git ref (e.g. HEAD~1)")
            opts["changed"] = True
            opts["changed_base"] = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--changed-base="):
            opts["changed"] = True
            opts["changed_base"] = tok.split("=", 1)[1]
            i += 1
            continue
        if tok == "--show":
            if i + 1 >= len(argv):
                raise ValueError("--show requires a 1-based index or ID substring")
            opts["show"] = argv[i + 1]
            i += 2
            continue
        if tok.startswith("--show="):
            opts["show"] = tok.split("=", 1)[1]
            i += 1
            continue
        if tok == "--run":
            if i + 1 >= len(argv):
                raise ValueError("--run requires a run id")
            opts["run"] = argv[i + 1]
            i += 2
            continue
        if tok == "--max-lines":
            if i + 1 >= len(argv):
                raise ValueError("--max-lines requires an integer")
            opts["max_lines"] = int(argv[i + 1])
            i += 2
            continue
        if tok.startswith("--max-lines="):
            opts["max_lines"] = int(tok.split("=", 1)[1])
            i += 1
            continue
        opts["extra_args"].append(tok)
        i += 1
    return opts


def _usage() -> str:
    kinds = "|".join(VALID_KINDS)
    return (
        "Usage:\n"
        f'  python scripts/bb_test.py [--root <dir>] [--kind {kinds}] [--profile <name>] '
        '[--cmd "<command>"] [--diff-cap <bytes>] [extra_args...]\n'
        '  python scripts/bb_test.py [--root <dir>] --changed [--changed-base <ref>] [pytest_args...]\n'
        '  python scripts/bb_test.py [--root <dir>] --show "<index_or_substring>" [--max-lines 40] [--run <id>]\n'
    )


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_stdio()
    try:
        opts = _parse_cli(sys.argv[1:] if argv is None else argv)
    except ValueError as exc:
        print(f"Error: {exc}\n{_usage()}", file=sys.stderr)
        return 2

    if opts["help"]:
        print(_usage().rstrip())
        return 0

    if opts["show"] is not None:
        return show_failure_slice(opts["root"], opts["show"], opts["max_lines"], opts["run"])

    extra_args = list(opts["extra_args"])
    if opts["changed"]:
        t_ch = time.monotonic()
        try:
            changed_files, impacted_tests, unmapped = _select_changed_tests(
                opts["root"].resolve(), base_ref=opts["changed_base"]
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if not impacted_tests:
            el = time.monotonic() - t_ch
            if unmapped or not changed_files:
                why = f"no test maps to {', '.join(unmapped[:3])}" if unmapped else "nothing changed"
                print(f"UNVERIFIED [changed | {why}; run the full suite | {el:.2f}s]")
                return EXIT_UNVERIFIED
            print(f"PASS [changed | docs only ({len(changed_files)} changed) | {el:.2f}s]")
            return 0
        if unmapped:
            print(f"WARN: no test maps to {len(unmapped)} changed file(s): {', '.join(unmapped[:3])}")
        # A shell chain cannot safely accept arbitrary file names. Keep it as
        # the separate full gate and use argv for the changed-only pytest run.
        cfg = _load_config(opts["root"].resolve())
        if opts["profile"] or opts["kind"] not in (None, "test", "cmd"):
            print("Error: --changed requires pytest or a direct --cmd test runner", file=sys.stderr)
            return 2
        if opts["cmd"] and _has_unquoted_shell_ops(opts["cmd"]):
            print("Error: --changed needs a direct command, not a shell chain", file=sys.stderr)
            return 2
        if not opts["cmd"] and _has_unquoted_shell_ops(str(cfg.get("cmd") or "")):
            opts["cmd"] = f'"{sys.executable}" -m pytest --tb=short -r fE'
            opts["kind"] = "test"
        extra_args = [*impacted_tests, *extra_args]

    try:
        return run_blackbox(
            opts["root"],
            opts["cmd"],
            extra_args,
            kind=opts["kind"],
            profile=opts["profile"],
            diff_cap=opts["diff_cap"],
        )
    except ValueError as exc:
        print(f"Error: {exc}\n{_usage()}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
