#!/usr/bin/env python3
"""PromptPrism v2 — Silent-Pass Blackbox Test Wrapper (stdlib only).

Runs pytest (or a custom `--cmd` / `.agents/bb_test.json` command), archives full raw
output into `.blackbox/latest_raw.log` and structured failures into `.blackbox/latest_fail.json`,
and enforces a strict minimal stdout contract:
- Exit code 0 -> strictly 1 line: `PASS [<summary> | <elapsed>s]`
- Non-zero exit -> strictly <= 3 lines:
    NO PASS [<failed_count> failed | <elapsed>s]
    First fail: <test_id> -> <1-line error> (@ <file>:<line>)
    Slice: python scripts/bb_test.py --show "<test_id>" --max-lines 40
- `--show <id_substring> [--max-lines 40]` -> prints only the matching failure slice.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
from typing import Any

DEFAULT_MAX_LINES = 40

RE_SECTION_HEADER = re.compile(r"^_{3,}\s+(.+?)\s+_{3,}$")
RE_SUMMARY_FAIL = re.compile(r"^(FAILED|ERROR)\s+(\S+?)(?:\s+-\s+(.*))?$")
RE_PYTEST_STATS = re.compile(
    r"=+\s+((?:\d+\s+(?:failed|passed|skipped|xfailed|xpassed|error|errors|deselected|warnings?)(?:,\s*)?)+)\s+in\s+[0-9.]+s"
)
RE_FILE_LINE_PYTEST = re.compile(r"^([^\s:][^:\n]*\.py):(\d+):(?:\s*(.*))?$")
RE_FILE_LINE_TB = re.compile(r'File "([^"]+)", line (\d+)')


def _clean_single_line(text: str, max_len: int = 120) -> str:
    single = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    if len(single) > max_len:
        return single[: max_len - 3] + "..."
    return single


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


def parse_test_output(raw_output: str, exit_code: int) -> dict[str, Any]:
    """Parse pytest (or generic runner) output into summary + structured failures."""
    lines = raw_output.splitlines()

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
                "traceback": raw_output.rstrip(),
            }
        )

    return {
        "summary": summary,
        "failed_count": len(failures),
        "failures": failures,
    }


def _load_configured_cmd(root: Path) -> str | None:
    cfg_path = root / ".agents" / "bb_test.json"
    if not cfg_path.is_file():
        return None
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        cmd = data.get("cmd") if isinstance(data, dict) else None
        return str(cmd) if cmd else None
    except Exception:
        return None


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


def _normalize_cmd_target(custom_cmd: str | None, extra_args: list[str]) -> str:
    """Normalize bb_test target so identical test invocations share recovery episodes."""
    if custom_cmd:
        return " ".join(custom_cmd.strip().split())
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


def show_failure_slice(root: Path, query: str, max_lines: int) -> int:
    fail_path = root / ".blackbox" / "latest_fail.json"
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

    match = next((f for f in failures if query in f.get("test_id", "")), None)
    if match is None:
        ql = query.lower()
        match = next((f for f in failures if ql in f.get("test_id", "").lower()), None)
    if match is None:
        avail = ", ".join(f.get("test_id", "?") for f in failures[:5])
        print(f"No failure matching {query!r}. Available: {avail}", file=sys.stderr)
        return 1

    limit = max(1, int(max_lines))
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
    )
    return 0


def run_blackbox(
    root: Path,
    custom_cmd: str | None,
    extra_args: list[str],
) -> int:
    root = root.resolve()
    blackbox_dir = root / ".blackbox"
    blackbox_dir.mkdir(parents=True, exist_ok=True)

    cmd_str = custom_cmd or _load_configured_cmd(root)
    use_shell = False
    if cmd_str:
        # Use shell only if shell metacharacters are present; otherwise split safely.
        if any(op in cmd_str for op in ("&&", "||", "|", ";", ">", "<")):
            cmd: str | list[str] = cmd_str
            use_shell = True
        else:
            raw_tokens = shlex.split(cmd_str, posix=(os.name != "nt"))
            if os.name == "nt":
                cmd = [
                    tok[1:-1]
                    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'")
                    else tok
                    for tok in raw_tokens
                ]
            else:
                cmd = raw_tokens
            if extra_args:
                cmd.extend(extra_args)
    else:
        cmd = [sys.executable, "-m", "pytest", "--tb=short", "-r", "fE", *extra_args]

    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")

    t0 = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(root),
        shell=use_shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    elapsed = time.monotonic() - t0
    raw_output = proc.stdout or ""
    exit_code = int(proc.returncode)

    cmd_display = cmd if isinstance(cmd, str) else " ".join(cmd)
    raw_log = (
        f"# cmd: {cmd_display}\n"
        f"# cwd: {root.as_posix()}\n"
        f"# exit_code: {exit_code}\n"
        f"# elapsed_s: {elapsed:.2f}\n"
        f"{raw_output}"
    )
    (blackbox_dir / "latest_raw.log").write_text(raw_log, encoding="utf-8", newline="\n")

    parsed = parse_test_output(raw_output, exit_code)
    fail_payload = {
        "command": cmd_display,
        "exit_code": exit_code,
        "elapsed_s": round(elapsed, 2),
        "summary": parsed["summary"],
        "failed_count": parsed["failed_count"],
        "failures": parsed["failures"],
    }
    (blackbox_dir / "latest_fail.json").write_text(
        json.dumps(fail_payload, indent=2),
        encoding="utf-8",
        newline="\n",
    )

    cmd_target = _normalize_cmd_target(cmd_str, extra_args)
    raw_bytes = len(raw_output.encode("utf-8"))
    elapsed_ms = int(round(elapsed * 1000))

    if exit_code == 0:
        out_line = f"PASS [{parsed['summary']} | {elapsed:.2f}s]"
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
        )
        return 0

    first = parsed["failures"][0]
    raw_first_id = str(first["test_id"])
    test_id = _clean_single_line(raw_first_id, 96)
    err = _clean_single_line(str(first["error"]), 100)
    loc = f"{first['file']}:{first['line']}" if first.get("line") else str(first["file"])

    out_lines = [
        f"NO PASS [{parsed['failed_count']} failed | {elapsed:.2f}s]",
        f"First fail: {test_id} -> {err} (@ {loc})",
        f'Slice: python scripts/bb_test.py --show "{test_id}" --max-lines {DEFAULT_MAX_LINES}',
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
    )
    return exit_code


def _parse_cli(argv: list[str]) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "root": Path.cwd(),
        "cmd": None,
        "show": None,
        "max_lines": DEFAULT_MAX_LINES,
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
        if tok == "--cmd":
            if i + 1 >= len(argv):
                raise ValueError("--cmd requires a command string")
            opts["cmd"] = argv[i + 1]
            i += 2
            continue
        if tok == "--show":
            if i + 1 >= len(argv):
                raise ValueError("--show requires a test ID substring")
            opts["show"] = argv[i + 1]
            i += 2
            continue
        if tok == "--max-lines":
            if i + 1 >= len(argv):
                raise ValueError("--max-lines requires an integer")
            opts["max_lines"] = int(argv[i + 1])
            i += 2
            continue
        opts["extra_args"].append(tok)
        i += 1
    return opts


def _usage() -> str:
    return (
        "Usage:\n"
        "  python scripts/bb_test.py [--root <dir>] [--cmd \"<command>\"] [pytest_args...]\n"
        "  python scripts/bb_test.py [--root <dir>] --show \"<test_id_substring>\" [--max-lines 40]\n"
    )


def main(argv: list[str] | None = None) -> int:
    try:
        opts = _parse_cli(sys.argv[1:] if argv is None else argv)
    except ValueError as exc:
        print(f"Error: {exc}\n{_usage()}", file=sys.stderr)
        return 2

    if opts["help"]:
        print(_usage().rstrip())
        return 0

    if opts["show"] is not None:
        return show_failure_slice(opts["root"], opts["show"], opts["max_lines"])

    return run_blackbox(opts["root"], opts["cmd"], opts["extra_args"])


if __name__ == "__main__":
    raise SystemExit(main())
