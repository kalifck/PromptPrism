"""Self-tests for scripts/bb_test.py (1-line PASS, <=3-line NO PASS, --show truncation)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
BB_TEST = REPO_ROOT / "scripts" / "bb_test.py"


def _run_bb(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(BB_TEST), "--root", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_pass_outputs_strictly_one_line(tmp_path: Path) -> None:
    (tmp_path / "test_ok.py").write_text(
        "def test_one():\n    assert 1 + 1 == 2\n\n"
        "def test_two():\n    assert 'prism'.startswith('p')\n",
        encoding="utf-8",
    )

    proc = _run_bb(tmp_path, "test_ok.py")
    assert proc.returncode == 0, proc.stderr
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    assert lines[0].startswith("PASS [")
    assert "2 passed" in lines[0]
    assert lines[0].endswith("s]")

    assert (tmp_path / ".blackbox" / "latest_raw.log").is_file()
    fail_json = json.loads((tmp_path / ".blackbox" / "latest_fail.json").read_text(encoding="utf-8"))
    assert fail_json["exit_code"] == 0
    assert fail_json["failed_count"] == 0


def test_fail_outputs_at_most_three_lines_and_show_truncates(tmp_path: Path) -> None:
    # Build a test with a deep call stack so the traceback exceeds --max-lines 8
    (tmp_path / "test_bad.py").write_text(
        "def _recurse(n: int):\n"
        "    if n <= 0:\n"
        "        assert 42 == 99, 'unit mismatch expected 99'\n"
        "    _recurse(n - 1)\n\n"
        "def test_unit_contract():\n"
        "    _recurse(8)\n\n"
        "def test_second_fail():\n"
        "    raise ValueError('bad stride')\n",
        encoding="utf-8",
    )

    proc = _run_bb(tmp_path, "test_bad.py")
    assert proc.returncode != 0
    lines = proc.stdout.strip().splitlines()
    assert len(lines) <= 3
    assert len(lines) == 3
    assert lines[0].startswith("NO PASS [2 failed |")
    assert lines[1].startswith("First fail: ")
    assert "test_unit_contract" in lines[1]
    assert "(@ " in lines[1]
    assert lines[2].startswith('Slice: python scripts/bb_test.py --show "')

    # Verify --show returns only the matching slice strictly capped at --max-lines
    show_proc = _run_bb(tmp_path, "--show", "test_unit_contract", "--max-lines", "8")
    assert show_proc.returncode == 0, show_proc.stderr
    show_lines = show_proc.stdout.strip().splitlines()
    assert len(show_lines) <= 8
    assert "test_unit_contract" in show_lines[0]
    assert "truncated:" in show_lines[-1]

    # Verify --show works for the second failure too
    show_two = _run_bb(tmp_path, "--show", "test_second_fail", "--max-lines", "20")
    assert show_two.returncode == 0, show_two.stderr
    assert "bad stride" in show_two.stdout


def test_custom_cmd_pass_and_fail(tmp_path: Path) -> None:
    cmd_ok = f'"{sys.executable}" -c "print(\'hello\')"'
    p_ok = _run_bb(tmp_path, "--cmd", cmd_ok)
    assert p_ok.returncode == 0, p_ok.stderr
    assert len(p_ok.stdout.strip().splitlines()) == 1
    assert p_ok.stdout.startswith("PASS [")

    cmd_bad = f'"{sys.executable}" -c "raise RuntimeError(\'boom\')"'
    p_bad = _run_bb(tmp_path, "--cmd", cmd_bad)
    assert p_bad.returncode != 0
    lines = p_bad.stdout.strip().splitlines()
    assert len(lines) <= 3
    assert lines[0].startswith("NO PASS [")
    assert "boom" in lines[1]
