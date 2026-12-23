#!/usr/bin/env python3
"""PromptPrism v2 — Native Context ROI & Recall Telemetry (stdlib only).

Clean-room SQLite WAL telemetry ledger stored at `<root>/.blackbox/prism_metrics.db`.
- Append-only single-statement writes (`journal_mode=WAL`, `synchronous=NORMAL`,
  `busy_timeout=300ms`) so parallel workers log safely in < 2ms with zero stdout noise.
- Opt-out via `PRISM_METRICS=0`; silent no-op on any filesystem/DB error during agent runs.
- All sliding-window analytics (10-min AST dedup, 10-min `deep_recall`, 30-min recovery
  episodes) are computed deterministically at read time to prevent `SQLITE_BUSY_SNAPSHOT`.

CLI:
  python scripts/prism_gain.py [--days 7] [--window 500000] [--root <dir>]
  python scripts/prism_gain.py --roots <dir1> <dir2> ...
  python scripts/prism_gain.py --markdown
  python scripts/prism_gain.py --json
  python scripts/prism_gain.py --reset --yes
"""

from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any
from urllib.parse import parse_qs, quote, urlparse
import webbrowser

DEFAULT_DAYS = 7
DEFAULT_WINDOW = 500_000
DEEP_RECALL_WINDOW_S = 600.0  # 10 minutes
AST_DEDUP_WINDOW_S = 600.0  # 10 minutes (legacy target-level fallback)
AST_FILE_SESSION_WINDOW_S = 1800.0  # 30 minutes (file-level path-hash session dedup)
SLICE_CAP_BYTES = 12_000  # ~3,000 tokens per credited file
EPISODE_GAP_S = 1800.0  # 30 minutes
AFK_GAP_S = 300.0  # 5 minutes max inter-event gap for continuous repair MTTR
MTTR_WINDOW = 20
MTTR_MIN_SAMPLES = 3
BUSY_TIMEOUT_MS = 300

WRITE_MAP_MODES = frozenset({"write-map", "write_map"})
IMPACT_LOCK_MODES = frozenset({"impact", "lock-check", "lock_check"})
VALID_KINDS = ("test", "typecheck", "lint", "build", "diff", "cmd", "3d")

OPT_OUT_VALUES = frozenset({"0", "false", "no", "off"})

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS events (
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
        meta_json TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'test'
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);",
    "CREATE INDEX IF NOT EXISTS idx_events_tool_ts ON events(tool, ts);",
)


def _normalize_kind(kind: str | None) -> str:
    if kind is None:
        return "test"
    cleaned = str(kind).strip().lower()
    return cleaned or "test"


def metrics_enabled() -> bool:
    val = os.environ.get("PRISM_METRICS", "1").strip().lower()
    return val not in OPT_OUT_VALUES


def est_tokens(byte_count: int | None) -> int:
    """Estimate tokens via `max(1, bytes // 4)` for positive byte counts, else 0."""
    if not byte_count or byte_count <= 0:
        return 0
    return max(1, int(byte_count) // 4)


def default_db_path(root: Path) -> Path:
    return root.resolve() / ".blackbox" / "prism_metrics.db"


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(db_path),
        timeout=BUSY_TIMEOUT_MS / 1000.0,
        isolation_level=None,
    )
    # Set busy_timeout FIRST so journal_mode=WAL transition waits cleanly under concurrency.
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS};")
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def _ensure_schema_in_tx(conn: sqlite3.Connection) -> None:
    for stmt in SCHEMA_STATEMENTS:
        conn.execute(stmt)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(events);").fetchall()}
    if "meta_json" not in cols:
        conn.execute("ALTER TABLE events ADD COLUMN meta_json TEXT NOT NULL DEFAULT '';")
    if "kind" not in cols:
        conn.execute("ALTER TABLE events ADD COLUMN kind TEXT NOT NULL DEFAULT 'test';")


