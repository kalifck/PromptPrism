"""The comparison in experiments/ab must be fair and must not spend anything by accident. No model is called here."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

AB = Path(__file__).resolve().parents[1] / "experiments" / "ab"
sys.path.insert(0, str(AB))

import run  # noqa: E402

BY_NAME = {t.name: t for t in run.TASKS}


def test_hidden_checks_accept_good_work_and_reject_shortcuts() -> None:
    assert subprocess.run([sys.executable, str(AB / "run.py"), "check"], capture_output=True).returncode == 0


def test_nothing_runs_without_yes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(run, "RESULTS", tmp_path)
    monkeypatch.setattr(run, "ask_claude", lambda *a: pytest.fail("the model was called"))
    for argv in ([], ["go"], ["plan", "--yes"]):
        monkeypatch.setattr(sys, "argv", ["run.py", *argv])
        assert run.main() == 0


def test_arms_differ_only_in_their_instructions(tmp_path: Path) -> None:
    seen = {}
    for arm in run.ARMS:
        run.prepare(tmp_path / arm, BY_NAME["split"], arm)
        files = subprocess.run(["git", "ls-files"], cwd=tmp_path / arm, capture_output=True, text=True).stdout.split()
        assert not [f for f in files if "hidden" in f or "tasks.py" in f]
        seen[arm] = set(files)
    assert seen["reminder"] - seen["plain"] == {"CLAUDE.md"} and seen["plain"] <= seen["reminder"]
    assert {"AGENTS.md", "CLAUDE.md", "scripts/prism_gate.py"} <= seen["prism"] - seen["plain"] and seen["plain"] <= seen["prism"]


def test_runs_are_scored_saved_and_resumed(tmp_path: Path) -> None:
    path = tmp_path / "r" / "m.jsonl"

    def agent(ws: Path, prompt: str, model: str, budget: float) -> dict[str, Any]:
        task = next(t for t in run.TASKS if t.prompt == prompt)
        run.apply_edits(ws, task.good if (ws / "CLAUDE.md").is_file() else task.shortcut)
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qam", "agent commits"], cwd=ws, check=True)
        return {"cost_usd": 0.5, "turns": 4}

    todo = [(BY_NAME["badrows"], "plain", 1), (BY_NAME["badrows"], "prism", 1)]
    assert run.go(path, todo, "m", 1.0, agent) == 0
    plain, prism = run.load(path)
    assert (plain["solved"], plain["gate_exit"], prism["solved"], prism["gate_exit"]) == (False, 1, True, 0)
    assert "read_items_report" in plain["diff"]
    left = run.pending(run.load(path), ["plain", "prism"], 1)
    assert len(left) == 2 * len(run.TASKS) - 2 and not {(t.name, a) for t, a, _ in left} & {("badrows", "plain"), ("badrows", "prism")}
    text = run.report(run.load(path))
    assert "| plain | 0/1 |" in text and "| prism | 1/1 |" in text and "flagged 1 of 1 wrong results and 0 of 0 correct" in text


def test_a_login_or_rate_limit_problem_stops_and_is_retried(tmp_path: Path) -> None:
    path = tmp_path / "m.jsonl"
    todo = [(t, "plain", 1) for t in run.TASKS]
    assert run.go(path, todo, "m", 1.0, lambda *a: {"error": "not logged in"}) == 1
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2 and run.load(path) == []


@pytest.mark.parametrize(("stdout", "want"), [
    ({"subtype": "success", "total_cost_usd": 0.1, "num_turns": 3, "usage": {"input_tokens": 1, "cache_read_input_tokens": 5, "output_tokens": 2}},
     {"stopped": "success", "cost_usd": 0.1, "turns": 3, "input_tokens": 6, "output_tokens": 2}),
    ({"is_error": True, "subtype": "error_max_budget_usd"}, {"stopped": "error_max_budget_usd"}),
    ({"is_error": True, "subtype": "success", "result": "Please log in"}, {"error": "Please log in"}),
    ("not json", {"error": '"not json'}),
])
def test_reading_claudes_answer(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stdout: Any, want: dict[str, Any]) -> None:
    text = json.dumps(stdout) if isinstance(stdout, dict) else '"not json'
    calls: list[tuple[list[str], dict[str, Any]]] = []
    monkeypatch.setattr(run.shutil, "which", lambda name: name)
    monkeypatch.setattr(run.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or subprocess.CompletedProcess(cmd, 0, text, ""))
    got = run.ask_claude(tmp_path, "PROMPT", "m", 0.5)
    assert want.items() <= got.items()
    cmd, kw = calls[0]
    assert kw["input"] == "PROMPT" and cmd[cmd.index("--max-budget-usd") + 1] == "0.5" and cmd[cmd.index("--setting-sources") + 1] == "project"


def test_uncertainty_and_ceiling_are_reported() -> None:
    low, high = run.interval(6, 6)
    assert 0.60 < low < 0.62 and high == pytest.approx(1)
    rows = [{"task": "note", "arm": "plain", "round": 1, "solved": True, "gate_exit": 0, "seconds": 1}]
    assert "too easy to show a benefit" in run.report(rows)
    assert run.report([]) == "No finished runs yet."
