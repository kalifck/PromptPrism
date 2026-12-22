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
    schema_sz = min((tmp_path / "core" / "schema.py").stat().st_size, prism_gain.SLICE_CAP_BYTES)
    canary_sz = min((tmp_path / "plugins" / "p01.py").stat().st_size, prism_gain.SLICE_CAP_BYTES)
    assert rows[0][0] == "impact"
    assert rows[0][1] == 11
    assert rows[0][2] > schema_sz + canary_sz * 5  # Full corpus scanned
    assert rows[0][3] == schema_sz + canary_sz  # Collapsed pool capped to 1 canary!
    assert rows[2][0] == "write-map"
    assert rows[2][3] == 0

    metrics = prism_gain.compute_metrics([("ws", db_path)], days=0)
    assert metrics["ast_offload"]["calls"] == 3
    assert metrics["ast_offload"]["write_map_calls"] == 1
    assert metrics["ast_offload"]["dedup_skipped"] == 1
    assert metrics["ast_offload"]["files_deduped"] == 2
    assert metrics["ast_offload"]["deduped_neighborhood_tokens"] == (
        prism_gain.est_tokens(schema_sz) + prism_gain.est_tokens(canary_sz)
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


def test_slice_cap_12kb_and_30min_file_level_session_dedup(tmp_path: Path) -> None:
    (tmp_path / "core").mkdir()
    # 48 KB monolith (> 12 KB slice cap, < 512 KB file cap)
    (tmp_path / "core" / "hub.py").write_text(
        "def shared() -> int:\n    return 1\n" + ("# monolith line padding\n" * 2000),
        encoding="utf-8",
    )
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "a.py").write_text(
        "from core.hub import shared\ndef fa() -> int:\n    return shared()\n",
        encoding="utf-8",
    )
    (tmp_path / "svc" / "b.py").write_text(
        "from core.hub import shared\ndef fb() -> int:\n    return shared()\n",
        encoding="utf-8",
    )

    p1 = _run_script("repo_graph.py", tmp_path, "--impact", "svc/a.py")
    assert p1.returncode == 0
    p2 = _run_script("repo_graph.py", tmp_path, "--impact", "svc/b.py")
    assert p2.returncode == 0

    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    conn = sqlite3.connect(str(db_path))
    try:
        meta_rows = conn.execute(
            "SELECT target, neighborhood_bytes, meta_json FROM events ORDER BY id"
        ).fetchall()
    finally:
        conn.close()

    assert len(meta_rows) == 2
    a_sz = (tmp_path / "svc" / "a.py").stat().st_size
    b_sz = (tmp_path / "svc" / "b.py").stat().st_size
    # Each call credits core/hub.py at most 12,000 bytes (not 48,000)
    assert meta_rows[0][1] == a_sz + 12_000
    assert meta_rows[1][1] == b_sz + 12_000
    # Privacy: meta_json stores path hashes, never raw filenames
    assert "hub.py" not in meta_rows[0][2]
    assert "credited_files" in meta_rows[0][2]

    # At read time, core/hub.py is deduplicated across svc/a.py and svc/b.py within 30 min!
    m = prism_gain.compute_metrics([("ws", db_path)], days=0)
    assert m["ast_offload"]["unique_files_credited"] == 3  # a.py, b.py, hub.py (once!)
    assert m["ast_offload"]["files_deduped"] == 1  # hub.py deduped on second query
    expected_tok = (
        prism_gain.est_tokens(12_000)
        + prism_gain.est_tokens(a_sz)
        + prism_gain.est_tokens(b_sz)
    )
    assert m["ast_offload"]["deduped_neighborhood_tokens"] == expected_tok

    # A query > 30 minutes later starts a fresh session window and credits hub.py again
    hub_meta = json.loads(meta_rows[0][2])
    prism_gain.log_event(
        tmp_path,
        tool="repo_graph",
        mode="impact",
        target="svc/a.py",
        emitted_bytes=100,
        files_scanned=3,
        corpus_bytes=50_000,
        neighborhood_bytes=a_sz + 12_000,
        meta_json=hub_meta,
        ts=float(
            sqlite3.connect(str(db_path)).execute("SELECT MAX(ts) FROM events").fetchone()[0]
        )
        + 1900.0,
    )
    m2 = prism_gain.compute_metrics([("ws", db_path)], days=0)
    assert m2["ast_offload"]["unique_files_credited"] == 5


