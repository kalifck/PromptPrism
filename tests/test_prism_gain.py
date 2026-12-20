"""Self-tests for scripts/prism_gain.py and silent WAL instrumentation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
import prism_gain  # noqa: E402


def _run_script(
    script: str,
    root: Path,
    *args: str,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / script), "--root", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def test_silent_wal_instrumentation_and_opt_out(tmp_path: Path) -> None:
    (tmp_path / "test_demo.py").write_text(
        "def test_ok():\n    assert 2 * 2 == 4\n", encoding="utf-8"
    )
    # 1. Opt-out via PRISM_METRICS=0 creates no DB
    p_off = _run_script(
        "bb_test.py", tmp_path, "test_demo.py", extra_env={"PRISM_METRICS": "0"}
    )
    assert p_off.returncode == 0
    assert len(p_off.stdout.strip().splitlines()) == 1
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    assert not db_path.exists()

    # 2. Enabled run writes WAL SQLite row with strictly 1-line stdout
    p_on = _run_script("bb_test.py", tmp_path, "test_demo.py")
    assert p_on.returncode == 0
    assert len(p_on.stdout.strip().splitlines()) == 1
    assert p_on.stdout.startswith("PASS [")
    assert db_path.is_file()

    conn = sqlite3.connect(str(db_path))
    try:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"
        rows = conn.execute("SELECT tool, target, raw_bytes, emitted_bytes, exit_code FROM events").fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "bb_test"
        assert rows[0][1] == "test_demo.py"
        assert rows[0][2] > rows[0][3] > 0
        assert rows[0][4] == 0
    finally:
        conn.close()


def test_concurrent_wal_appends(tmp_path: Path) -> None:
    def _worker(i: int) -> None:
        prism_gain.log_event(
            tmp_path,
            tool="bb_test",
            target=f"tests/test_{i % 4}.py",
            raw_bytes=4000,
            emitted_bytes=40,
            exit_code=0,
            elapsed_ms=15,
            ts=1_700_000_000.0 + i,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_worker, range(24)))

    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    conn = sqlite3.connect(str(db_path))
    try:
        count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        assert count == 24
    finally:
        conn.close()


def test_repo_graph_canary_capped_offload_and_10min_dedup(tmp_path: Path) -> None:
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "schema.py").write_text(
        "class Item:\n    pass\n" + ("# pad\n" * 40), encoding="utf-8"
    )
    (tmp_path / "plugins").mkdir()
    for i in range(1, 11):
        (tmp_path / "plugins" / f"p{i:02d}.py").write_text(
            f"from core.schema import Item\ndef run(x: Item) -> int:\n    return {i}\n"
            + ("# plugin padding line\n" * 30),
            encoding="utf-8",
        )

    # First --impact logs corpus_bytes (all 11 files) and canary-capped neighborhood_bytes (schema + 1 canary)
    p1 = _run_script("repo_graph.py", tmp_path, "--impact", "core/schema.py")
    assert p1.returncode == 0
    # Immediate repeat --impact within 10 min should be deduped at read time
    p2 = _run_script("repo_graph.py", tmp_path, "--impact", "core/schema.py")
    assert p2.returncode == 0
    # --write-map logs corpus_bytes but neighborhood_bytes=0
    p3 = _run_script("repo_graph.py", tmp_path, "--write-map")
    assert p3.returncode == 0

    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT mode, files_scanned, corpus_bytes, neighborhood_bytes FROM events ORDER BY id"
        ).fetchall()
    finally:
        conn.close()

    assert len(rows) == 3
    schema_sz = (tmp_path / "core" / "schema.py").stat().st_size
    canary_sz = (tmp_path / "plugins" / "p01.py").stat().st_size
    assert rows[0][0] == "impact"
    assert rows[0][1] == 11
    assert rows[0][2] > schema_sz + canary_sz * 5  # Full corpus scanned
    assert rows[0][3] == schema_sz + canary_sz  # Collapsed pool capped to 1 canary!
    assert rows[2][0] == "write_map"
    assert rows[2][3] == 0

    metrics = prism_gain.compute_metrics([("ws", db_path)], days=0)
    assert metrics["ast_offload"]["calls"] == 3
    assert metrics["ast_offload"]["dedup_skipped"] == 1
    assert metrics["ast_offload"]["deduped_neighborhood_tokens"] == prism_gain.est_tokens(
        schema_sz + canary_sz
    )


def test_recall_health_deep_recall_and_exact_net_accounting(tmp_path: Path) -> None:
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    t0 = 1_700_000_000.0

    # 1 failing bb_test run: raw=10,000 bytes (2500 tok), emitted=200 bytes (50 tok)
    prism_gain.log_event(
        tmp_path,
        tool="bb_test",
        target="tests/test_math.py",
        raw_bytes=10_000,
        emitted_bytes=200,
        exit_code=1,
        elapsed_ms=50,
        first_fail_id="tests/test_math.py::test_div",
        ts=t0,
    )
    # Recall 1 at max_lines=20 -> normal recall (emitted=800 bytes = 200 tok, raw_fail=3200 bytes = 800 tok)
    prism_gain.log_event(
        tmp_path,
        tool="bb_recall",
        target="tests/test_math.py::test_div",
        raw_bytes=3200,
        emitted_bytes=800,
        max_lines=20,
        ts=t0 + 30,
    )
    # Recall 2 within 10 min with larger max_lines=60 -> deep_recall=1!
    prism_gain.log_event(
        tmp_path,
        tool="bb_recall",
        target="tests/test_math.py::test_div",
        raw_bytes=3200,
        emitted_bytes=1600,
        max_lines=60,
        ts=t0 + 120,
    )
    # Recall 3 > 10 min after Recall 2 with even larger max_lines=100 -> NOT deep_recall
    prism_gain.log_event(
        tmp_path,
        tool="bb_recall",
        target="tests/test_math.py::test_div",
        raw_bytes=3200,
        emitted_bytes=2000,
        max_lines=100,
        ts=t0 + 900,
    )

    m = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 1000)
    # Exact net accounting: raw 2500 - (bb_emitted 50 + recall 200 + 400 + 500 = 1150) = 1350 tok
    assert m["stdout"]["raw_tokens"] == 2500
    assert m["stdout"]["emitted_tokens"] == 1150
    assert m["stdout"]["net_saved_tokens"] == 1350
    assert m["stdout"]["compression_pct"] == 54.0
    assert m["recall_health"]["recalls"] == 3
    assert m["recall_health"]["deep_recalls"] == 1
    assert m["recall_health"]["deep_recall_rate_pct"] == 33.33


def test_negative_net_savings_unclamped_and_zero_raw_na_guard(tmp_path: Path) -> None:
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    t0 = 1_700_000_000.0
    # Only a recall event in the filtered window (sum(bb_test raw) == 0)
    prism_gain.log_event(
        tmp_path,
        tool="bb_recall",
        target="tests/secret_mod.py::test_leak",
        raw_bytes=2000,
        emitted_bytes=1200,
        max_lines=40,
        ts=t0,
    )

    m = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 10)
    assert m["stdout"]["compression_pct"] is None
    assert m["stdout"]["net_saved_tokens"] == -300  # Unclamped!
    assert m["runway"]["hard_measured_tokens"] == -300
    assert m["runway"]["hard_measured_pct"] < 0

    md = prism_gain.render_markdown(m)
    assert "N/A" in md
    assert "--" in md  # Negative sign escaped cleanly for Shields.io
    # Privacy: zero file paths or test IDs in aggregate-only --markdown
    assert "secret_mod.py" not in md
    assert "test_leak" not in md


def test_episode_based_one_shot_recovery_and_prefix_isolation(tmp_path: Path) -> None:
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    t0 = 1_700_000_000.0

    # Episode 1: F -> P on same target => 1-shot recovery
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_a.py", raw_bytes=400, emitted_bytes=40,
        exit_code=1, first_fail_id="tests/test_a.py::test_1", ts=t0
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_a.py", raw_bytes=400, emitted_bytes=40,
        exit_code=0, ts=t0 + 60
    )

    # Episode 2: F -> F -> P on same target => 1 multi-shot episode (NOT 1-shot!)
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_b.py", raw_bytes=400, emitted_bytes=40,
        exit_code=1, first_fail_id="tests/test_b.py::test_2", ts=t0 + 100
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_b.py", raw_bytes=400, emitted_bytes=40,
        exit_code=1, first_fail_id="tests/test_b.py::test_2", ts=t0 + 150
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_b.py", raw_bytes=400, emitted_bytes=40,
        exit_code=0, ts=t0 + 200
    )

    # Episode 3: Full suite F with first_fail_id in test_c.py; parallel W2 PASS in test_d.py
    # must NOT close it; narrowed PASS in tests/test_c.py DOES close it as 1-shot!
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="pytest (all)", raw_bytes=800, emitted_bytes=40,
        exit_code=1, first_fail_id="tests/test_c.py::test_3", ts=t0 + 300
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_d.py", raw_bytes=400, emitted_bytes=40,
        exit_code=0, ts=t0 + 310
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_c.py", raw_bytes=400, emitted_bytes=40,
        exit_code=0, ts=t0 + 340
    )

    # Episode 4: Unresolved trailing failure => open_episodes == 1
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_open.py", raw_bytes=400, emitted_bytes=40,
        exit_code=1, first_fail_id="tests/test_open.py::test_hang", ts=t0 + 400
    )

    m = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 500)
    q = m["quality_guardrail"]
    assert q["resolved_episodes"] == 3
    assert q["one_shot_recoveries"] == 2
    assert q["multi_shot_recoveries"] == 1
    assert q["open_episodes"] == 1
    assert q["one_shot_recovery_pct"] == 66.67


def test_markdown_json_roots_rollup_and_reset(tmp_path: Path) -> None:
    ws_a = tmp_path / "repo_a"
    ws_b = tmp_path / "repo_b"
    ws_a.mkdir()
    ws_b.mkdir()

    prism_gain.log_event(
        ws_a, tool="bb_test", target="tests/test_a.py", raw_bytes=8000, emitted_bytes=80,
        exit_code=0, elapsed_ms=20
    )
    prism_gain.log_event(
        ws_b, tool="bb_test", target="tests/test_b.py", raw_bytes=12000, emitted_bytes=120,
        exit_code=0, elapsed_ms=30
    )

    # --roots rollup + --json
    p_json = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "prism_gain.py"), "--roots", str(ws_a), str(ws_b), "--json"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert p_json.returncode == 0, p_json.stderr
    data = json.loads(p_json.stdout)
    assert data["workspaces_count"] == 2
    assert data["stdout"]["raw_tokens"] == 5000
    assert data["stdout"]["emitted_tokens"] == 50
    assert data["stdout"]["net_saved_tokens"] == 4950
    assert data["stdout"]["compression_pct"] == 99.0

    # --markdown badges, URL escaping, dual runway lines, and privacy
    p_md = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "prism_gain.py"), "--roots", str(ws_a), str(ws_b), "--markdown"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert p_md.returncode == 0, p_md.stderr
    md = p_md.stdout
    assert "img.shields.io/badge/Stdout%20Compression-99.0%25-" in md
    assert "img.shields.io/badge/Hard%20Runway%20Preserved-" in md
    assert "img.shields.io/badge/Deep%20Recall%20Rate-N%2FA-" in md
    assert "| **Hard Measured Runway** |" in md
    assert "| **Estimated Effective Runway** |" in md
    assert "test_a.py" not in md
    assert "test_b.py" not in md

    # --reset requires --yes
    p_refuse = _run_script("prism_gain.py", ws_a, "--reset")
    assert p_refuse.returncode == 2
    p_reset = _run_script("prism_gain.py", ws_a, "--reset", "--yes")
    assert p_reset.returncode == 0
    after = prism_gain.compute_metrics([("a", ws_a / ".blackbox" / "prism_metrics.db")], days=0)
    assert after["total_events"] == 0


def test_end_to_end_bb_show_triggers_deep_recall_via_canonical_id(tmp_path: Path) -> None:
    (tmp_path / "test_e2e.py").write_text(
        "def test_boom():\n    assert 1 == 2, 'bad output'\n", encoding="utf-8"
    )
    p_fail = _run_script("bb_test.py", tmp_path, "test_e2e.py")
    assert p_fail.returncode != 0
    # Query twice using two different substrings for the same test, increasing --max-lines
    p_s1 = _run_script("bb_test.py", tmp_path, "--show", "test_boom", "--max-lines", "5")
    assert p_s1.returncode == 0
    p_s2 = _run_script("bb_test.py", tmp_path, "--show", "test_e2e.py::test_boom", "--max-lines", "25")
    assert p_s2.returncode == 0

    m = prism_gain.compute_metrics([("ws", tmp_path / ".blackbox" / "prism_metrics.db")], days=0)
    assert m["recall_health"]["bb_fail_runs"] == 1
    assert m["recall_health"]["recalls"] == 2
    assert m["recall_health"]["deep_recalls"] == 1
    assert m["recall_health"]["deep_recall_rate_pct"] == 50.0
