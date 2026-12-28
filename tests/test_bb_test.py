"""Self-tests for scripts/bb_test.py (multi-kind wrapper, numeric recall, Strike-2, smart diff)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
BB_TEST = REPO_ROOT / "scripts" / "bb_test.py"


def _run_bb(
    root: Path,
    *args: str,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("PRISM_METRICS", None)
    env.pop("PRISM_BB_ACTIVE", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(BB_TEST), "--root", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def _query_events(root: Path) -> list[tuple]:
    db_path = root / ".blackbox" / "prism_metrics.db"
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(
            "SELECT tool, target, raw_bytes, emitted_bytes, exit_code, first_fail_id, kind "
            "FROM events ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()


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

    raw_log = (tmp_path / ".blackbox" / "latest_raw.log").read_text(encoding="utf-8")
    cmd_line = raw_log.splitlines()[0]
    assert cmd_line.startswith("# cmd: ")
    assert " -q" not in cmd_line
    assert "--tb=short" in cmd_line

    fail_json = json.loads((tmp_path / ".blackbox" / "latest_fail.json").read_text(encoding="utf-8"))
    assert fail_json["exit_code"] == 0
    assert fail_json["failed_count"] == 0
    assert fail_json["kind"] == "test"
    assert fail_json["first_fail_id"] == ""
    assert fail_json["recalled_since_fail"] is False
    assert isinstance(fail_json["ts"], (int, float))


def test_no_quiet_flag_custom_tb_and_prism_bb_active_env(tmp_path: Path) -> None:
    (tmp_path / "test_env.py").write_text(
        "import os\n\n"
        "def test_active_env():\n"
        "    assert os.environ.get('PRISM_BB_ACTIVE') == '1'\n",
        encoding="utf-8",
    )

    # Custom --tb=line must suppress default --tb=short injection and never inject -q
    proc = _run_bb(tmp_path, "--tb=line", "test_env.py")
    assert proc.returncode == 0, proc.stderr
    cmd_line = (tmp_path / ".blackbox" / "latest_raw.log").read_text(encoding="utf-8").splitlines()[0]
    assert " -q" not in cmd_line
    assert "--tb=line" in cmd_line
    assert "--tb=short" not in cmd_line

    # Child --cmd subprocess also receives PRISM_BB_ACTIVE=1 (and handles ; inside quotes cleanly)
    cmd_check = f'"{sys.executable}" -c "import os, sys; sys.exit(0 if os.environ.get(\'PRISM_BB_ACTIVE\') == \'1\' else 1)"'
    p_cmd = _run_bb(tmp_path, "--cmd", cmd_check)
    assert p_cmd.returncode == 0, p_cmd.stderr
    assert p_cmd.stdout.strip().startswith("PASS [cmd |")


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
    assert lines[2].startswith("Slice: python scripts/bb_test.py --show 1 --max-lines 40 --run ")

    fail_json = json.loads((tmp_path / ".blackbox" / "latest_fail.json").read_text(encoding="utf-8"))
    assert [f["index"] for f in fail_json["failures"]] == [1, 2]
    assert fail_json["recalled_since_fail"] is False

    # Verify --show 1 returns the first failure strictly capped at --max-lines
    show_idx = _run_bb(tmp_path, "--show", "1", "--max-lines", "8")
    assert show_idx.returncode == 0, show_idx.stderr
    show_lines = show_idx.stdout.strip().splitlines()
    assert len(show_lines) <= 8
    assert "test_unit_contract" in show_lines[0]
    assert "truncated:" in show_lines[-1]

    # Verify recalled_since_fail was flipped to True
    after_show = json.loads((tmp_path / ".blackbox" / "latest_fail.json").read_text(encoding="utf-8"))
    assert after_show["recalled_since_fail"] is True

    # Verify substring --show works for the second failure too
    show_two = _run_bb(tmp_path, "--show", "test_second_fail", "--max-lines", "20")
    assert show_two.returncode == 0, show_two.stderr
    assert "bad stride" in show_two.stdout


def test_numeric_and_substring_recall_with_parametrized_node_ids(tmp_path: Path) -> None:
    (tmp_path / "test_param.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('pair', ['a-b', 'c-d'])\n"
        "def test_matrix(pair):\n"
        "    assert pair == 'ok', f'unexpected {pair}'\n",
        encoding="utf-8",
    )

    proc = _run_bb(tmp_path, "test_param.py")
    assert proc.returncode != 0
    assert "Slice: python scripts/bb_test.py --show 1 --max-lines 40" in proc.stdout

    # Numeric recall (--show 1 and --show 2) avoids PowerShell bracket-quoting issues
    p1 = _run_bb(tmp_path, "--show", "1", "--max-lines", "20")
    assert p1.returncode == 0, p1.stderr
    assert "test_matrix[a-b]" in p1.stdout
    assert "unexpected a-b" in p1.stdout

    p2 = _run_bb(tmp_path, "--show", "2", "--max-lines", "20")
    assert p2.returncode == 0, p2.stderr
    assert "test_matrix[c-d]" in p2.stdout

    # Exact substring recall including `[a-b]` also resolves cleanly
    p_sub = _run_bb(tmp_path, "--show", "test_matrix[a-b]", "--max-lines", "20")
    assert p_sub.returncode == 0, p_sub.stderr
    assert "test_matrix[a-b]" in p_sub.stdout

    # DB logs canonical test_id target and kind='test' for numeric & substring recalls alike
    rows = _query_events(tmp_path)
    recalls = [r for r in rows if r[0] == "bb_recall"]
    assert len(recalls) == 3
    assert recalls[0][1] == "test_param.py::test_matrix[a-b]"
    assert recalls[1][1] == "test_param.py::test_matrix[c-d]"
    assert recalls[2][1] == "test_param.py::test_matrix[a-b]"
    assert all(r[6] == "test" for r in recalls)


def test_strike2_auto_slice_triggers_and_accounts_honest_bytes_and_suppresses_after_show(
    tmp_path: Path,
) -> None:
    (tmp_path / "test_flaky.py").write_text(
        "def _deep(n: int):\n"
        "    if n == 0:\n"
        "        assert 10 == 20, 'strike_two_marker'\n"
        "    _deep(n - 1)\n\n"
        "def test_repeat_fail():\n"
        "    _deep(12)\n",
        encoding="utf-8",
    )

    # Strike 1: strictly 3 lines, no auto-slice
    p1 = _run_bb(tmp_path, "test_flaky.py")
    assert p1.returncode != 0
    p1_lines = p1.stdout.strip().splitlines()
    assert len(p1_lines) == 3
    assert "Auto-slice (strike 2):" not in p1.stdout

    # Strike 2 (without calling --show in between): appends Auto-slice (strike 2): + <= 10 tail lines (<= 12 total appended)
    p2 = _run_bb(tmp_path, "test_flaky.py")
    assert p2.returncode != 0
    p2_lines = p2.stdout.strip().splitlines()
    assert len(p2_lines) > 3
    assert p2_lines[3] == "Auto-slice (strike 2):"
    appended = p2_lines[3:]
    assert len(appended) <= 12
    assert "strike_two_marker" in "\n".join(appended)

    # Verify honest emitted_bytes accounting in SQLite equals exact stdout UTF-8 length
    rows = _query_events(tmp_path)
    bb_rows = [r for r in rows if r[0] == "bb_test"]
    assert len(bb_rows) == 2
    assert bb_rows[0][3] == len(p1.stdout.encode("utf-8"))
    assert bb_rows[1][3] == len(p2.stdout.encode("utf-8"))
    assert bb_rows[1][3] > bb_rows[0][3]

    # Now call --show 1; the subsequent identical fail MUST suppress Strike-2 auto-slice
    p_show = _run_bb(tmp_path, "--show", "1", "--max-lines", "10")
    assert p_show.returncode == 0, p_show.stderr

    p3 = _run_bb(tmp_path, "test_flaky.py")
    assert p3.returncode != 0
    p3_lines = p3.stdout.strip().splitlines()
    assert len(p3_lines) == 3
    assert "Auto-slice (strike 2):" not in p3.stdout

    # Backdate latest_fail.json past the 30-min (1800s) Strike-2 window -> must NOT trigger Strike-2
    fail_path = tmp_path / ".blackbox" / "latest_fail.json"
    stale_data = json.loads(fail_path.read_text(encoding="utf-8"))
    stale_data["ts"] = float(stale_data["ts"]) - 2000.0
    stale_data["recalled_since_fail"] = False
    fail_path.write_text(json.dumps(stale_data, indent=2), encoding="utf-8")

    p4 = _run_bb(tmp_path, "test_flaky.py")
    assert p4.returncode != 0
    assert len(p4.stdout.strip().splitlines()) == 3
    assert "Auto-slice (strike 2):" not in p4.stdout


def test_custom_cmd_pass_and_fail(tmp_path: Path) -> None:
    cmd_ok = f'"{sys.executable}" -c "print(\'hello\')"'
    p_ok = _run_bb(tmp_path, "--cmd", cmd_ok)
    assert p_ok.returncode == 0, p_ok.stderr
    assert len(p_ok.stdout.strip().splitlines()) == 1
    assert p_ok.stdout.startswith("PASS [cmd |")

    cmd_bad = f'"{sys.executable}" -c "raise RuntimeError(\'boom\')"'
    p_bad = _run_bb(tmp_path, "--cmd", cmd_bad)
    assert p_bad.returncode != 0
    lines = p_bad.stdout.strip().splitlines()
    assert len(lines) <= 3
    assert lines[0].startswith("NO PASS [cmd |")
    assert "boom" in lines[1]
    assert lines[2].startswith("Slice: python scripts/bb_test.py --show 1 --max-lines 40 --run ")

    # --cmd without --kind defaults to kind='cmd' in SQLite
    rows = _query_events(tmp_path)
    assert len(rows) == 2
    assert rows[0][6] == "cmd"
    assert rows[1][6] == "cmd"


def test_lint_typecheck_diagnostics_ansi_windows_paths_and_profiles(tmp_path: Path) -> None:
    # Helper script emitting ANSI-colored ruff/mypy/tsc-style diagnostics (including Windows drive letter & file(line,col))
    (tmp_path / "fake_lint.py").write_text(
        "import sys\n"
        "if '--ok' in sys.argv:\n"
        "    print('All checks passed!')\n"
        "    sys.exit(0)\n"
        "print('\\x1b[1;31mscripts/alpha.py:12:5:\\x1b[0m F401 `os` imported but unused')\n"
        "print('   |')\n"
        "print('12 | import os')\n"
        "print('   |        ^^ F401')\n"
        "print('C:\\\\work\\\\repo\\\\src\\\\beta.ts(44,9): error TS2322: Type string is not number')\n"
        "print('Found 2 errors.')\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    (tmp_path / "fake_tc.py").write_text(
        "import sys\n"
        "if '--ok' in sys.argv:\n"
        "    print('Success: no issues found in 3 source files')\n"
        "    sys.exit(0)\n"
        "print('\\x1b[1mscripts/mod.py:27:\\x1b[0m \\x1b[31merror:\\x1b[0m Incompatible return type [return-value]')\n"
        "print('scripts/mod.py:27: note: Expected int, got str')\n"
        "print('C:\\\\work\\\\repo\\\\scripts\\\\other.py:8:3: error: Undefined name foo')\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    (tmp_path / "fake_test.py").write_text(
        "print('1 passed in 0.01s')\n",
        encoding="utf-8",
    )

    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir(parents=True)
    cfg = {
        "cmd": f'"{sys.executable}" fake_test.py',
        "profiles": {
            "lint": f'"{sys.executable}" fake_lint.py',
            "tc": {"cmd": f'"{sys.executable}" fake_tc.py', "kind": "typecheck"},
        },
    }
    (agents_dir / "bb_test.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    # 1. Legacy top-level {"cmd": "..."} defaults to kind="test" and preserves PASS format
    p_top = _run_bb(tmp_path)
    assert p_top.returncode == 0, p_top.stderr
    assert p_top.stdout.strip().startswith("PASS [")
    assert "PASS [cmd" not in p_top.stdout

    # 2. String profile "lint" infers kind="lint", strips ANSI, parses file:line:col & C:\...\file(line,col)
    p_lint_fail = _run_bb(tmp_path, "--profile", "lint")
    assert p_lint_fail.returncode == 1
    llines = p_lint_fail.stdout.strip().splitlines()
    assert len(llines) == 3
    assert llines[0].startswith("NO PASS [lint | 2 failed |")
    assert "scripts/alpha.py:12:5" in llines[1]
    assert "\x1b[" not in p_lint_fail.stdout
    assert llines[2].startswith("Slice: python scripts/bb_test.py --show 1 --max-lines 40 --run ")

    # Recall #2 (Windows drive letter + file(line,col)) via --show 2
    p_lint_s2 = _run_bb(tmp_path, "--show", "2", "--max-lines", "20")
    assert p_lint_s2.returncode == 0, p_lint_s2.stderr
    assert "C:/work/repo/src/beta.ts:44:9" in p_lint_s2.stdout
    assert "TS2322" in p_lint_s2.stdout

    # Passing lint profile -> 1-line PASS [lint | ... | ...s]
    p_lint_ok = _run_bb(tmp_path, "--profile", "lint", "--ok")
    assert p_lint_ok.returncode == 0, p_lint_ok.stderr
    assert len(p_lint_ok.stdout.strip().splitlines()) == 1
    assert p_lint_ok.stdout.strip().startswith("PASS [lint | All checks passed! |")

    # 3. Dict profile "tc" uses kind="typecheck", attaches mypy note: to diag #1 (2 errors, not 3!)
    p_tc_fail = _run_bb(tmp_path, "--profile", "tc")
    assert p_tc_fail.returncode == 1
    tlines = p_tc_fail.stdout.strip().splitlines()
    assert len(tlines) == 3
    assert tlines[0].startswith("NO PASS [typecheck | 2 failed |")
    assert "scripts/mod.py:27" in tlines[1]

    p_tc_s1 = _run_bb(tmp_path, "--show", "1", "--max-lines", "20")
    assert p_tc_s1.returncode == 0, p_tc_s1.stderr
    assert "note: Expected int, got str" in p_tc_s1.stdout

    p_tc_ok = _run_bb(tmp_path, "--profile", "tc", "--ok")
    assert p_tc_ok.returncode == 0, p_tc_ok.stderr
    assert p_tc_ok.stdout.strip().startswith("PASS [typecheck | Success: no issues found")

    # Verify DB kind attribution for every run and recall
    rows = _query_events(tmp_path)
    kinds_by_tool = [(r[0], r[6]) for r in rows]
    assert kinds_by_tool == [
        ("bb_test", "test"),
        ("bb_test", "lint"),
        ("bb_recall", "lint"),
        ("bb_test", "lint"),
        ("bb_test", "typecheck"),
        ("bb_recall", "typecheck"),
        ("bb_test", "typecheck"),
    ]


def test_kind_diff_collapses_heavy_artifacts_preserves_normal_diff_and_recalls(
    tmp_path: Path,
) -> None:
    def _git(*args: str) -> None:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"

    _git("init")
    _git("config", "user.email", "prism-test@example.com")
    _git("config", "user.name", "Prism Test")
    _git("config", "core.autocrlf", "false")

    # Initial committed files
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def greet():\n    return 'hello'\n", encoding="utf-8")
    (tmp_path / "package-lock.json").write_text('{"lockfileVersion": 3, "deps": {}}\n', encoding="utf-8")
    ui_dir = tmp_path / "plugins" / "prism-telemetry-ui" / "ui"
    ui_dir.mkdir(parents=True)
    (ui_dir / "dashboard.html").write_text("<!DOCTYPE html><html><body>v1</body></html>\n", encoding="utf-8")
    (tmp_path / "data.json").write_text('{"blob": "short"}\n', encoding="utf-8")
    (tmp_path / "big_src.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "ui.snap").write_text("snap v1\n", encoding="utf-8")
    (tmp_path / "app.min.js").write_text("var a=1;\n", encoding="utf-8")

    _git("add", ".")
    _git("commit", "-m", "init")

    # 1. Clean diff -> 1-line PASS [diff | 0 files changed | ...s]
    p_clean = _run_bb(tmp_path, "--kind", "diff")
    assert p_clean.returncode == 0, p_clean.stderr
    assert len(p_clean.stdout.strip().splitlines()) == 1
    assert p_clean.stdout.strip().startswith("PASS [diff | 0 files changed |")

    # 2. Mutate normal source + lockfile + bundled HTML + snapshot + minified + >2000-char line + over-cap file
    (tmp_path / "src" / "app.py").write_text(
        "def greet():\n    return 'hello — prism'\n", encoding="utf-8"
    )
    (tmp_path / "package-lock.json").write_text(
        '{"lockfileVersion": 3, "deps": {"a": "1.0.0", "b": "2.0.0"}}\n', encoding="utf-8"
    )
    (ui_dir / "dashboard.html").write_text(
        "<!DOCTYPE html><html><body>v2-bundled</body></html>\n", encoding="utf-8"
    )
    (tmp_path / "data.json").write_text(
        '{"blob": "' + ("z" * 2_200) + '"}\n', encoding="utf-8"
    )
    (tmp_path / "big_src.py").write_text(
        "\n".join(f"line_{i} = {i}" for i in range(120)) + "\n", encoding="utf-8"
    )
    (tmp_path / "ui.snap").write_text("snap v2\n", encoding="utf-8")
    (tmp_path / "app.min.js").write_text("var a=2;\n", encoding="utf-8")

    # Configure diff.max_file_bytes in .agents/bb_test.json so big_src.py exceeds cap
    agents_dir = tmp_path / ".agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    (agents_dir / "bb_test.json").write_text(
        json.dumps({"diff": {"max_file_bytes": 1000}}), encoding="utf-8"
    )

    p_diff = _run_bb(tmp_path, "--kind", "diff")
    assert p_diff.returncode == 0, p_diff.stderr
    out = p_diff.stdout

    # Normal source file diff is emitted verbatim (including UTF-8 em-dash)
    assert "diff --git a/src/app.py b/src/app.py" in out
    assert "+    return 'hello — prism'" in out

    # Heavy/lockfile/bundled/snapshot/minified/>2000-char/over-cap files are collapsed into 1-line indexed summaries
    for expected_collapsed in (
        "app.min.js",
        "big_src.py",
        "data.json",
        "package-lock.json",
        "plugins/prism-telemetry-ui/ui/dashboard.html",
        "ui.snap",
    ):
        assert f"] {expected_collapsed} (" in out
        assert "-> Slice: python scripts/bb_test.py --show " in out
    assert "v2-bundled" not in out
    assert ("z" * 500) not in out

    # Full raw diff is archived in .blackbox/latest_raw.log
    raw_log = (tmp_path / ".blackbox" / "latest_raw.log").read_text(encoding="utf-8")
    assert "v2-bundled" in raw_log
    assert ("z" * 500) in raw_log

    # Recall collapsed artifact via numeric --show 1 and substring --show package-lock.json
    fail_json = json.loads((tmp_path / ".blackbox" / "latest_fail.json").read_text(encoding="utf-8"))
    assert fail_json["kind"] == "diff"
    assert len(fail_json["failures"]) == 6
    assert [f["index"] for f in fail_json["failures"]] == [1, 2, 3, 4, 5, 6]

    p_show1 = _run_bb(tmp_path, "--show", "1", "--max-lines", "15")
    assert p_show1.returncode == 0, p_show1.stderr
    assert len(p_show1.stdout.strip().splitlines()) <= 15
    assert "SLICE: " in p_show1.stdout

    p_show_lock = _run_bb(tmp_path, "--show", "package-lock.json", "--max-lines", "20")
    assert p_show_lock.returncode == 0, p_show_lock.stderr
    assert "SLICE: package-lock.json" in p_show_lock.stdout
    assert '"b": "2.0.0"' in p_show_lock.stdout

    # CLI --diff-cap overrides config max_file_bytes (small cap collapses src/app.py too)
    p_tight = _run_bb(tmp_path, "--kind", "diff", "--diff-cap", "50")
    assert p_tight.returncode == 0, p_tight.stderr
    assert "] src/app.py (" in p_tight.stdout

    # Telemetry logs kind="diff" for both bb_test and bb_recall, with physical raw > emitted
    rows = _query_events(tmp_path)
    diff_test_rows = [r for r in rows if r[0] == "bb_test" and r[6] == "diff"]
    diff_recall_rows = [r for r in rows if r[0] == "bb_recall" and r[6] == "diff"]
    assert len(diff_test_rows) == 3  # clean diff + collapsed diff + tight-cap diff
    assert diff_test_rows[1][2] > diff_test_rows[1][3] > 0
    assert len(diff_recall_rows) == 2
    assert diff_recall_rows[1][1] == "package-lock.json"


def test_invalid_kind_and_unknown_profile_return_exit_2(tmp_path: Path) -> None:
    p_bad_kind = _run_bb(tmp_path, "--kind", "unknown_kind")
    assert p_bad_kind.returncode == 2
    assert "Invalid --kind" in p_bad_kind.stderr

    p_bad_prof = _run_bb(tmp_path, "--profile", "does_not_exist")
    assert p_bad_prof.returncode == 2
    assert "Unknown profile" in p_bad_prof.stderr


_STUB_BB_3D = (
    "import sys\n"
    "args = sys.argv[1:]\n"
    "assert args and args[0] == '--check', args\n"
    "if '--clean' in args:\n"
    "    print('parts/bracket.gcode: 18234 moves, 212 layers')\n"
    "    print('0 errors (2 files checked)')\n"
    "    sys.exit(0)\n"
    "print('parts/bracket.gcode:4120: [BLOB] 14 retractions within 0.8mm at X41.2 Y17.0 (layer 37)')\n"
    "print('parts/bracket.gcode:9001: [PLUNGE] Z drops 0.6mm mid-layer')\n"
    "print('parts/lid.stl:0: [OPEN_MESH] 3 boundary edges')\n"
    "print('3 errors (2 files checked)')\n"
    "sys.exit(1)\n"
)


def test_kind_3d_builtin_default_pass_fail_recall_and_missing_script(tmp_path: Path) -> None:
    # Missing scripts/bb_3d.py -> clear usage error, exit 2
    p_missing = _run_bb(tmp_path, "--kind", "3d", "parts/bracket.gcode")
    assert p_missing.returncode == 2
    assert "scripts/bb_3d.py" in p_missing.stderr
    assert p_missing.stdout == ""

    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "bb_3d.py").write_text(_STUB_BB_3D, encoding="utf-8")

    p_ok = _run_bb(tmp_path, "--kind", "3d", "parts/bracket.gcode", "--clean")
    assert p_ok.returncode == 0, p_ok.stderr
    ok_lines = p_ok.stdout.strip().splitlines()
    assert len(ok_lines) == 1
    assert ok_lines[0].startswith("PASS [3d | 0 errors (2 files checked) | ")
    assert ok_lines[0].endswith("s]")
    cmd_line = (tmp_path / ".blackbox" / "latest_raw.log").read_text(encoding="utf-8").splitlines()[0]
    assert "bb_3d.py --check parts/bracket.gcode --clean" in cmd_line.replace("\\", "/")

    p_bad = _run_bb(tmp_path, "--kind", "3d", "parts/bracket.gcode")
    assert p_bad.returncode == 1
    bad_lines = p_bad.stdout.strip().splitlines()
    assert len(bad_lines) == 3
    assert bad_lines[0].startswith("NO PASS [3d | 3 failed |")
    assert bad_lines[1].startswith("First fail: parts/bracket.gcode:4120 -> [BLOB] 14 retractions")
    assert bad_lines[1].endswith("(@ parts/bracket.gcode:4120)")
    assert bad_lines[2].startswith("Slice: python scripts/bb_test.py --show 1 --max-lines 40 --run ")

    p_show = _run_bb(tmp_path, "--show", "1")
    assert p_show.returncode == 0, p_show.stderr
    assert "[BLOB]" in p_show.stdout and "[PLUNGE]" not in p_show.stdout
    p_show3 = _run_bb(tmp_path, "--show", "3")
    assert "parts/lid.stl" in p_show3.stdout and "[OPEN_MESH]" in p_show3.stdout

    # Profiles may declare kind "3d" (with or without an explicit cmd)
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "bb_test.json").write_text(
        json.dumps({"profiles": {"print": {"kind": "3d"}}}), encoding="utf-8"
    )
    p_prof = _run_bb(tmp_path, "--profile", "print", "parts/bracket.gcode", "--clean")
    assert p_prof.returncode == 0, p_prof.stderr
    assert p_prof.stdout.startswith("PASS [3d | ")

    rows = _query_events(tmp_path)
    bb_rows = [r for r in rows if r[0] == "bb_test"]
    assert [r[6] for r in bb_rows] == ["3d", "3d", "3d"]
    assert bb_rows[1][5] == "parts/bracket.gcode:4120"
    assert bb_rows[0][1] == "bb_3d --check parts/bracket.gcode --clean"


def test_default_pytest_invocation_never_injects_quiet_flag(tmp_path: Path) -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import bb_test  # type: ignore[import-not-found]
    finally:
        sys.path.pop(0)
    _, cmd, use_shell, target, _, _ = bb_test._resolve_invocation(
        tmp_path, custom_cmd=None, kind=None, profile=None, diff_cap=None, extra_args=["tests/"]
    )
    assert use_shell is False
    assert isinstance(cmd, list)
    assert cmd[1:3] == ["-m", "pytest"]
    assert "-q" not in cmd and "--quiet" not in cmd
    assert "--tb=short" in cmd
    assert target == "tests/"


def test_strike2_excerpt_capped_prefers_assertions_and_logs_meta(tmp_path: Path) -> None:
    # Deep recursion produces a long traceback; the excerpt must stay <= 12 lines.
    (tmp_path / "test_deep.py").write_text(
        "def _deep(n: int):\n"
        "    if n == 0:\n"
        "        value = {'k': 1}\n"
        "        assert value == {'k': 2}, 'cap_marker'\n"
        "    _deep(n - 1)\n\n"
        "def test_deep():\n"
        "    _deep(30)\n",
        encoding="utf-8",
    )
    p1 = _run_bb(tmp_path, "test_deep.py")
    assert len(p1.stdout.strip().splitlines()) == 3
    p2 = _run_bb(tmp_path, "test_deep.py")
    lines = p2.stdout.strip().splitlines()
    assert lines[3] == "Auto-slice (strike 2):"
    excerpt = lines[3:]
    assert 2 <= len(excerpt) <= 12
    assert any(ln.startswith("E ") for ln in excerpt)
    assert "cap_marker" in "\n".join(excerpt)
    # Prefers assertion-bearing lines over blind tail of recursion frames
    assert sum(1 for ln in excerpt if "_deep(n - 1)" in ln) <= 1

    db = sqlite3.connect(str(tmp_path / ".blackbox" / "prism_metrics.db"))
    try:
        metas = [r[0] for r in db.execute("SELECT meta_json FROM events WHERE tool='bb_test' ORDER BY id")]
    finally:
        db.close()
    assert metas[0] in ("", None)
    meta2 = json.loads(metas[1])
    expected = len(("\n" + "\n".join(excerpt)).encode("utf-8"))
    assert meta2["strike2_bytes"] == expected
    assert meta2["strike2_lines"] == len(excerpt)

    # --show in between suppresses the excerpt
    _run_bb(tmp_path, "--show", "1", "--max-lines", "5")
    p3 = _run_bb(tmp_path, "test_deep.py")
    assert len(p3.stdout.strip().splitlines()) == 3


def test_strike2_keeps_the_error_message_of_a_long_diff() -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import bb_test  # type: ignore[import-not-found]
    finally:
        sys.path.pop(0)
    out = bb_test._build_strike2_lines("\n".join(["E   AssertionError: the message", *(f"E     diff {i}" for i in range(40))]))
    assert out[1] == "E   AssertionError: the message" and out[-1] == "E     diff 39"
    assert len(out) == 1 + bb_test.STRIKE2_TAIL_LINES


def test_strike2_generic_diagnostic_tail_is_capped(tmp_path: Path) -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import bb_test  # type: ignore[import-not-found]
    finally:
        sys.path.pop(0)
    tb = "\n".join(f"frame {i}" for i in range(50)) + "\n" + ("y" * 5000)
    out = bb_test._build_strike2_lines(tb)
    assert out[0] == "Auto-slice (strike 2):"
    assert len(out) == 1 + bb_test.STRIKE2_TAIL_LINES
    assert all(len(ln) <= bb_test.STRIKE2_LINE_CHARS for ln in out)
    assert bb_test._build_strike2_lines("") == []


def test_kind_diff_collapses_prebundled_dashboard_html_to_one_line(tmp_path: Path) -> None:
    def _git(*args: str) -> None:
        proc = subprocess.run(["git", *args], cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8")
        assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"

    _git("init")
    _git("config", "user.email", "prism-test@example.com")
    _git("config", "user.name", "Prism Test")
    _git("config", "core.autocrlf", "false")
    rel = Path("plugins") / "prism-telemetry-ui" / "ui" / "dashboard.html"
    dst = tmp_path / rel
    dst.parent.mkdir(parents=True)
    dst.write_text("<!DOCTYPE html><html><body>v1</body></html>\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "init")

    real_bundle = REPO_ROOT / rel
    if real_bundle.is_file():
        dst.write_bytes(real_bundle.read_bytes())
    else:
        dst.write_text("<html><script>" + ("var a=1;" * 9000) + "</script></html>\n", encoding="utf-8")

    p = _run_bb(tmp_path, "--kind", "diff")
    assert p.returncode == 0, p.stderr
    out_lines = p.stdout.strip().splitlines()
    assert len(out_lines) == 1
    assert out_lines[0].startswith("[COLLAPSED #1] plugins/prism-telemetry-ui/ui/dashboard.html (")
    assert out_lines[0].endswith("-> Slice: python scripts/bb_test.py --show 1 --max-lines 40")

    p_show = _run_bb(tmp_path, "--show", "1", "--max-lines", "6")
    assert p_show.returncode == 0, p_show.stderr
    show_lines = p_show.stdout.strip().splitlines()
    assert len(show_lines) <= 6
    assert show_lines[0].startswith("SLICE: plugins/prism-telemetry-ui/ui/dashboard.html")

    # Generic rule: any >64 KB .html section collapses even under a raised diff cap
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import bb_test  # type: ignore[import-not-found]
    finally:
        sys.path.pop(0)
    big_html = ["diff --git a/web/app.html b/web/app.html", "+++ b/web/app.html"] + ["+<p>x</p>" * 10] * 1000
    res = bb_test.process_diff_output("\n".join(big_html) + "\n", diff_cap=10_000_000)
    assert res["collapsed_count"] == 1
    assert res["emitted"].startswith("[COLLAPSED #1] web/app.html (")


def test_adaptive_slice_hint_bumps_cap_only_on_deep_tracebacks(tmp_path: Path) -> None:
    # Build a failing test with a > 45-line traceback (deep nested call chain)
    frames = []
    for idx in range(18):
        body = f"return f{idx + 1}()" if idx < 17 else "assert {'a': 1, 'b': 2} == {'a': 1, 'b': 99}"
        frames.append(f"def f{idx}():\n    {body}\n")
    frames.append("def test_deep_diff():\n    f0()\n")
    (tmp_path / "test_deep.py").write_text("\n".join(frames), encoding="utf-8")

    proc = _run_bb(tmp_path, "test_deep.py", "--tb=long")
    assert proc.returncode == 1
    lines = proc.stdout.strip().splitlines()
    assert len(lines) == 3
    m = re.search(r"--show 1 --max-lines (\d+) --run \S+$", lines[2])
    assert m is not None, lines[2]
    suggested = int(m.group(1))
    assert 40 < suggested <= 80, lines[2]

    # Unit check on helper bounds
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import bb_test  # type: ignore[import-not-found]
    finally:
        sys.path.pop(0)
    assert bb_test._recommended_slice_lines("a\n" * 12) == 40
    assert bb_test._recommended_slice_lines("a\n" * 40) == 40
    assert bb_test._recommended_slice_lines("a\n" * 52) == 60
    assert bb_test._recommended_slice_lines("a\n" * 200) == 80


def test_changed_blast_radius_selects_only_impacted_tests(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "templates").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "alpha.py").write_text("def val():\n    return 1\n", encoding="utf-8")
    (tmp_path / "pkg" / "beta.py").write_text("def val():\n    return 2\n", encoding="utf-8")
    (tmp_path / "templates" / "widget.txt").write_text("v1\n", encoding="utf-8")
    (tmp_path / "tests" / "test_alpha.py").write_text(
        "from pkg.alpha import val\n\ndef test_a():\n    assert val() == 1\n", encoding="utf-8"
    )
    (tmp_path / "tests" / "test_beta.py").write_text(
        "from pkg.beta import val\n\ndef test_b():\n    assert val() == 2\n", encoding="utf-8"
    )
    (tmp_path / "tests" / "test_widget.py").write_text(
        "from pathlib import Path\n\ndef test_w():\n    assert Path('templates/widget.txt').exists()\n",
        encoding="utf-8",
    )

    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(git + args, cwd=tmp_path, check=True, capture_output=True)

    # Clean tree -> 0 impacted tests no-op
    clean = _run_bb(tmp_path, "--changed")
    assert clean.returncode == 3
    assert clean.stdout.strip().startswith("UNVERIFIED [changed | nothing changed")

    # Touch pkg/alpha.py -> runs ONLY tests/test_alpha.py (1 passed, skips beta & widget)
    (tmp_path / "pkg" / "alpha.py").write_text("def val():\n    return 1  # edited\n", encoding="utf-8")
    hit_a = _run_bb(tmp_path, "--changed")
    assert hit_a.returncode == 0, hit_a.stdout + hit_a.stderr
    assert "1 passed" in hit_a.stdout, hit_a.stdout

    # Also touch non-imported template referenced by filename in test_widget.py -> 2 passed
    (tmp_path / "templates" / "widget.txt").write_text("v2\n", encoding="utf-8")
    hit_aw = _run_bb(tmp_path, "--changed")
    assert hit_aw.returncode == 0, hit_aw.stdout + hit_aw.stderr
    assert "2 passed" in hit_aw.stdout, hit_aw.stdout


def test_changed_flat_scripts_selects_both_sys_path_importer_and_subprocess_test(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests").mkdir()
    # Flat scripts/ directory (NO __init__.py): tool_a imports sibling tool_b
    (tmp_path / "scripts" / "tool_b.py").write_text(
        "import sys\n\ndef val() -> int:\n    return 42\n\nif __name__ == '__main__':\n    print(val())\n",
        encoding="utf-8",
    )
    (tmp_path / "scripts" / "tool_a.py").write_text(
        "import tool_b\n\ndef double() -> int:\n    return tool_b.val() * 2\n",
        encoding="utf-8",
    )
    # test_tool_a imports tool_a via sys.path (2-hop AST consumer of tool_b)
    (tmp_path / "tests" / "test_tool_a.py").write_text(
        "from pathlib import Path\nimport sys\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))\n"
        "import tool_a\n\ndef test_double() -> None:\n    assert tool_a.double() == 84\n",
        encoding="utf-8",
    )
    # test_tool_b invokes scripts/tool_b.py via subprocess.run (NO Python import!)
    (tmp_path / "tests" / "test_tool_b.py").write_text(
        "from pathlib import Path\nimport subprocess\nimport sys\n\n"
        "def test_cli() -> None:\n"
        "    script = Path(__file__).resolve().parent.parent / 'scripts' / 'tool_b.py'\n"
        "    p = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, check=True)\n"
        "    assert p.stdout.strip() == '42'\n",
        encoding="utf-8",
    )
    # Unrelated test must NOT be selected
    (tmp_path / "tests" / "test_unrelated.py").write_text(
        "def test_other() -> None:\n    assert True\n",
        encoding="utf-8",
    )

    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(git + args, cwd=tmp_path, check=True, capture_output=True)

    # Dirty scripts/tool_b.py -> MUST select BOTH test_tool_a.py AND test_tool_b.py (2 passed, not 1 or 3)
    (tmp_path / "scripts" / "tool_b.py").write_text(
        "import sys\n\ndef val() -> int:\n    return 42  # touched\n\nif __name__ == '__main__':\n    print(val())\n",
        encoding="utf-8",
    )

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        import bb_test  # type: ignore[import-not-found]
    finally:
        sys.path.pop(0)
    changed, selected, _ = bb_test._select_changed_tests(tmp_path)
    assert changed == ["scripts/tool_b.py"]
    assert selected == ["tests/test_tool_a.py", "tests/test_tool_b.py"]

    proc = _run_bb(tmp_path, "--changed")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "2 passed" in proc.stdout, proc.stdout