def test_write_map_and_historical_write_map_excluded_from_runway(tmp_path: Path) -> None:
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    t0 = 1_700_000_000.0
    prism_gain.log_event(
        tmp_path,
        tool="bb_test",
        target="tests/test_x.py",
        raw_bytes=4000,
        emitted_bytes=40,
        exit_code=0,
        ts=t0,
    )
    # Both current "write-map" and historical "write_map" with inflated bytes must be ignored in runway
    prism_gain.log_event(
        tmp_path,
        tool="repo_graph",
        mode="write-map",
        target=".agents/rules/module-map.md",
        emitted_bytes=60,
        files_scanned=50,
        corpus_bytes=400_000,
        neighborhood_bytes=0,
        ts=t0 + 10,
    )
    prism_gain.log_event(
        tmp_path,
        tool="repo_graph",
        mode="write_map",
        target=".agents/rules/module-map.md",
        emitted_bytes=500,
        files_scanned=50,
        corpus_bytes=400_000,
        neighborhood_bytes=999_999,
        ts=t0 + 20,
    )

    m = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 100)
    assert m["ast_offload"]["write_map_calls"] == 2
    assert m["ast_offload"]["corpus_tokens"] == 200_000  # CPU scan stats preserved
    assert m["ast_offload"]["deduped_neighborhood_tokens"] == 0
    assert m["ast_offload"]["digest_emitted_tokens"] == 0
    assert m["ast_offload"]["net_offload_tokens"] == 0
    assert m["runway"]["estimated_effective_tokens"] == m["runway"]["hard_measured_tokens"]