def log_event(
    root: Path,
    *,
    tool: str,
    mode: str = "",
    target: str = "",
    raw_bytes: int = 0,
    emitted_bytes: int = 0,
    exit_code: int | None = None,
    elapsed_ms: int = 0,
    max_lines: int | None = None,
    files_scanned: int | None = None,
    corpus_bytes: int | None = None,
    neighborhood_bytes: int | None = None,
    first_fail_id: str = "",
    meta_json: str | dict[str, Any] | None = None,
    kind: str = "test",
    ts: float | None = None,
    db_path: Path | None = None,
) -> None:
    """Append a single telemetry event to SQLite WAL. Strictly silent no-op on failure."""
    if not metrics_enabled():
        return
    try:
        path = db_path.resolve() if db_path is not None else default_db_path(root)
        now = float(time.time() if ts is None else ts)
        if meta_json is None:
            meta_str = ""
        elif isinstance(meta_json, str):
            meta_str = meta_json
        else:
            meta_str = json.dumps(meta_json, separators=(",", ":"), sort_keys=True)
        kind_str = _normalize_kind(kind)
        params = (
            now,
            str(tool),
            str(mode),
            str(target),
            int(raw_bytes),
            int(emitted_bytes),
            None if exit_code is None else int(exit_code),
            int(elapsed_ms),
            None if max_lines is None else int(max_lines),
            None if files_scanned is None else int(files_scanned),
            None if corpus_bytes is None else int(corpus_bytes),
            None if neighborhood_bytes is None else int(neighborhood_bytes),
            str(first_fail_id),
            meta_str,
            kind_str,
        )
        for attempt in range(3):
            conn: sqlite3.Connection | None = None
            try:
                conn = _connect(path)
                conn.execute("BEGIN IMMEDIATE;")
                _ensure_schema_in_tx(conn)
                conn.execute(
                    """
                    INSERT INTO events (
                        ts, tool, mode, target, raw_bytes, emitted_bytes,
                        exit_code, elapsed_ms, max_lines, files_scanned,
                        corpus_bytes, neighborhood_bytes, first_fail_id, meta_json, kind
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    params,
                )
                conn.execute("COMMIT;")
                return
            except sqlite3.OperationalError:
                if conn is not None:
                    try:
                        conn.execute("ROLLBACK;")
                    except Exception:
                        pass
                if attempt < 2:
                    time.sleep(0.01 * (attempt + 1))
                    continue
                return
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
    except Exception:
        return


@dataclass
class _EventRow:
    workspace: str
    id: int
    ts: float
    tool: str
    mode: str
    target: str
    raw_bytes: int
    emitted_bytes: int
    exit_code: int | None
    elapsed_ms: int
    max_lines: int | None
    files_scanned: int | None
    corpus_bytes: int | None
    neighborhood_bytes: int | None
    first_fail_id: str
    meta_json: str = ""
    kind: str = "test"


@dataclass
class _OpenEpisode:
    kind: str
    target: str
    fail_count: int
    first_fail_id: str
    first_fail_ts: float
    last_ts: float


def _load_events(db_paths: list[tuple[str, Path]], since_ts: float | None) -> list[_EventRow]:
    rows: list[_EventRow] = []
    for ws_key, path in db_paths:
        if not path.is_file():
            continue
        conn = sqlite3.connect(str(path), timeout=BUSY_TIMEOUT_MS / 1000.0)
        try:
            conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS};")
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events';"
            ).fetchone()
            if not exists:
                continue
            cols = {row[1] for row in conn.execute("PRAGMA table_info(events);").fetchall()}
            meta_expr = "meta_json" if "meta_json" in cols else "''"
            kind_expr = "kind" if "kind" in cols else "'test'"
            if since_ts is not None:
                cur = conn.execute(
                    f"""
                    SELECT id, ts, tool, mode, target, raw_bytes, emitted_bytes,
                           exit_code, elapsed_ms, max_lines, files_scanned,
                           corpus_bytes, neighborhood_bytes, first_fail_id, {meta_expr}, {kind_expr}
                    FROM events
                    WHERE ts >= ?
                    ORDER BY ts ASC, id ASC;
                    """,
                    (since_ts,),
                )
            else:
                cur = conn.execute(
                    f"""
                    SELECT id, ts, tool, mode, target, raw_bytes, emitted_bytes,
                           exit_code, elapsed_ms, max_lines, files_scanned,
                           corpus_bytes, neighborhood_bytes, first_fail_id, {meta_expr}, {kind_expr}
                    FROM events
                    ORDER BY ts ASC, id ASC;
                    """
                )
            for rec in cur.fetchall():
                rows.append(
                    _EventRow(
                        workspace=ws_key,
                        id=int(rec[0]),
                        ts=float(rec[1]),
                        tool=str(rec[2]),
                        mode=str(rec[3] or ""),
                        target=str(rec[4] or ""),
                        raw_bytes=int(rec[5] or 0),
                        emitted_bytes=int(rec[6] or 0),
                        exit_code=None if rec[7] is None else int(rec[7]),
                        elapsed_ms=int(rec[8] or 0),
                        max_lines=None if rec[9] is None else int(rec[9]),
                        files_scanned=None if rec[10] is None else int(rec[10]),
                        corpus_bytes=None if rec[11] is None else int(rec[11]),
                        neighborhood_bytes=None if rec[12] is None else int(rec[12]),
                        first_fail_id=str(rec[13] or ""),
                        meta_json=str(rec[14] or ""),
                        kind=_normalize_kind(rec[15]),
                    )
                )
        finally:
            conn.close()
    rows.sort(key=lambda r: (r.ts, r.workspace, r.id))
    return rows


def _norm_target(raw: str) -> str:
    t = raw.strip().replace("\\", "/")
    return t[2:] if t.startswith("./") else t


def _quantile(vals: list[float], q: float) -> float | None:
    if len(vals) < MTTR_MIN_SAMPLES:
        return None
    idx = q * (len(vals) - 1)
    lo = int(idx)
    return round(vals[lo] * (1.0 - (idx - lo)) + vals[min(lo + 1, len(vals) - 1)] * (idx - lo), 1)


def _matches_fail_prefix(pass_target: str, fail_id: str) -> bool:
    """Return True when a narrowed pytest PASS target matches an open episode's first_fail_id."""
    if not pass_target or not fail_id:
        return False
    pt = pass_target.strip().replace("\\", "/")
    if pt.startswith("./"):
        pt = pt[2:]
    if pt in ("pytest (all)", ".", "*"):
        return False
    fi = fail_id.strip().replace("\\", "/")
    if fi.startswith("./"):
        fi = fi[2:]
    if fi == pt:
        return True
    if fi.startswith(pt + "::"):
        return True
    if fi.startswith(pt.rstrip("/") + "/"):
        return True
    return False


def _build_kind_bucket(runs: int, raw_tokens: int, emitted_tokens: int) -> dict[str, Any]:
    net_saved = raw_tokens - emitted_tokens
    comp_pct = None if raw_tokens == 0 else round((net_saved / raw_tokens) * 100.0, 2)
    return {
        "runs": runs,
        "raw_tokens": raw_tokens,
        "emitted_tokens": emitted_tokens,
        "net_saved_tokens": net_saved,
        "compression_pct": comp_pct,
    }


def compute_metrics(
    db_paths: list[tuple[str, Path]],
    *,
    days: int = DEFAULT_DAYS,
    window: int = DEFAULT_WINDOW,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Compute all PromptPrism v2 ROI, AST offload, recall, recovery, and runway metrics."""
    now = float(time.time() if now_ts is None else now_ts)
    since_ts = None if days <= 0 else (now - days * 86400.0)
    events = _load_events(db_paths, since_ts)

    bb_tests = [e for e in events if e.tool == "bb_test"]
    bb_recalls = [e for e in events if e.tool == "bb_recall"]
    repo_graphs = [e for e in events if e.tool == "repo_graph"]

    # Count only observed packet output. No assumptions about provider billing,
    # implicit cache hits, hidden prompts, or assistants launched by other tools.
    packets = [e for e in events if e.tool == "context"]
    seen_packets: set[tuple[str, str]] = set()
    repeated_bytes = 0
    for event in packets:
        key = (event.workspace, event.target)
        if key in seen_packets:
            repeated_bytes += event.emitted_bytes
        seen_packets.add(key)
    context_usage = {
        "packets": len(packets),
        "emitted_bytes": sum(e.emitted_bytes for e in packets),
        "repeated_packets": len(packets) - len(seen_packets),
        "repeated_bytes": repeated_bytes,
        "reported_helpers": sum(1 for e in events if e.tool == "helper" and e.mode == "reported"),
        "verification_ms": sum(e.elapsed_ms for e in bb_tests),
    }

    # --- (a) Stdout Compression (Exact Net Accounting across ALL bb_test kinds) ---
    bb_total_runs = len(bb_tests)
    bb_raw_bytes = sum(e.raw_bytes for e in bb_tests)
    bb_emitted_bytes = sum(e.emitted_bytes for e in bb_tests)
    recall_emitted_bytes = sum(e.emitted_bytes for e in bb_recalls)
    recall_raw_fail_bytes = sum(e.raw_bytes for e in bb_recalls)

    bb_raw_tokens = sum(est_tokens(e.raw_bytes) for e in bb_tests)
    bb_emitted_tokens = sum(est_tokens(e.emitted_bytes) for e in bb_tests)
    recall_emitted_tokens = sum(est_tokens(e.emitted_bytes) for e in bb_recalls)
    recall_raw_fail_tokens = sum(est_tokens(e.raw_bytes) for e in bb_recalls)

    total_stdout_emitted_tokens = bb_emitted_tokens + recall_emitted_tokens
    hard_net_saved_tokens = bb_raw_tokens - total_stdout_emitted_tokens  # Unclamped
    stdout_compression_pct = (
        None if bb_raw_tokens == 0 else (hard_net_saved_tokens / bb_raw_tokens) * 100.0
    )
    avg_emitted_tokens_per_run = (
        None if bb_total_runs == 0 else round(total_stdout_emitted_tokens / bb_total_runs, 1)
    )

    # Per-kind and grouped physical ground-truth accounting (including matching bb_recall spend)
    kind_acc: dict[str, list[int]] = {}  # kind -> [runs, raw_tokens, emitted_tokens]
    for e in bb_tests:
        k = _normalize_kind(e.kind)
        slot = kind_acc.setdefault(k, [0, 0, 0])
        slot[0] += 1
        slot[1] += est_tokens(e.raw_bytes)
        slot[2] += est_tokens(e.emitted_bytes)
    for e in bb_recalls:
        k = _normalize_kind(e.kind)
        slot = kind_acc.setdefault(k, [0, 0, 0])
        slot[2] += est_tokens(e.emitted_bytes)

    ordered_kinds = [k for k in VALID_KINDS if k in kind_acc] + sorted(
        k for k in kind_acc if k not in VALID_KINDS
    )
    by_kind = {
        k: _build_kind_bucket(kind_acc[k][0], kind_acc[k][1], kind_acc[k][2])
        for k in ordered_kinds
    }

    test_grp = [0, 0, 0]
    other_grp = [0, 0, 0]
    for k, (runs_k, raw_k, emit_k) in kind_acc.items():
        grp = test_grp if k in ("", "test") else other_grp
        grp[0] += runs_k
        grp[1] += raw_k
        grp[2] += emit_k
    kind_groups = {
        "test": _build_kind_bucket(test_grp[0], test_grp[1], test_grp[2]),
        "check_build_diff": _build_kind_bucket(other_grp[0], other_grp[1], other_grp[2]),
    }

    # --- (b) AST Offload Dividend (slice-capped, 30-min file-level dedup, write-map excluded) ---
    ast_calls = len(repo_graphs)
    ast_files_scanned_total = sum(e.files_scanned or 0 for e in repo_graphs)
    ast_corpus_tokens = sum(est_tokens(e.corpus_bytes) for e in repo_graphs)
    ast_emitted_tokens = 0
    write_map_calls = 0

    last_file_ts: dict[tuple[str, str], float] = {}
    last_legacy_ts: dict[tuple[str, str, str], float] = {}
    ast_deduped_neighborhood_tokens = 0
    ast_dedup_skipped = 0
    ast_unique_files_credited = 0
    ast_files_deduped = 0

    for e in repo_graphs:
        if e.mode in WRITE_MAP_MODES:
            # Rule-generation build step: keep corpus_bytes for CPU stats only; 0 runway impact.
            write_map_calls += 1
            continue
        if e.mode not in IMPACT_LOCK_MODES:
            continue

        ast_emitted_tokens += est_tokens(e.emitted_bytes)
        credited_list: list[Any] | None = None
        if e.meta_json:
            try:
                parsed_meta = json.loads(e.meta_json)
                if isinstance(parsed_meta, dict) and isinstance(
                    parsed_meta.get("credited_files"), list
                ):
                    credited_list = parsed_meta["credited_files"]
            except Exception:
                credited_list = None

        if credited_list is not None:
            new_this_call = 0
            for item in credited_list:
                if isinstance(item, dict):
                    f_hash = str(item.get("h") or item.get("path") or "")
                    f_bytes = min(int(item.get("b", SLICE_CAP_BYTES) or 0), SLICE_CAP_BYTES)
                else:
                    f_hash = str(item)
                    f_bytes = SLICE_CAP_BYTES
                if not f_hash:
                    continue
                fkey = (e.workspace, f_hash)
                prev_f = last_file_ts.get(fkey)
                if prev_f is not None and 0.0 <= (e.ts - prev_f) <= AST_FILE_SESSION_WINDOW_S:
                    ast_files_deduped += 1
                else:
                    ast_deduped_neighborhood_tokens += est_tokens(f_bytes)
                    last_file_ts[fkey] = e.ts
                    ast_unique_files_credited += 1
                    new_this_call += 1
            if len(credited_list) > 0 and new_this_call == 0:
                ast_dedup_skipped += 1
        else:
            # Legacy rows without per-file hashes: 10-min target dedup with conservative slice cap.
            key = (e.workspace, e.mode, e.target)
            prev = last_legacy_ts.get(key)
            if prev is not None and 0.0 <= (e.ts - prev) <= AST_DEDUP_WINDOW_S:
                ast_dedup_skipped += 1
            else:
                capped_legacy = min(int(e.neighborhood_bytes or 0), SLICE_CAP_BYTES)
                ast_deduped_neighborhood_tokens += est_tokens(capped_legacy)
                last_legacy_ts[key] = e.ts

    ast_net_offload_tokens = ast_deduped_neighborhood_tokens - ast_emitted_tokens

    # --- (c) Recall Health (read-time 10-min deep_recall detection) ---
    bb_fail_runs = sum(1 for e in bb_tests if e.exit_code is not None and e.exit_code != 0)
    recall_count = len(bb_recalls)
    deep_recall_count = 0
    recall_history: dict[tuple[str, str], list[tuple[float, int]]] = defaultdict(list)

    for e in bb_recalls:
        key = (e.workspace, e.target)
        cur_max = e.max_lines or 0
        prior = recall_history[key]
        is_deep = any(
            0.0 <= (e.ts - prev_ts) <= DEEP_RECALL_WINDOW_S and cur_max > prev_max
            for prev_ts, prev_max in prior
        )
        if is_deep:
            deep_recall_count += 1
        prior.append((e.ts, cur_max))

    recall_per_fail_pct = (
        None if bb_fail_runs == 0 else (recall_count / bb_fail_runs) * 100.0
    )
    deep_recall_rate_pct = (
        None if recall_count == 0 else (deep_recall_count / recall_count) * 100.0
    )
    slice_ratio_pct = (
        None
        if recall_raw_fail_tokens == 0
        else (recall_emitted_tokens / recall_raw_fail_tokens) * 100.0
    )

    # --- (d) Quality Guardrail (Pass Rate, Episode Recovery & Clock-Poison-Proof Timing) ---
    # Exclude `kind == "diff"` (inspection diffs are not pass/fail verification gates).
    verification_cpu_s = round(sum(max(0, e.elapsed_ms) for e in events if e.tool in ("bb_test", "repo_graph")) / 1000.0, 2)
    ws_ts: dict[str, list[float]] = defaultdict(list)
    for ev in events:
        ws_ts[ev.workspace].append(ev.ts)

    qg_tests = [e for e in bb_tests if _normalize_kind(e.kind) != "diff"]
    qg_total_runs = len(qg_tests)
    qg_pass_runs = sum(1 for e in qg_tests if e.exit_code == 0)
    pass_rate_pct = None if qg_total_runs == 0 else (qg_pass_runs / qg_total_runs) * 100.0

    open_by_ws: dict[str, dict[tuple[str, str], _OpenEpisode]] = defaultdict(dict)
    one_shot_recoveries = multi_shot_recoveries = open_episodes = afk_paused_recoveries = 0
    continuous_repairs: list[tuple[float, float]] = []

    def _expire_stale(ws: str, cur_ts: float) -> None:
        nonlocal open_episodes
        active = open_by_ws[ws]
        stale_keys = [
            k for k, ep in active.items() if (cur_ts - ep.last_ts) > EPISODE_GAP_S
        ]
        for k in stale_keys:
            active.pop(k, None)
            open_episodes += 1

    for e in qg_tests:
        if e.exit_code is None:
            continue
        ws = e.workspace
        _expire_stale(ws, e.ts)
        active = open_by_ws[ws]
        e_kind = _normalize_kind(e.kind)
        ep_key = (e_kind, e.target)

        if e.exit_code != 0:
            if ep_key in active:
                ep = active[ep_key]
                ep.fail_count += 1
                ep.last_ts = e.ts
                if e.first_fail_id:
                    ep.first_fail_id = e.first_fail_id
            else:
                active[ep_key] = _OpenEpisode(e_kind, e.target, 1, e.first_fail_id, e.ts, e.ts)
        else:
            norm_t = _norm_target(e.target)
            raw_parts = e.target.split()
            is_filtered = any(p in ("-k", "-m") or p.startswith(("-k=", "-m=")) for p in raw_parts)
            is_ws_all = e_kind == "test" and not is_filtered and norm_t in ("pytest (all)", ".", "*")
            if e_kind == "test":
                toks = [] if (is_filtered or is_ws_all) else [_norm_target(t) for t in raw_parts if not t.startswith("-")]
            else:
                toks = [norm_t] if norm_t else []
            resolved_keys: list[tuple[str, str]] = [ep_key] if ep_key in active else []
            for k, ep in list(active.items()):
                if k in resolved_keys or ep.kind != e_kind:
                    continue
                ep_t = _norm_target(ep.target)
                ep_parts = ep.target.split()
                ep_filt = any(p in ("-k", "-m") or p.startswith(("-k=", "-m=")) for p in ep_parts)
                ep_toks = (
                    [_norm_target(t) for t in ep_parts if not t.startswith("-")]
                    if (ep.kind == "test" and not ep_filt and ep_t not in ("pytest (all)", ".", "*"))
                    else []
                )
                if (
                    is_ws_all
                    or any(tok == ep_t or _matches_fail_prefix(tok, ep.first_fail_id) or _matches_fail_prefix(tok, ep_t) for tok in toks)
                    or (bool(ep_toks) and bool(toks) and all(any(tok == et or _matches_fail_prefix(tok, et) for tok in toks) for et in ep_toks))
                ):
                    resolved_keys.append(k)
            ts_list = ws_ts[ws]
            for k in resolved_keys:
                ep = active.pop(k)
                if ep.fail_count == 1:
                    one_shot_recoveries += 1
                else:
                    multi_shot_recoveries += 1
                seq = ts_list[bisect_left(ts_list, ep.first_fail_ts) : bisect_right(ts_list, e.ts)]
                max_gap = max((seq[i] - seq[i - 1] for i in range(1, len(seq))), default=0.0)
                if max_gap <= AFK_GAP_S:
                    continuous_repairs.append((e.ts, max(0.0, e.ts - ep.first_fail_ts)))
                else:
                    afk_paused_recoveries += 1

    # Remaining active episodes at end of time window stay open/unresolved
    for active in open_by_ws.values():
        open_episodes += len(active)

    resolved_episodes = one_shot_recoveries + multi_shot_recoveries
    one_shot_recovery_pct = (
        None if resolved_episodes == 0 else (one_shot_recoveries / resolved_episodes) * 100.0
    )
    continuous_repairs.sort(key=lambda item: item[0])
    recent_mttr = sorted(d for _, d in continuous_repairs[-MTTR_WINDOW:])

    # --- (e) Dual 500k Window Runway ---
    ref_window = max(1, int(window))
    hard_runway_pct = (hard_net_saved_tokens / ref_window) * 100.0
    effective_net_saved_tokens = hard_net_saved_tokens + ast_net_offload_tokens
    effective_runway_pct = (effective_net_saved_tokens / ref_window) * 100.0

    return {
        "days": days,
        "window_tokens": ref_window,
        "workspaces_count": len(db_paths),
        "total_events": len(events),
        "context_usage": context_usage,
        "stdout": {
            "bb_test_runs": bb_total_runs,
            "raw_bytes": bb_raw_bytes,
            "emitted_bytes": bb_emitted_bytes,
            "recall_emitted_bytes": recall_emitted_bytes,
            "raw_tokens": bb_raw_tokens,
            "emitted_tokens": total_stdout_emitted_tokens,
            "bb_test_emitted_tokens": bb_emitted_tokens,
            "recall_emitted_tokens": recall_emitted_tokens,
            "net_saved_tokens": hard_net_saved_tokens,
            "compression_pct": None
            if stdout_compression_pct is None
            else round(stdout_compression_pct, 2),
            "avg_emitted_tokens_per_run": avg_emitted_tokens_per_run,
            "by_kind": by_kind,
            "kind_groups": kind_groups,
        },
        "ast_offload": {
            "calls": ast_calls,
            "write_map_calls": write_map_calls,
            "files_scanned": ast_files_scanned_total,
            "corpus_tokens": ast_corpus_tokens,
            "deduped_neighborhood_tokens": ast_deduped_neighborhood_tokens,
            "unique_files_credited": ast_unique_files_credited,
            "files_deduped": ast_files_deduped,
            "dedup_skipped": ast_dedup_skipped,
            "digest_emitted_tokens": ast_emitted_tokens,
            "net_offload_tokens": ast_net_offload_tokens,
        },
        "recall_health": {
            "bb_fail_runs": bb_fail_runs,
            "recalls": recall_count,
            "deep_recalls": deep_recall_count,
            "recall_per_fail_pct": None
            if recall_per_fail_pct is None
            else round(recall_per_fail_pct, 2),
            "deep_recall_rate_pct": None
            if deep_recall_rate_pct is None
            else round(deep_recall_rate_pct, 2),
            "raw_fail_bytes": recall_raw_fail_bytes,
            "raw_fail_tokens": recall_raw_fail_tokens,
            "slice_emitted_tokens": recall_emitted_tokens,
            "avg_slice_ratio_pct": None
            if slice_ratio_pct is None
            else round(slice_ratio_pct, 2),
        },
        "quality_guardrail": {
            "pass_runs": qg_pass_runs,
            "total_runs": qg_total_runs,
            "pass_rate_pct": None if pass_rate_pct is None else round(pass_rate_pct, 2),
            "resolved_episodes": resolved_episodes,
            "one_shot_recoveries": one_shot_recoveries,
            "multi_shot_recoveries": multi_shot_recoveries,
            "open_episodes": open_episodes,
            "one_shot_recovery_pct": None
            if one_shot_recovery_pct is None
            else round(one_shot_recovery_pct, 2),
            "verification_cpu_s": verification_cpu_s,
            "continuous_recoveries": len(continuous_repairs),
            "afk_paused_recoveries": afk_paused_recoveries,
            "repair_mttr_p50_s": _quantile(recent_mttr, 0.50),
            "repair_mttr_p80_s": _quantile(recent_mttr, 0.80),
        },
        "runway": {
            "window_tokens": ref_window,
            "hard_measured_tokens": hard_net_saved_tokens,
            "hard_measured_pct": round(hard_runway_pct, 2),
            "estimated_effective_tokens": effective_net_saved_tokens,
            "estimated_effective_pct": round(effective_runway_pct, 2),
        },
    }


def _fmt_pct(val: float | None) -> str:
    return "N/A" if val is None else f"{val:.1f}%"


def _fmt_int(val: int) -> str:
    return f"{val:,}"


def _fmt_efficiency_label(stdout_metrics: dict[str, Any]) -> str:
    avg = stdout_metrics.get("avg_emitted_tokens_per_run")
    comp = stdout_metrics.get("compression_pct")
    if avg is None:
        avg_str = "N/A"
    else:
        avg_f = float(avg)
        avg_str = (
            f"~{int(round(avg_f)):,}"
            if (avg_f >= 10.0 or avg_f.is_integer())
            else f"~{avg_f:.1f}"
        )
    return f"{avg_str} tok/run emitted · {_fmt_pct(comp)} CLI noise blocked"


def _fmt_kind_groups(stdout_metrics: dict[str, Any], *, sep: str = " | ") -> str:
    groups = stdout_metrics.get("kind_groups") or {}
    t = groups.get("test") or {}
    c = groups.get("check_build_diff") or {}
    t_runs = int(t.get("runs", 0))
    c_runs = int(c.get("runs", 0))
    t_saved = int(t.get("net_saved_tokens", 0))
    c_saved = int(c.get("net_saved_tokens", 0))
    return (
        f"test: {t_runs} run{'s' if t_runs != 1 else ''} "
        f"({_fmt_int(t_saved)} tok, {_fmt_pct(t.get('compression_pct'))})"
        f"{sep}"
        f"check/build/diff: {c_runs} run{'s' if c_runs != 1 else ''} "
        f"({_fmt_int(c_saved)} tok, {_fmt_pct(c.get('compression_pct'))})"
    )


def _shields_escape(text: str) -> str:
    """Escape a Shields.io static badge segment (`-` -> `--`, `_` -> `__`, URL-encode)."""
    escaped = text.replace("-", "--").replace("_", "__")
    return quote(escaped, safe="")


def _shields_badge(label: str, message: str, color: str) -> str:
    l_enc = _shields_escape(label)
    m_enc = _shields_escape(message)
    url = f"https://img.shields.io/badge/{l_enc}-{m_enc}-{color}?style=flat-square"
    return f"![{label}: {message}]({url})"


def render_terminal(metrics: dict[str, Any]) -> str:
    s = metrics["stdout"]
    a = metrics["ast_offload"]
    r = metrics["recall_health"]
    q = metrics["quality_guardrail"]
    w = metrics["runway"]

    span = "all-time" if metrics["days"] <= 0 else f"last {metrics['days']}d"
    ws_tag = (
        f" | {metrics['workspaces_count']} workspaces"
        if metrics["workspaces_count"] > 1
        else ""
    )

    usage = metrics["context_usage"]
    ev_lbl = "event" if metrics["total_events"] == 1 else "events"
    eff_lbl = _fmt_efficiency_label(s)
    kind_lbl = _fmt_kind_groups(s, sep=" | ")
    lines = [
        f"PromptPrism Context ROI Scorecard ({span} | {metrics['total_events']} {ev_lbl}{ws_tag})",
        "-" * 74,
        (
            f"a) Stdout Compression : raw {_fmt_int(s['raw_tokens'])} tok -> "
            f"emitted {_fmt_int(s['emitted_tokens'])} tok "
            f"(net {_fmt_int(s['net_saved_tokens'])} saved | {_fmt_pct(s['compression_pct'])})"
        ),
        f"   CLI Efficiency     : {eff_lbl}",
        f"   Context packets    : {usage['packets']} ({usage['emitted_bytes']} bytes, "
        f"{usage['repeated_packets']} repeats) | helpers reported: {usage['reported_helpers']} "
        f"| verification: {usage['verification_ms']} ms",
        f"   Kind Breakdown     : {kind_lbl}",
        (
            f"b) AST Offload        : corpus {_fmt_int(a['corpus_tokens'])} tok off-context "
            f"({a['calls']} calls, {a['files_deduped']} file-hits deduped) | "
            f"slice-capped 1-hop {_fmt_int(a['deduped_neighborhood_tokens'])} tok -> "
            f"digest {_fmt_int(a['digest_emitted_tokens'])} tok"
        ),
        (
            f"c) Recall Health      : {r['bb_fail_runs']} fails | {r['recalls']} --show recalls "
            f"({_fmt_pct(r['recall_per_fail_pct'])}) | "
            f"deep_recall {r['deep_recalls']} ({_fmt_pct(r['deep_recall_rate_pct'])}) | "
            f"slice ratio {_fmt_pct(r['avg_slice_ratio_pct'])}"
        ),
        (
            f"d) Quality Guardrail  : pass {q['pass_runs']}/{q['total_runs']} "
            f"({_fmt_pct(q['pass_rate_pct'])}) | "
            f"1-shot recovery {q['one_shot_recoveries']}/{q['resolved_episodes']} "
            f"({_fmt_pct(q['one_shot_recovery_pct'])}) | open episodes: {q['open_episodes']}"
        ),
        (
            f"   Verify & MTTR      : verify CPU {q['verification_cpu_s']:.1f}s | "
            + (f"repair MTTR p50 {q['repair_mttr_p50_s']:.1f}s / p80 {q['repair_mttr_p80_s']:.1f}s" if q["repair_mttr_p50_s"] is not None else "repair MTTR N/A (<3 continuous)")
            + (f" ({q['afk_paused_recoveries']} AFK-paused)" if q["afk_paused_recoveries"] else "")
        ),
        (
            f"e) {_fmt_int(w['window_tokens'])} Runway     : "
            f"Hard Measured {_fmt_int(w['hard_measured_tokens'])} tok ({w['hard_measured_pct']:.2f}%) | "
            f"Est. Effective {_fmt_int(w['estimated_effective_tokens'])} tok ({w['estimated_effective_pct']:.2f}%)"
        ),
    ]
    return "\n".join(lines)


def render_markdown(metrics: dict[str, Any]) -> str:
    """Render aggregate-only Markdown benchmark table + 3 Shields.io badges (no file paths)."""
    s = metrics["stdout"]
    a = metrics["ast_offload"]
    r = metrics["recall_health"]
    q = metrics["quality_guardrail"]
    w = metrics["runway"]

    comp = s["compression_pct"]
    if comp is None:
        comp_msg, comp_color = "N/A", "lightgrey"
    elif comp >= 85.0:
        comp_msg, comp_color = f"{comp:.1f}%", "10b981"
    elif comp >= 50.0:
        comp_msg, comp_color = f"{comp:.1f}%", "f59e0b"
    else:
        comp_msg, comp_color = f"{comp:.1f}%", "ef4444"

    if s["bb_test_runs"] == 0 and r["recalls"] == 0:
        runway_msg, runway_color = "N/A", "lightgrey"
    else:
        hp = w["hard_measured_pct"]
        runway_msg = f"{hp:.2f}%" if abs(hp) < 1.0 else f"{hp:.1f}%"
        runway_color = "38bdf8" if w["hard_measured_tokens"] >= 0 else "ef4444"

    dr = r["deep_recall_rate_pct"]
    if dr is None:
        dr_msg, dr_color = "N/A", "lightgrey"
    elif dr <= 15.0:
        dr_msg, dr_color = f"{dr:.1f}%", "10b981"
    elif dr <= 35.0:
        dr_msg, dr_color = f"{dr:.1f}%", "f59e0b"
    else:
        dr_msg, dr_color = f"{dr:.1f}%", "ef4444"

    badges = " ".join(
        [
            _shields_badge("Stdout Compression", comp_msg, comp_color),
            _shields_badge("Hard Runway Preserved", runway_msg, runway_color),
            _shields_badge("Deep Recall Rate", dr_msg, dr_color),
        ]
    )

    span = "all-time" if metrics["days"] <= 0 else f"last {metrics['days']}d"
    usage = metrics["context_usage"]
    ev_lbl = "event" if metrics["total_events"] == 1 else "events"
    eff_lbl = _fmt_efficiency_label(s)
    kind_md = _fmt_kind_groups(s, sep=" · ")
    lines = [
        badges,
        "",
        "| Metric | Value | Detail |",
        "|---|---|---|",
        f"| **Context packets** | {usage['packets']} | {usage['emitted_bytes']} bytes, "
        f"{usage['repeated_packets']} repeats, {usage['reported_helpers']} helpers reported |",
        (
            f"| **Stdout Compression** | `{_fmt_pct(comp)}` | "
            f"`{_fmt_int(s['raw_tokens'])}` raw → `{_fmt_int(s['emitted_tokens'])}` emitted "
            f"(`{_fmt_int(s['net_saved_tokens'])}` net tokens saved · {eff_lbl}) |"
        ),
        (
            f"| **AST Offload Dividend** | `{_fmt_int(a['net_offload_tokens'])}` net tok | "
            f"`{_fmt_int(a['corpus_tokens'])}` corpus off-context; "
            f"`{_fmt_int(a['deduped_neighborhood_tokens'])}` deduped 1-hop ({a['unique_files_credited']} files, {a['files_deduped']} deduped) → "
            f"`{_fmt_int(a['digest_emitted_tokens'])}` digest ({a['calls']} calls) |"
        ),
        (
            f"| **Recall Health** | `{_fmt_pct(dr)}` deep recall | "
            f"`{r['recalls']}` `--show` recalls / `{r['bb_fail_runs']}` fails "
            f"(`{r['deep_recalls']}` deep; avg slice `{_fmt_pct(r['avg_slice_ratio_pct'])}`) |"
        ),
        (
            f"| **Quality Guardrail** | `{_fmt_pct(q['pass_rate_pct'])}` pass | "
            f"1-shot recovery `{q['one_shot_recoveries']}/{q['resolved_episodes']}` (`{_fmt_pct(q['one_shot_recovery_pct'])}`); open episodes: `{q['open_episodes']}` · verify CPU `{q['verification_cpu_s']:.1f}s` · "
            + (f"MTTR p50 `{q['repair_mttr_p50_s']:.1f}s` / p80 `{q['repair_mttr_p80_s']:.1f}s`" if q["repair_mttr_p50_s"] is not None else "MTTR `N/A`")
            + (f" ({q['afk_paused_recoveries']} AFK-paused)" if q["afk_paused_recoveries"] else "") + " |"
        ),
        (
            f"| **Hard Measured Runway** | `{w['hard_measured_pct']:.2f}%` | "
            f"`{_fmt_int(w['hard_measured_tokens'])}` net stdout tokens / `{_fmt_int(w['window_tokens'])}` window "
            f"({kind_md}) |"
        ),
        (
            f"| **Estimated Effective Runway** | `{w['estimated_effective_pct']:.2f}%` | "
            f"`{_fmt_int(w['estimated_effective_tokens'])}` hard + capped 1-hop AST tokens / `{_fmt_int(w['window_tokens'])}` window |"
        ),
        "",
        f"<sub>PromptPrism v2 telemetry · {span} · {metrics['total_events']} {ev_lbl} · {metrics['workspaces_count']} workspace(s) · aggregate-only (zero file paths)</sub>",
    ]
    return "\n".join(lines)


def reset_ledger(db_path: Path) -> int:
    if not db_path.is_file():
        return 0
    conn = _connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        _ensure_schema_in_tx(conn)
        cur = conn.execute("DELETE FROM events;")
        deleted = cur.rowcount if cur.rowcount is not None else 0
        conn.execute("COMMIT;")
        return deleted
    finally:
        conn.close()


STANDALONE_MARKER = "<!-- __PRISM_STANDALONE_DATA__ -->"


def _find_dashboard_template(root: Path) -> Path | None:
    """Locate bundled dashboard.html across workspace, kit checkout, or global OpenCode install."""
    env_override = os.environ.get("PRISM_TELEMETRY_HTML")
    candidates: list[Path] = []
    if env_override:
        candidates.append(Path(env_override).expanduser())
    root_abs = root.resolve()
    candidates.extend(
        [
            root_abs / ".agents" / "plugins" / "prism-telemetry-ui" / "ui" / "dashboard.html",
            root_abs / "plugins" / "prism-telemetry-ui" / "ui" / "dashboard.html",
            Path(__file__).resolve().parent.parent / "plugins" / "prism-telemetry-ui" / "ui" / "dashboard.html",
            Path.home() / ".config" / "opencode" / "plugins" / "prism-dashboard.html",
        ]
    )
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def _resolve_db_paths(
    *,
    root: Path,
    db: str | None = None,
    roots: list[str] | None = None,
) -> tuple[list[tuple[str, Path]], list[str], bool, str]:
    if roots:
        resolved = [str(Path(r).expanduser().resolve()) for r in roots if str(r).strip()]
        db_paths = [(r, default_db_path(Path(r))) for r in resolved]
        scope = f"Scope: {len(resolved)} workspace(s)"
        return db_paths, resolved, True, scope
    if db:
        p = Path(db).expanduser().resolve()
        return [(str(p), p)], [str(p.parent)], True, f"Scope: {p.as_posix()}"
    r_abs = root.resolve()
    return [(str(r_abs), default_db_path(r_abs))], [str(r_abs)], False, "Scope: workspace default (.blackbox/prism_metrics.db)"


def render_dashboard_html(
    metrics: dict[str, Any],
    *,
    root: Path,
    active_roots: list[str] | None = None,
    custom_roots: bool = False,
    scope_label: str = "Scope: workspace default (.blackbox/prism_metrics.db)",
    mode: str = "snapshot",
    template_path: Path | None = None,
) -> str:
    """Inject live metrics + markdown into bundled dashboard.html for any browser/harness."""
    tpl_path = template_path or _find_dashboard_template(root)
    if tpl_path is None:
        raise FileNotFoundError(
            "dashboard.html not found; install via `prism_init.py --with-ui` or `install.ps1 -OpenCodeGlobal`"
        )
    html = tpl_path.read_text(encoding="utf-8")
    payload = {
        "mode": mode,
        "metrics": metrics,
        "markdown": render_markdown(metrics),
        "default_root": str(root.resolve()),
        "active_roots": active_roots or [str(root.resolve())],
        "custom_roots": custom_roots,
        "scope_label": scope_label,
    }
    safe_json = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    tag = f'<script id="prism-standalone-data" type="application/json">{safe_json}</script>'
    if STANDALONE_MARKER in html:
        return html.replace(STANDALONE_MARKER, tag, 1)
    idx = html.rfind("</body>")
    if idx != -1:
        return html[:idx] + tag + "\n" + html[idx:]
    return html + "\n" + tag


def _make_dashboard_server(
    default_root: Path,
    *,
    db: str | None = None,
    default_days: int = DEFAULT_DAYS,
    default_window: int = DEFAULT_WINDOW,
    default_roots: list[str] | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
    template_path: Path | None = None,
) -> ThreadingHTTPServer:
    """Create a localhost-only ThreadingHTTPServer serving live PromptPrism Telemetry UI."""
    tpl = template_path or _find_dashboard_template(default_root)
    if tpl is None:
        raise FileNotFoundError(
            "dashboard.html not found; install via `prism_init.py --with-ui` or `install.ps1 -OpenCodeGlobal`"
        )

    def _query_payload(qs: dict[str, list[str]]) -> tuple[dict[str, Any], dict[str, Any]]:
        try:
            d = int(qs.get("days", [str(default_days)])[0])
        except ValueError:
            d = default_days
        try:
            w = max(1, int(qs.get("window", [str(default_window)])[0]))
        except ValueError:
            w = default_window
        raw_roots = qs.get("roots", [""])[0].strip()
        req_roots = (
            [s.strip() for s in raw_roots.replace("\n", ",").split(",") if s.strip()]
            if raw_roots
            else (default_roots or None)
        )
        db_paths, act_roots, custom, scope = _resolve_db_paths(
            root=default_root, db=None if req_roots else db, roots=req_roots
        )
        m = compute_metrics(db_paths, days=d, window=w)
        payload = {
            "mode": "http",
            "metrics": m,
            "default_root": str(default_root.resolve()),
            "active_roots": act_roots,
            "custom_roots": custom,
            "scope_label": scope,
        }
        return m, payload

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # Keep terminal output quiet.

        def _send(self, code: int, ctype: str, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            try:
                if parsed.path in ("/", "/index.html", "/dashboard.html"):
                    m, p = _query_payload(qs)
                    doc = render_dashboard_html(
                        m,
                        root=default_root,
                        active_roots=p["active_roots"],
                        custom_roots=p["custom_roots"],
                        scope_label=p["scope_label"],
                        mode="http",
                        template_path=tpl,
                    )
                    self._send(200, "text/html; charset=utf-8", doc.encode("utf-8"))
                elif parsed.path == "/api/metrics":
                    _, p = _query_payload(qs)
                    self._send(200, "application/json; charset=utf-8", json.dumps(p).encode("utf-8"))
                elif parsed.path == "/api/markdown":
                    m, _ = _query_payload(qs)
                    body = json.dumps({"markdown": render_markdown(m)}).encode("utf-8")
                    self._send(200, "application/json; charset=utf-8", body)
                else:
                    self._send(404, "application/json; charset=utf-8", b'{"error":"not found"}')
            except Exception as exc:
                err = json.dumps({"error": str(exc)}).encode("utf-8")
                self._send(500, "application/json; charset=utf-8", err)

    return ThreadingHTTPServer((host, port), _Handler)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prism_gain.py",
        description="PromptPrism v2 Context ROI & Recall Telemetry Scorecard.",
    )
    parser.add_argument("--record-helper", action="store_true",
                        help="Record one user-authorized helper launch in the workspace ledger.")
    parser.add_argument(
        "--root",
        default=".",
        help="Workspace root directory containing .blackbox/prism_metrics.db (default: .).",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Explicit SQLite ledger path (overrides --root).",
    )
    parser.add_argument(
        "--roots",
        nargs="+",
        default=None,
        help="Multiple workspace root directories to aggregate into one rollup scorecard.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        help=f"Lookback window in days (default: {DEFAULT_DAYS}; 0 = all-time).",
    )
    parser.add_argument(
        "--window",
        type=int,
        default=DEFAULT_WINDOW,
        help=f"Reference context window in tokens (default: {DEFAULT_WINDOW}).",
    )
    parser.add_argument(
        "--markdown",
        action="store_true",
        help="Output aggregate-only Markdown benchmark table + Shields.io badges.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON metrics.",
    )
    parser.add_argument(
        "--html",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help="Write standalone HTML telemetry panel (default: .blackbox/telemetry_dashboard.html, or '-' for stdout).",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Generate .blackbox/telemetry_dashboard.html and open it in the browser.",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Start a live 127.0.0.1 telemetry dashboard server with live Refresh/filters (all harnesses).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Port for --serve on 127.0.0.1 (default: 0 = auto-assign free port).",
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help="Do not auto-open browser when using --serve.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear all events from the target SQLite ledger (requires --yes).",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm destructive --reset operation.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.record_helper:
        log_event(Path(args.root), tool="helper", mode="reported")
        return 0
    if args.reset:
        if not args.yes:
            print("Refusing to reset telemetry ledger without --yes.", file=sys.stderr)
            return 2
        if args.roots:
            total_del = 0
            for r in args.roots:
                total_del += reset_ledger(default_db_path(Path(r)))
            print(f"Reset {len(args.roots)} ledger(s): deleted {total_del} event(s).")
            return 0
        target_db = Path(args.db).resolve() if args.db else default_db_path(Path(args.root))
        deleted = reset_ledger(target_db)
        print(f"Reset {target_db.as_posix()}: deleted {deleted} event(s).")
        return 0

    root_abs = Path(args.root).resolve()
    if args.serve:
        try:
            server = _make_dashboard_server(
                root_abs,
                db=args.db,
                default_days=args.days,
                default_window=args.window,
                default_roots=args.roots,
                port=args.port,
            )
        except FileNotFoundError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        host, actual_port = server.server_address[:2]
        url = f"http://{host}:{actual_port}/"
        print(f"PromptPrism Telemetry Panel: {url} (Ctrl+C to stop)", flush=True)
        if not args.no_open:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return 0

    db_paths, active_roots, custom_roots, scope_label = _resolve_db_paths(
        root=root_abs, db=args.db, roots=args.roots
    )
    metrics = compute_metrics(db_paths, days=args.days, window=args.window)

    if args.html is not None or args.open:
        try:
            html = render_dashboard_html(
                metrics,
                root=root_abs,
                active_roots=active_roots,
                custom_roots=custom_roots,
                scope_label=scope_label,
                mode="snapshot",
            )
        except FileNotFoundError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if args.html == "-":
            sys.stdout.write(html)
            return 0
        out_path = (
            Path(args.html).expanduser().resolve()
            if args.html
            else (root_abs / ".blackbox" / "telemetry_dashboard.html")
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html, encoding="utf-8", newline="\n")
        if args.open:
            try:
                webbrowser.open(out_path.as_uri())
            except Exception:
                pass
            print(f"OPENED {out_path.as_posix()}")
        else:
            print(f"WROTE {out_path.as_posix()} ({len(html.encode('utf-8'))} bytes)")
        return 0

    if args.json:
        print(json.dumps(metrics, indent=2))
    elif args.markdown:
        print(render_markdown(metrics))
    else:
        print(render_terminal(metrics))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
