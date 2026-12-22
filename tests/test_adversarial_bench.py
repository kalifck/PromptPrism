"""Adversarial red-team benchmark gate for PromptPrism v2.1 (runs scripts/prism_bench.py).

Every v2.1 module must grade >= B- on the 5 skeptical criteria (token delta w/ double-read
penalty, CPU latency, KV prefix stability, silent-bug catch rate, code weight) or it must be
narrowed/cut in the same PR. The bench runs in a temp workspace — zero repo side effects.
"""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import prism_bench  # noqa: E402


@pytest.fixture(scope="module")
def bench() -> dict:
    return prism_bench.run_bench()


def _mod(bench: dict, prefix: str) -> dict:
    return next(m for m in bench["modules"] if m["module"].startswith(prefix))


def test_kv_prefix_is_stable(bench: dict) -> None:
    kv = bench["kv"]
    assert kv["files"], "expected at least one always_on prefix file"
    assert not kv["mutated"], "bench run mutated an always_on prefix"
    assert kv["dynamic_hits"] == [], kv["dynamic_hits"]


def test_physics_oracle_catches_every_planted_trap_with_zero_false_positives(bench: dict) -> None:
    m = _mod(bench, "bb_3d --check")
    assert m["fp"] == 0, m["note"]
    assert m["caught"] == m["planted"], m["note"]
    assert "pytest exit=0" in m["note"], "plain pytest must be green on the trap workspace (silent bugs)"


def test_stride_mismatch_is_caught_while_pytest_is_green(bench: dict) -> None:
    m = _mod(bench, "repo_graph --verify-couplings")
    assert m["fp"] == 0 and m["caught"] == m["planted"], m["note"]


def test_digest_and_slice_beat_ranged_reads_including_double_read(bench: dict) -> None:
    m = _mod(bench, "bb_3d --slice")
    assert m["caught"] == m["planted"], m["note"]
    assert m["tool_tok"] < m["base_tok"], m["note"]


def test_summaries_are_capped_and_accurate(bench: dict) -> None:
    m = _mod(bench, "bb_3d --summary")
    assert m["caught"] == m["planted"], m["note"]


@pytest.mark.parametrize("prefix", [
    "bb_3d --summary", "bb_3d --slice", "bb_3d --check", "bb_test --kind 3d",
    "bb_test strike-2", "bb_test --kind diff", "repo_graph --verify-couplings",
    "repo_graph ADR", "repo_graph --outline", "prism_guard", "prism_init --with-3d",
])
def test_every_module_meets_grade_floor(bench: dict, prefix: str) -> None:
    m = _mod(bench, prefix)
    assert m["verdict"] == "KEEP", f"{m['module']}: {m['grade']} {m['scores']} — {m['note']}"