def test_legacy_db_without_meta_json_migrates_cleanly(tmp_path: Path) -> None:
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            tool TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT '',
            target TEXT NOT NULL DEFAULT '',
            raw_bytes INTEGER NOT NULL DEFAULT 0,
            emitted_bytes INTEGER NOT NULL DEFAULT 0,
            exit_code INTEGER,
            elapsed_ms INTEGER NOT NULL DEFAULT 0,
            max_lines INTEGER,
            files_scanned INTEGER,
            corpus_bytes INTEGER,
            neighborhood_bytes INTEGER,
            first_fail_id TEXT NOT NULL DEFAULT ''
        );
        """
    )
    conn.execute(
        "INSERT INTO events (ts, tool, mode, target, emitted_bytes, corpus_bytes, neighborhood_bytes) "
        "VALUES (1700000000.0, 'repo_graph', 'write_map', 'map', 48, 200000, 999999);"
    )
    conn.commit()
    conn.close()

    # Read before migration works and excludes historical write_map
    m_pre = prism_gain.compute_metrics([("ws", db_path)], days=0)
    assert m_pre["ast_offload"]["net_offload_tokens"] == 0

    # Writing a new event auto-migrates meta_json cleanly
    prism_gain.log_event(
        tmp_path,
        tool="repo_graph",
        mode="impact",
        target="a.py",
        emitted_bytes=80,
        corpus_bytes=4000,
        neighborhood_bytes=4000,
        meta_json={"slice_cap_bytes": 12000, "credited_files": [{"h": "abc123", "b": 4000}]},
    )
    m_post = prism_gain.compute_metrics([("ws", db_path)], days=0)
    assert m_post["ast_offload"]["unique_files_credited"] == 1
    assert m_post["ast_offload"]["deduped_neighborhood_tokens"] == 1000


def test_legacy_db_pre_kind_migration_and_zero_data_loss(tmp_path: Path) -> None:
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    t0 = 1_700_000_000.0
    conn = sqlite3.connect(str(db_path))
    # Pre-`kind` schema (has meta_json, lacks kind column)
    conn.execute(
        """
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            tool TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT '',
            target TEXT NOT NULL DEFAULT '',
            raw_bytes INTEGER NOT NULL DEFAULT 0,
            emitted_bytes INTEGER NOT NULL DEFAULT 0,
            exit_code INTEGER,
            elapsed_ms INTEGER NOT NULL DEFAULT 0,
            max_lines INTEGER,
            files_scanned INTEGER,
            corpus_bytes INTEGER,
            neighborhood_bytes INTEGER,
            first_fail_id TEXT NOT NULL DEFAULT '',
            meta_json TEXT NOT NULL DEFAULT ''
        );
        """
    )
    conn.execute(
        "INSERT INTO events (ts, tool, target, raw_bytes, emitted_bytes, exit_code) "
        "VALUES (?, 'bb_test', 'tests/legacy_a.py', 8000, 80, 0);",
        (t0,),
    )
    conn.execute(
        "INSERT INTO events (ts, tool, target, raw_bytes, emitted_bytes, exit_code, first_fail_id) "
        "VALUES (?, 'bb_test', 'tests/legacy_b.py', 4000, 120, 1, 'tests/legacy_b.py::test_x');",
        (t0 + 10,),
    )
    conn.execute(
        "INSERT INTO events (ts, tool, target, raw_bytes, emitted_bytes, max_lines) "
        "VALUES (?, 'bb_recall', 'tests/legacy_b.py::test_x', 2000, 200, 40);",
        (t0 + 20,),
    )
    conn.commit()
    conn.close()

    # 1. Pre-migration read succeeds without mutating DB schema and defaults legacy rows to 'test'
    m_pre = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 100)
    assert m_pre["total_events"] == 3
    assert m_pre["stdout"]["bb_test_runs"] == 2
    assert m_pre["stdout"]["raw_tokens"] == 3000
    assert m_pre["stdout"]["emitted_tokens"] == 100  # 20 + 30 + 50 recall
    assert m_pre["stdout"]["net_saved_tokens"] == 2900
    assert m_pre["stdout"]["avg_emitted_tokens_per_run"] == 50.0
    assert list(m_pre["stdout"]["by_kind"].keys()) == ["test"]
    assert m_pre["stdout"]["kind_groups"]["test"]["runs"] == 2
    assert m_pre["stdout"]["kind_groups"]["test"]["net_saved_tokens"] == 2900
    assert m_pre["stdout"]["kind_groups"]["check_build_diff"]["runs"] == 0

    conn = sqlite3.connect(str(db_path))
    try:
        pre_cols = {row[1] for row in conn.execute("PRAGMA table_info(events);").fetchall()}
        assert "kind" not in pre_cols  # Read path must remain strictly read-only
    finally:
        conn.close()

    # 2. Writing new events auto-migrates `kind` idempotently with zero data loss
    prism_gain.log_event(
        tmp_path,
        tool="bb_test",
        target="mypy scripts",
        raw_bytes=4000,
        emitted_bytes=40,
        exit_code=0,
        kind="typecheck",
        ts=t0 + 30,
    )
    prism_gain.log_event(
        tmp_path,
        tool="bb_test",
        target="ruff check .",
        raw_bytes=2000,
        emitted_bytes=40,
        exit_code=0,
        kind="lint",
        ts=t0 + 40,
    )

    conn = sqlite3.connect(str(db_path))
    try:
        post_cols = {row[1] for row in conn.execute("PRAGMA table_info(events);").fetchall()}
        assert "kind" in post_cols
        rows = conn.execute("SELECT tool, target, kind FROM events ORDER BY id").fetchall()
        assert len(rows) == 5
        assert rows[0] == ("bb_test", "tests/legacy_a.py", "test")
        assert rows[1] == ("bb_test", "tests/legacy_b.py", "test")
        assert rows[2] == ("bb_recall", "tests/legacy_b.py::test_x", "test")
        assert rows[3] == ("bb_test", "mypy scripts", "typecheck")
        assert rows[4] == ("bb_test", "ruff check .", "lint")
        # Also verify empty/NULL kind fallback in _load_events
        conn.execute(
            "INSERT INTO events (ts, tool, target, raw_bytes, emitted_bytes, exit_code, kind) "
            "VALUES (?, 'bb_test', 'tests/empty_kind.py', 400, 40, 0, '');",
            (t0 + 50,),
        )
        conn.commit()
    finally:
        conn.close()

    m_post = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 100)
    assert m_post["total_events"] == 6
    assert m_post["stdout"]["by_kind"]["test"]["runs"] == 3  # 2 legacy + 1 empty-kind fallback
    assert m_post["stdout"]["by_kind"]["typecheck"]["runs"] == 1
    assert m_post["stdout"]["by_kind"]["lint"]["runs"] == 1
    assert m_post["stdout"]["kind_groups"]["check_build_diff"]["runs"] == 2
    assert (
        sum(v["net_saved_tokens"] for v in m_post["stdout"]["by_kind"].values())
        == m_post["runway"]["hard_measured_tokens"]
    )


def test_multi_kind_breakdown_and_diff_guardrail_exclusion(tmp_path: Path) -> None:
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    t0 = 1_700_000_000.0

    # 1. `test` fail -> recall -> pass (1-shot recovery)
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="src/mod.py", raw_bytes=8000, emitted_bytes=80,
        exit_code=1, first_fail_id="src/mod.py::test_fn", kind="test", ts=t0
    )
    prism_gain.log_event(
        tmp_path, tool="bb_recall", target="src/mod.py::test_fn", raw_bytes=1200, emitted_bytes=200,
        max_lines=40, kind="test", ts=t0 + 5
    )
    # 2. `lint` fails on the EXACT SAME target string ("src/mod.py")
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="src/mod.py", raw_bytes=4000, emitted_bytes=80,
        exit_code=1, first_fail_id="src/mod.py:12", kind="lint", ts=t0 + 10
    )
    prism_gain.log_event(
        tmp_path, tool="bb_recall", target="src/mod.py:12", raw_bytes=800, emitted_bytes=120,
        max_lines=20, kind="lint", ts=t0 + 15
    )
    # 3. `test` passes on "src/mod.py" -> resolves `test` episode ONLY, must NOT resolve `lint`!
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="src/mod.py", raw_bytes=8000, emitted_bytes=40,
        exit_code=0, kind="test", ts=t0 + 20
    )
    # 4. `typecheck`, `build`, `cmd` pass
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="mypy src", raw_bytes=6000, emitted_bytes=40,
        exit_code=0, kind="typecheck", ts=t0 + 30
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="npm run build", raw_bytes=10_000, emitted_bytes=60,
        exit_code=0, kind="build", ts=t0 + 40
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="python check.py", raw_bytes=2000, emitted_bytes=40,
        exit_code=0, kind="cmd", ts=t0 + 50
    )
    # 5. `diff` runs (exit_code=1 and exit_code=0) -> counted in stdout/runway, EXCLUDED from quality_guardrail!
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="git diff --exit-code", raw_bytes=12_000, emitted_bytes=60,
        exit_code=1, first_fail_id="diff_changed", kind="diff", ts=t0 + 60
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="git diff --stat", raw_bytes=4000, emitted_bytes=40,
        exit_code=0, kind="diff", ts=t0 + 70
    )

    m = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 200)
    s = m["stdout"]
    q = m["quality_guardrail"]
    w = m["runway"]

    # Total stdout includes ALL 8 bb_test runs (including both diff runs) + both recalls
    assert s["bb_test_runs"] == 8
    assert s["raw_tokens"] == 13_500  # (8000+4000+8000+6000+10000+2000+12000+4000) // 4
    assert s["bb_test_emitted_tokens"] == 110  # 20+20+10+10+15+10+15+10
    assert s["recall_emitted_tokens"] == 80  # 50 (test) + 30 (lint)
    assert s["emitted_tokens"] == 190
    assert s["net_saved_tokens"] == 13_310
    assert s["avg_emitted_tokens_per_run"] == round(190 / 8, 1)  # 23.8
    assert w["hard_measured_tokens"] == 13_310

    # Per-kind attribution: recall subtracted from its matching kind
    by_kind = s["by_kind"]
    assert list(by_kind.keys()) == ["test", "typecheck", "lint", "build", "diff", "cmd"]
    assert by_kind["test"] == {
        "runs": 2,
        "raw_tokens": 4000,
        "emitted_tokens": 80,  # 20 + 10 + 50 recall
        "net_saved_tokens": 3920,
        "compression_pct": 98.0,
    }
    assert by_kind["lint"] == {
        "runs": 1,
        "raw_tokens": 1000,
        "emitted_tokens": 50,  # 20 + 30 recall
        "net_saved_tokens": 950,
        "compression_pct": 95.0,
    }
    assert by_kind["diff"] == {
        "runs": 2,
        "raw_tokens": 4000,
        "emitted_tokens": 25,  # 15 + 10
        "net_saved_tokens": 3975,
        "compression_pct": 99.38,
    }
    assert sum(v["net_saved_tokens"] for v in by_kind.values()) == w["hard_measured_tokens"]

    # Kind groups conservation
    kg = s["kind_groups"]
    assert kg["test"] == by_kind["test"]
    assert kg["check_build_diff"]["runs"] == 6
    assert kg["check_build_diff"]["raw_tokens"] == 9500
    assert kg["check_build_diff"]["emitted_tokens"] == 110
    assert kg["check_build_diff"]["net_saved_tokens"] == 9390
    assert kg["test"]["net_saved_tokens"] + kg["check_build_diff"]["net_saved_tokens"] == w["hard_measured_tokens"]

    # Quality guardrail: excludes the 2 `diff` runs AND isolates `(kind, target)` episodes!
    assert q["total_runs"] == 6  # 8 total - 2 diff
    assert q["pass_runs"] == 4  # test pass + typecheck + build + cmd (diff pass excluded)
    assert q["pass_rate_pct"] == 66.67
    assert q["one_shot_recoveries"] == 1  # test on src/mod.py resolved
    assert q["multi_shot_recoveries"] == 0
    assert q["open_episodes"] == 1  # lint on src/mod.py still open; diff exit_code=1 ignored!

    # Terminal and Markdown renderers include efficiency sub-label & test vs check/build/diff breakdown
    term = prism_gain.render_terminal(m)
    assert "~24 tok/run emitted · 98.6% CLI noise blocked" in term
    assert "test: 2 runs (3,920 tok, 98.0%)" in term
    assert "check/build/diff: 6 runs (9,390 tok, 98.8%)" in term

    md = prism_gain.render_markdown(m)
    assert "img.shields.io/badge/Stdout%20Compression-" in md
    assert "img.shields.io/badge/Hard%20Runway%20Preserved-" in md
    assert "img.shields.io/badge/Deep%20Recall%20Rate-" in md
    assert "| **Hard Measured Runway** |" in md
    assert "~24 tok/run emitted · 98.6% CLI noise blocked" in md
    assert "test: 2 runs (3,920 tok, 98.0%)" in md
    assert "check/build/diff: 6 runs (9,390 tok, 98.8%)" in md
    # Privacy: zero file paths or command targets leaked into Markdown
    assert "src/mod.py" not in md
    assert "mypy" not in md
    assert "git diff" not in md
    # Markdown table rows remain strictly 3 columns (4 pipes each)
    for row in [ln for ln in md.splitlines() if ln.startswith("| **")]:
        assert row.count("|") == 4, f"Broken Markdown table row: {row}"


def test_full_suite_and_space_joined_changed_pass_close_open_episodes(tmp_path: Path) -> None:
    db_path = tmp_path / ".blackbox" / "prism_metrics.db"
    t0 = 1_700_000_000.0

    # Bug 1a regression (live id 60 -> 61 pattern): full-suite FAIL + narrowed FAIL -> full-suite PASS
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="pytest (all)", raw_bytes=1600, emitted_bytes=200,
        exit_code=1, elapsed_ms=1200, first_fail_id="tests/test_bb_test.py::test_slice", kind="test", ts=t0,
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_bb_test.py", raw_bytes=900, emitted_bytes=180,
        exit_code=1, elapsed_ms=400, first_fail_id="tests/test_bb_test.py::test_slice", kind="test", ts=t0 + 25,
    )
    # Concurrent open lint episode must NOT be closed by pytest (all) PASS
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="ruff check .", raw_bytes=600, emitted_bytes=80,
        exit_code=1, elapsed_ms=100, first_fail_id="scripts/a.py:4", kind="lint", ts=t0 + 30,
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="pytest (all)", raw_bytes=960, emitted_bytes=26,
        exit_code=0, elapsed_ms=1500, kind="test", ts=t0 + 55,
    )

    # Bug 1b regression: space-joined --changed FAIL closed by expanded --changed PASS
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_a.py tests/test_b.py", raw_bytes=800, emitted_bytes=150,
        exit_code=1, elapsed_ms=300, first_fail_id="tests/test_b.py::test_edge", kind="test", ts=t0 + 100,
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_a.py tests/test_b.py tests/test_c.py", raw_bytes=900,
        emitted_bytes=26, exit_code=0, elapsed_ms=450, kind="test", ts=t0 + 140,
    )

    m = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 200)
    q = m["quality_guardrail"]
    assert q["resolved_episodes"] == 3  # pytest (all), tests/test_bb_test.py, and space-joined --changed
    assert q["open_episodes"] == 1  # only ruff lint episode remains open
    assert q["continuous_recoveries"] == 3
    assert q["afk_paused_recoveries"] == 0

    # Mode 2 Falsification regressions:
    # (a) Non-test command prefix ("mypy scripts/a.py") must NOT close repo-wide "mypy" failure
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="mypy", raw_bytes=500, emitted_bytes=90,
        exit_code=1, elapsed_ms=200, first_fail_id="scripts/b.py:10", kind="typecheck", ts=t0 + 210,
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="mypy scripts/a.py", raw_bytes=300, emitted_bytes=25,
        exit_code=0, elapsed_ms=120, kind="typecheck", ts=t0 + 220,
    )
    assert prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 225)["quality_guardrail"]["open_episodes"] == 2
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="mypy", raw_bytes=300, emitted_bytes=25,
        exit_code=0, elapsed_ms=180, kind="typecheck", ts=t0 + 230,
    )
    assert prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 235)["quality_guardrail"]["open_episodes"] == 1

    # (b) Filtered `-k` pytest run must NOT falsely close an unrelated test in the same file
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_foo.py", raw_bytes=600, emitted_bytes=90,
        exit_code=1, elapsed_ms=150, first_fail_id="tests/test_foo.py::test_one", kind="test", ts=t0 + 240,
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_foo.py -k test_two", raw_bytes=300, emitted_bytes=25,
        exit_code=0, elapsed_ms=90, kind="test", ts=t0 + 250,
    )
    assert prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 255)["quality_guardrail"]["open_episodes"] == 2

    # (c) Space-joined collection failure (first_fail_id="") IS closed by superset space-joined PASS
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_x.py tests/test_y.py", raw_bytes=500, emitted_bytes=90,
        exit_code=1, elapsed_ms=100, first_fail_id="", kind="test", ts=t0 + 260,
    )
    prism_gain.log_event(
        tmp_path, tool="bb_test", target="tests/test_x.py tests/test_y.py tests/test_foo.py", raw_bytes=600,
        emitted_bytes=25, exit_code=0, elapsed_ms=160, kind="test", ts=t0 + 275,
    )
    # Superset PASS closes BOTH (b) tests/test_foo.py and (c) tests/test_x.py tests/test_y.py; only ruff lint stays open!
    m_final = prism_gain.compute_metrics([("ws", db_path)], days=0, now_ts=t0 + 280)
    assert m_final["quality_guardrail"]["open_episodes"] == 1
    assert m_final["quality_guardrail"]["resolved_episodes"] == 6


def test_afk_guarded_rolling_mttr_quantiles_and_verification_cpu(tmp_path: Path) -> None:
    ws_a = tmp_path / "ws_a"
    ws_b = tmp_path / "ws_b"
    ws_a.mkdir()
    ws_b.mkdir()
    t0 = 1_700_000_000.0

    # Add repo_graph CPU time (250ms) + 2 continuous repairs -> < 3 samples => MTTR None
    prism_gain.log_event(
        ws_a, tool="repo_graph", mode="impact", target="core/a.py", emitted_bytes=120,
        elapsed_ms=250, files_scanned=5, corpus_bytes=10_000, neighborhood_bytes=4000, ts=t0,
    )
    for idx, dur in enumerate((20.0, 40.0)):
        base = t0 + 100 * (idx + 1)
        prism_gain.log_event(
            ws_a, tool="bb_test", target=f"tests/test_{idx}.py", raw_bytes=400, emitted_bytes=40,
            exit_code=1, elapsed_ms=500, first_fail_id=f"tests/test_{idx}.py::test_x", ts=base,
        )
        prism_gain.log_event(
            ws_a, tool="bb_test", target=f"tests/test_{idx}.py", raw_bytes=400, emitted_bytes=25,
            exit_code=0, elapsed_ms=500, ts=base + dur,
        )

    m_under = prism_gain.compute_metrics([("a", ws_a / ".blackbox" / "prism_metrics.db")], days=0, now_ts=t0 + 500)
    assert m_under["quality_guardrail"]["verification_cpu_s"] == 2.25
    assert m_under["quality_guardrail"]["repair_mttr_p50_s"] is None
    assert m_under["quality_guardrail"]["repair_mttr_p80_s"] is None

    # Add an AFK-paused repair (gap 900s > 300s) in ws_a: MUST be excluded (never clamped to 300s!)
    prism_gain.log_event(
        ws_a, tool="bb_test", target="tests/test_afk.py", raw_bytes=400, emitted_bytes=40,
        exit_code=1, elapsed_ms=250, first_fail_id="tests/test_afk.py::test_slow", ts=t0 + 600,
    )
    prism_gain.log_event(
        ws_a, tool="bb_test", target="tests/test_afk.py", raw_bytes=400, emitted_bytes=25,
        exit_code=0, elapsed_ms=250, ts=t0 + 1500,
    )

    # Add 22 more continuous repairs in ws_b (durations 10, 20, ..., 220s); rolling window W=20 keeps last 20 (30..220s)
    for idx in range(1, 23):
        base = t0 + 2000 + idx * 400
        dur = float(idx * 10)
        prism_gain.log_event(
            ws_b, tool="bb_test", target=f"tests/test_w{idx}.py", raw_bytes=400, emitted_bytes=40,
            exit_code=1, elapsed_ms=100, first_fail_id=f"tests/test_w{idx}.py::test_k", ts=base,
        )
        prism_gain.log_event(
            ws_b, tool="bb_test", target=f"tests/test_w{idx}.py", raw_bytes=400, emitted_bytes=25,
            exit_code=0, elapsed_ms=100, ts=base + dur,
        )

    m = prism_gain.compute_metrics(
        [("a", ws_a / ".blackbox" / "prism_metrics.db"), ("b", ws_b / ".blackbox" / "prism_metrics.db")],
        days=0,
        now_ts=t0 + 20_000,
    )
    q = m["quality_guardrail"]
    assert q["continuous_recoveries"] == 24
    assert q["afk_paused_recoveries"] == 1
    # Rolling last 20 continuous repairs are [30, 40, ..., 220] -> Type-7 P50 = 125.0s, P80 = 182.0s
    assert q["repair_mttr_p50_s"] == 125.0
    assert q["repair_mttr_p80_s"] == 182.0

    term = prism_gain.render_terminal(m)
    assert "repair MTTR p50 125.0s / p80 182.0s (1 AFK-paused)" in term
    md = prism_gain.render_markdown(m)
    assert "MTTR p50 `125.0s` / p80 `182.0s` (1 AFK-paused)" in md
    for row in [ln for ln in md.splitlines() if ln.startswith("| **")]:
        assert row.count("|") == 4, f"Broken Markdown table row: {row}"
