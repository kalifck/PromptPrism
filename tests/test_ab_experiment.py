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


@pytest.mark.parametrize("tasks", list(run.SETS))
def test_hidden_checks_accept_good_work_and_reject_shortcuts(tasks: str) -> None:
    done = subprocess.run([sys.executable, str(AB / "run.py"), "check", "--tasks", tasks], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


def test_the_starting_project_of_the_hard_tasks_is_green() -> None:
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=AB / "hard" / "repo", capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


def test_a_price_rewrite_does_not_pass_the_cents_task(tmp_path: Path) -> None:
    """Rounding the lines inside the quote and adding them up looks consistent, but breaks the promised price."""
    task = next(t for t in run.SETS["hard"] if t.name == "cents")
    start = run.prepare(tmp_path / "ws", task, "plain")
    old = "    return Quote(tuple(lines), round_cents(sum(amount for _, amount in lines)))"
    new = "    whole = [(label, float(round_cents(amount))) for label, amount in lines]\n    return Quote(tuple(whole), int(sum(amount for _, amount in whole)))"
    run.apply_edits(tmp_path / "ws", (("farm/quoting/quote.py", old, new),))
    assert run.score(tmp_path / "ws", task, start)["hidden_ok"] is False


def test_screening_is_plain_only_and_kept_apart(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(run, "RESULTS", tmp_path)
    monkeypatch.setattr(run, "go", lambda *a: calls.append(a) or 0)
    for extra in (["--screen"], ["--only", "rush", "cents"]):
        monkeypatch.setattr(sys, "argv", ["run.py", "go", "--yes", "--tasks", "hard", *extra])
        assert run.main() == 0
    (screen_file, screened, *_), (file, compared, *_) = calls
    assert (screen_file.name, file.name) == ("screen-hard-claude-sonnet.jsonl", "hard-claude-sonnet.jsonl")
    assert len(screened) == 8 and {arm for _, arm, _ in screened} == {"plain"}
    assert {(t.name, arm) for t, arm, _ in compared} == {(t, a) for t in ("rush", "cents") for a in run.ARMS}


def test_nothing_runs_without_yes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(run, "RESULTS", tmp_path)
    monkeypatch.setattr(run, "ask_claude", lambda *a: pytest.fail("the model was called"))
    monkeypatch.setattr(run, "ask_antigravity", lambda *a: pytest.fail("the model was called"))
    monkeypatch.setattr(run, "agy_quota", lambda model: {"Weekly": 50})
    for argv in ([], ["go"], ["plan", "--yes"], ["go", "--agent", "antigravity"], ["--agent", "antigravity"]):
        monkeypatch.setattr(sys, "argv", ["run.py", *argv])
        assert run.main() == 0


@pytest.mark.parametrize(("kind", "note"), [("claude", "CLAUDE.md"), ("antigravity", "AGENTS.md")])
def test_arms_differ_only_in_their_instructions(tmp_path: Path, kind: str, note: str) -> None:
    seen = {}
    for arm in run.ARMS:
        run.prepare(tmp_path / arm, BY_NAME["split"], arm, kind)
        files = subprocess.run(["git", "ls-files"], cwd=tmp_path / arm, capture_output=True, text=True).stdout.split()
        assert not [f for f in files if "hidden" in f or "tasks.py" in f]
        seen[arm] = set(files)
    assert seen["reminder"] - seen["plain"] == {note} and seen["plain"] <= seen["reminder"]
    assert {"AGENTS.md", note, "scripts/prism_gate.py"} <= seen["prism"] - seen["plain"] and seen["plain"] <= seen["prism"]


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


def agy_stream(**result: Any) -> str:
    steps = [("DONE", "user_input"), ("ACTIVE", "agent_response"), ("DONE", "agent_response"), ("DONE", "tool"), ("DONE", "agent_response")]
    events = [{"event": "step_update", "step_update": {"state": a, "step_type": b}} for a, b in steps]
    return "\n".join(["a stray line", *map(json.dumps, [*events, {"event": "result", "result": result}])])


USAGE = {"input_tokens": 10, "output_tokens": 3, "cache_read_tokens": 8}


@pytest.mark.parametrize(("stdout", "blocked", "want"), [
    (agy_stream(status="SUCCESS", response="ok", usage=USAGE), "", {"stopped": "success", "turns": 2, "tool_calls": 1, "input_tokens": 10, "output_tokens": 3}),
    (agy_stream(status="ERROR", finished_reason="print_timeout"), "", {"stopped": "timeout"}),
    (agy_stream(status="ERROR", finished_reason="print_timeout"), "empty", {"error": "stalled because the quota ran out"}),
    (agy_stream(status="ERROR", error="quota"), "", {"error": "quota"}),
    (agy_stream(status="SUCCESS", response="", usage=USAGE), "", {"error": "agy refused something and gave up: bad model: auto-denied"}),
    ("", "", {"error": "bad model: auto-denied"}),
])
def test_antigravity_runs_are_isolated_and_read(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stdout: str, blocked: str, want: dict[str, Any]) -> None:
    calls: list[tuple[list[str], dict[str, Any]]] = []
    monkeypatch.setattr(run.shutil, "which", lambda name: name)
    monkeypatch.setattr(run, "agy_blocked", lambda model: blocked)
    monkeypatch.setattr(run.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)) or subprocess.CompletedProcess(cmd, 0, stdout, "bad model: auto-denied"))
    got = run.ask_antigravity(tmp_path / "shop", "PROMPT", "gemini-x", 1.0)
    assert want.items() <= got.items() and ("error" in got) == ("error" in want)
    cmd, kw = calls[0]
    assert cmd[-2:] == ["-p", "PROMPT"] and "--no-server" in cmd and "--dangerously-skip-permissions" not in cmd
    home = Path(kw["env"]["USERPROFILE"])
    assert kw["env"]["HOME"] == str(home) and home.parent == tmp_path and not list(home.iterdir())
    assert json.loads(Path(cmd[cmd.index("--settings") + 1]).read_text(encoding="utf-8"))["useG1Credits"] is False


def test_quota_is_read_for_the_right_models_and_low_quota_stops_before_a_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    text = "Gemini Models\tWeekly Limit\t80%\tx\nGemini Models\tFive Hour Limit\t4.9%\tx\nClaude and GPT models\tWeekly Limit\t14%\tx\n"
    monkeypatch.setattr(run.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, text, ""))
    assert run.agy_quota("gemini-helium-high") == {"Weekly Limit": 80, "Five Hour Limit": 4} and run.agy_blocked("claude-x") == ""
    assert "Five Hour Limit: 4%" in run.agy_blocked("gemini-helium-high")
    todo = [(BY_NAME["note"], "plain", 1)]
    assert run.go(tmp_path / "m.jsonl", todo, "gemini-x", 1.0, lambda *a: pytest.fail("started"), "antigravity", run.agy_blocked) == 1
    monkeypatch.setattr(run, "agy_quota", lambda model: {})
    assert "could not read" in run.agy_blocked("gemini-x")


def test_tokens_are_reported_when_there_is_no_price() -> None:
    rows = [{"task": "note", "arm": "plain", "round": 1, "solved": True, "gate_exit": 0, "seconds": 7, "input_tokens": 1000, "output_tokens": 234, "turns": 3}]
    assert "| - | 1,234 | 3 | 7 s |" in run.report(rows)


def test_uncertainty_and_ceiling_are_reported() -> None:
    low, high = run.interval(6, 6)
    assert 0.60 < low < 0.62 and high == pytest.approx(1)
    rows = [{"task": t.name, "arm": "plain", "round": 1, "solved": True, "gate_exit": 0, "seconds": 1} for t in run.TASKS]
    assert "too easy to show a benefit" in run.report(rows) and "too easy" not in run.report(rows[:1])
    assert run.report([]) == "No finished runs yet."
