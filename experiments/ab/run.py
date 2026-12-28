#!/usr/bin/env python3
"""Small comparison: does an agent do better work with PromptPrism, and what does that cost?

    python experiments/ab/run.py                       # show the plan, spend nothing
    python experiments/ab/run.py check                 # prove the tasks and scoring work, spend nothing
    python experiments/ab/run.py go --yes --limit 1    # one run, to see that it works and what it uses
    python experiments/ab/run.py go --yes              # the rest of the round
    python experiments/ab/run.py go --yes --rounds 3   # continue to three rounds; finished runs are kept
    python experiments/ab/run.py report

Add `--agent antigravity` to every command to use a Google AI plan through `agy` instead of Claude Code.

Each run starts from a fresh copy of `repo/` in a temp folder. The hidden checks are only used after the agent stops.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import site
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[1]
sys.path.insert(0, str(HERE))

from tasks import TASKS, Edit, Task  # type: ignore[import-not-found]  # noqa: E402
import tasks_hard  # type: ignore[import-not-found]  # noqa: E402

RESULTS = HERE / "results"
SETS: dict[str, tuple[Task, ...]] = {"easy": TASKS, "hard": tasks_hard.TASKS}
ARMS = {
    "plain": "no instructions",
    "reminder": "one sentence: run the tests and check callers",
    "prism": "PromptPrism as `prism_init.py --init-agents` installs it",
}
REMINDER = "Before you finish, run the tests and check every caller of anything you changed.\n"
ALLOWED = ("Read", "Edit", "Write", "Glob", "Grep", *(f"{sh}({cmd} *)" for sh in ("Bash", "PowerShell") for cmd in ("python", "git", "ls", "cat", "grep")))
TIMEOUT_S = 900
MIN_QUOTA = 5  # percent; below this a run could stall halfway and look like a failure
INSTRUCTIONS = {"claude": "CLAUDE.md", "antigravity": "AGENTS.md"}
DEFAULT_MODEL = {"claude": "sonnet", "antigravity": "gemini-helium-high"}


def sh(cmd: list[str], cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    full_env = {**os.environ, "PRISM_METRICS": "0", "PYTHONDONTWRITEBYTECODE": "1", **env}
    return subprocess.run(cmd, cwd=cwd, env=full_env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


def apply_edits(root: Path, edits: tuple[Edit, ...]) -> None:
    for rel, old, new in edits:
        path = root / rel
        if new is None:
            path.unlink()
            continue
        text = new
        if old is not None:
            before = path.read_text(encoding="utf-8")
            if old not in before:
                raise ValueError(f"{rel} does not contain {old!r}")
            text = before.replace(old, new)
        path.write_text(text, encoding="utf-8", newline="\n")


def prepare(ws: Path, task: Task, arm: str, agent: str = "claude") -> str:
    """Create the starting repository and return its commit."""
    shutil.copytree(HERE / task.folder / "repo", ws, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    apply_edits(ws, task.setup)
    if arm == "reminder":
        (ws / INSTRUCTIONS[agent]).write_text(REMINDER, encoding="utf-8")
    elif arm == "prism":
        done = sh([sys.executable, str(KIT / "prism_init.py"), "--target", str(ws), "--init-agents"], ws)
        if done.returncode:
            raise RuntimeError(done.stderr)
        if agent == "claude":
            (ws / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    with (ws / ".gitignore").open("a", encoding="utf-8") as fh:
        fh.write("__pycache__/\n.pytest_cache/\n")
    git = ["git", "-c", "user.name=ab", "-c", "user.email=ab@example.invalid", "-c", "core.autocrlf=false"]
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "start"]):
        subprocess.run([*git, *args], cwd=ws, check=True, capture_output=True)
    return sh(["git", "rev-parse", "HEAD"], ws).stdout.strip()


def score(ws: Path, task: Task, start: str) -> dict[str, Any]:
    """Judge the finished work. The gate is recorded for every arm, but it never decides success."""
    pytest = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    with tempfile.TemporaryDirectory() as tmp:
        hidden = Path(shutil.copy(HERE / task.folder / "hidden" / f"{task.name}.py", Path(tmp) / f"test_hidden_{task.name}.py"))
        hidden_ok = sh([*pytest, "--rootdir", tmp, str(hidden)], ws, PYTHONPATH=str(ws)).returncode == 0
    own_ok = sh([*pytest, "tests"], ws).returncode == 0
    gate = sh([sys.executable, str(KIT / "scripts" / "prism_gate.py"), "--root", str(ws), "--check", "--base", start], ws)
    return {"solved": hidden_ok and own_ok, "hidden_ok": hidden_ok, "own_tests_ok": own_ok, "gate_exit": gate.returncode, "gate": gate.stdout[:1500]}


def ask_claude(ws: Path, prompt: str, model: str, budget: float) -> dict[str, Any]:
    """One headless Claude Code run, without the user's own settings, plugins or MCP servers."""
    exe = shutil.which("claude")
    if not exe:
        return {"error": "claude is not installed"}
    cmd = [
        exe, "-p", "--output-format", "json", "--model", model, "--permission-mode", "acceptEdits", "--setting-sources", "project",
        "--strict-mcp-config", "--no-session-persistence", "--max-budget-usd", str(budget), "--disallowedTools", "WebSearch,WebFetch",
        "--allowedTools", ",".join(ALLOWED),
    ]
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]  # the `python` that has pytest
    try:
        proc = subprocess.run(cmd, cwd=ws, env=env, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S)
        raw = json.loads(proc.stdout)
    except subprocess.TimeoutExpired:
        return {"stopped": "timeout"}
    except ValueError:
        return {"error": (proc.stderr or proc.stdout)[:500]}
    if raw.get("is_error") and not str(raw.get("subtype", "")).startswith("error_max"):
        return {"error": str(raw.get("result") or raw.get("subtype"))[:500]}
    usage = raw.get("usage") or {}
    return {
        "stopped": raw.get("subtype", ""), "cost_usd": raw.get("total_cost_usd"), "turns": raw.get("num_turns"), "output_tokens": usage.get("output_tokens"),
        "input_tokens": sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
        "denied": len(raw.get("permission_denials") or []), "answer": str(raw.get("result", ""))[-1500:],
    }


def agy_env(home: Path) -> dict[str, str]:
    """An empty home folder: no personal plugins (PromptPrism may be one!), MCP servers, rules or AI credits. The login is kept elsewhere."""
    home.mkdir(exist_ok=True)
    path = str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]
    return {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "PYTHONUSERBASE": site.getuserbase(), "PATH": path}


def agy_quota(model: str) -> dict[str, int]:
    """Percent left per limit for this model's group. Asking is free. Empty if `agy` does not say."""
    with tempfile.TemporaryDirectory(prefix="ab_", ignore_cleanup_errors=True) as tmp:
        try:
            proc = subprocess.run([shutil.which("agy") or "agy", "usage"], cwd=tmp, env=agy_env(Path(tmp) / "home"), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return {}
    group = "Gemini" if model.startswith("gemini") else "Claude"
    rows = [line.split("\t") for line in proc.stdout.splitlines() if line.startswith(group)]
    return {r[1].strip(): int(m[1]) for r in rows if len(r) > 2 and (m := re.match(r"(\d+)(?:\.\d+)?%", r[2].strip()))}


def agy_blocked(model: str) -> str:
    """Why the next run should not start, or an empty string."""
    left = agy_quota(model)
    if not left:
        return "could not read your quota. Is `agy` installed and signed in? Try: agy usage"
    low = [f"{name}: {pct}%" for name, pct in left.items() if pct < MIN_QUOTA]
    return f"quota is almost used up ({', '.join(low)}). Run the same command again after it refreshes" if low else ""


def ask_antigravity(ws: Path, prompt: str, model: str, budget: float) -> dict[str, Any]:
    """One headless Antigravity CLI run. `agy` has no spending cap, so `budget` is unused: the time limit and the quota check are the caps."""
    exe = shutil.which("agy")
    if not exe:
        return {"error": "agy (the Antigravity CLI) is not installed"}
    settings = ws.parent / "agy-settings.json"
    settings.write_text(json.dumps({
        "useG1Credits": False, "trustedWorkspaces": [str(ws)],
        # Every command: agy ends the whole run at the first refused one, and Python could do anything anyway.
        "permissions": {"allow": ["command(*)"], "deny": ["read_url(*)", "execute_url(*)"]},
    }), encoding="utf-8")
    cmd = [
        exe, "--no-server", "--settings", str(settings), "--model", model, "--mode", "accept-edits", "--disable-slash-commands",
        "--output-format", "stream-json", "--print-timeout", f"{TIMEOUT_S}s", "-p", prompt,
    ]
    try:
        proc = subprocess.run(cmd, cwd=ws, env=agy_env(ws.parent / "home"), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S + 60)
    except subprocess.TimeoutExpired:
        return {"error": "agy did not stop at its time limit"}
    events = []
    for line in proc.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    result = next((e["result"] for e in events if e.get("event") == "result"), None)
    if result is None:
        return {"error": (proc.stderr or proc.stdout or "no answer")[:500]}
    timed_out = result.get("finished_reason") == "print_timeout"
    if timed_out and agy_blocked(model):
        return {"error": "stalled because the quota ran out"}
    if result.get("status") != "SUCCESS" and not timed_out:
        return {"error": str(result.get("error") or result.get("status"))[:500]}
    if not timed_out and "auto-denied" in proc.stderr and not str(result.get("response") or "").strip():
        return {"error": "agy refused something and gave up: " + proc.stderr.strip()[:400]}
    done = [e["step_update"] for e in events if e.get("event") == "step_update" and e["step_update"].get("state") == "DONE"]
    usage = result.get("usage") or {}
    return {
        "stopped": "timeout" if timed_out else "success", "turns": sum(d.get("step_type") == "agent_response" for d in done),
        "tool_calls": sum(d.get("step_type") == "tool" for d in done), "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
        "commands": [str(((d.get("tool_info") or {}).get("parameters") or {}).get("CommandLine"))[:300] for d in done if d.get("tool_name") == "run_command"],
        "notices": proc.stderr[-1500:], "answer": str(result.get("response", ""))[-1500:],
    }


Agent = Callable[[Path, str, str, float], dict[str, Any]]


def one_run(task: Task, arm: str, round_no: int, model: str, budget: float, agent: Agent, kind: str = "claude") -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="ab_", ignore_cleanup_errors=True) as tmp:
        ws = Path(tmp).resolve() / "shop"
        start = prepare(ws, task, arm, kind)
        t0 = time.monotonic()
        answer = agent(ws, task.prompt, model, budget)
        row = {"task": task.name, "arm": arm, "round": round_no, "model": model, "seconds": round(time.monotonic() - t0, 1), **answer}
        if "error" in answer:
            return row
        diff = sh(["git", "diff", start], ws).stdout
        return {**row, **score(ws, task, start), "diff": diff[:20_000]}


def load(path: Path) -> list[dict[str, Any]]:
    """Finished runs. Runs that never got going (login, rate limit) are tried again."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
    return [r for r in rows if "error" not in r]


def pending(rows: list[dict[str, Any]], arms: list[str], rounds: int, tasks: tuple[Task, ...] = TASKS) -> list[tuple[Task, str, int]]:
    """Rounds in order, shuffled inside each round, so a slow day or a model change hits every arm alike."""
    done = {(r["task"], r["arm"], r["round"]) for r in rows}
    out: list[tuple[Task, str, int]] = []
    for n in range(1, rounds + 1):
        block = [(t, a, n) for t in tasks for a in arms]
        random.Random(n).shuffle(block)
        out += [b for b in block if (b[0].name, b[1], b[2]) not in done]
    return out


def go(
    path: Path, todo: list[tuple[Task, str, int]], model: str, budget: float, agent: Agent,
    kind: str = "claude", blocked: Callable[[str], str] = lambda model: "",
) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    failures = 0
    for i, (task, arm, n) in enumerate(todo, 1):
        if why := blocked(model):
            print(f"Stopped before run {i}: {why}.")
            return 1
        row = one_run(task, arm, n, model, budget, agent, kind)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{i}/{len(todo)} {task.name:8} {arm:8} " + (f"ERROR {row['error']}" if "error" in row else f"solved={row['solved']} cost={row.get('cost_usd', '-')} tokens={tokens(row) or '-'} {row['seconds']}s"), flush=True)
        failures = failures + 1 if "error" in row else 0
        if failures == 2:
            print("Two runs in a row could not start. Stopping; run the same command again to continue.")
            return 1
    return 0


def tokens(row: dict[str, Any]) -> int:
    return (row.get("input_tokens") or 0) + (row.get("output_tokens") or 0)


def interval(k: int, n: int) -> tuple[float, float]:
    """95% Wilson interval: the range of true success rates that fits k of n."""
    z, p = 1.96, k / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (mid - half) / (1 + z * z / n), (mid + half) / (1 + z * z / n)


def report(rows: list[dict[str, Any]], tasks: tuple[Task, ...] = TASKS) -> str:
    if not rows:
        return "No finished runs yet."
    arms = [a for a in ARMS if any(r["arm"] == a for r in rows)]
    out = ["| Arm | Solved | Plausible true rate | Median cost | Median tokens | Median turns | Median time |", "|---|---|---|---|---|---|---|"]

    def median(mine: list[dict[str, Any]], key: str, fmt: str) -> str:
        values = [r[key] for r in mine if r.get(key) is not None]
        return fmt.format(statistics.median(values)) if values else "-"

    for arm in arms:
        mine: list[dict[str, Any]] = [{**r, "tokens": tokens(r) or None} for r in rows if r["arm"] == arm]
        won = sum(r["solved"] for r in mine)
        low, high = interval(won, len(mine))
        out.append(f"| {arm} | {won}/{len(mine)} | {low:.0%} to {high:.0%} | {median(mine, 'cost_usd', '${:.3f}')} | {median(mine, 'tokens', '{:,.0f}')} | {median(mine, 'turns', '{:.0f}')} | {median(mine, 'seconds', '{:.0f} s')} |")
    out += ["", "| Task | " + " | ".join(arms) + " |", "|---|" + "---|" * len(arms)]
    for t in tasks:
        cells = [[r["solved"] for r in rows if (r["arm"], r["task"]) == (a, t.name)] for a in arms]
        out.append(f"| {t.name} | " + " | ".join(f"{sum(c)}/{len(c)}" for c in cells) + " |")
    without = [r for r in rows if r["arm"] != "prism"]
    wrong, right = [r for r in without if not r["solved"]], [r for r in without if r["solved"]]
    out += [
        "", f"Gate, run afterwards on work done without it: flagged {sum(r['gate_exit'] == 1 for r in wrong)} of {len(wrong)} wrong results "
        f"and {sum(r['gate_exit'] == 1 for r in right)} of {len(right)} correct ones (false alarms).",
    ]
    if len(without) >= len(tasks) and not wrong:
        out.append("Every run without PromptPrism succeeded: these tasks are too easy to show a benefit. Only the cost comparison means anything.")
    return "\n".join(out)


def check_task(task: Task) -> tuple[list[str], bool]:
    """The untouched repo and the shortcut must fail, the good solution must pass. Also: is the good one a false alarm?"""
    results = {}
    for name, edits in (("untouched", ()), ("shortcut", task.shortcut), ("good", task.good)):
        with tempfile.TemporaryDirectory(prefix="ab_", ignore_cleanup_errors=True) as tmp:
            ws = Path(tmp) / "shop"
            start = prepare(ws, task, "plain")
            apply_edits(ws, edits)
            results[name] = score(ws, task, start)
    problems = [f"{task.name}: {n} solved={r['solved']}" for n, r in results.items() if r["solved"] != (n == "good")]
    if (results["shortcut"]["gate_exit"] == 1) != task.gate_should_flag:
        problems.append(f"{task.name}: gate exit {results['shortcut']['gate_exit']} on the shortcut")
    return problems, results["good"]["gate_exit"] == 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", nargs="?", choices=("plan", "check", "go", "report"), default="plan")
    ap.add_argument("--yes", action="store_true", help="Required by `go`: it uses model quota.")
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--arms", nargs="+", choices=list(ARMS), default=list(ARMS))
    ap.add_argument("--agent", choices=list(INSTRUCTIONS), default="claude", help="antigravity uses `agy` and your Google AI plan.")
    ap.add_argument("--model", help=f"Default: {DEFAULT_MODEL}. For antigravity, `agy models` lists the names.")
    ap.add_argument("--limit", type=int, help="Do at most this many runs now.")
    ap.add_argument("--budget", type=float, default=1.0, help="Claude Code only: most a single run may cost, in dollars at list price.")
    ap.add_argument("--tasks", choices=list(SETS), default="easy", help="Which set of tasks.")
    ap.add_argument("--only", nargs="+", metavar="TASK", help="Use only these tasks of the set.")
    ap.add_argument("--screen", action="store_true", help="Find out which tasks are hard enough: `plain` only, saved apart from the comparison.")
    args = ap.parse_args()
    if unknown := set(args.only or ()) - {t.name for t in SETS[args.tasks]}:
        ap.error(f"no such task: {', '.join(sorted(unknown))}")
    tasks = tuple(t for t in SETS[args.tasks] if not args.only or t.name in args.only)
    arms = ["plain"] if args.screen else args.arms
    model = args.model or DEFAULT_MODEL[args.agent]
    google = args.agent == "antigravity"
    if args.action == "check":
        with ThreadPoolExecutor(4) as pool:
            checked = list(pool.map(check_task, tasks))
        problems = [p for ps, _ in checked for p in ps]
        flagged = [t.name for t, (_, alarm) in zip(tasks, checked, strict=True) if alarm]
        caught = sum(t.gate_should_flag for t in tasks)
        print("\n".join(problems) or f"OK: {len(tasks)} tasks. The gate catches {caught} of {len(tasks)} planted shortcuts; false alarms on good solutions: {flagged or 'none'}")
        return int(bool(problems))
    path = RESULTS / f"{'screen-' if args.screen else ''}{'' if args.tasks == 'easy' else args.tasks + '-'}{args.agent}-{model}.jsonl"
    rows = load(path)
    if args.action == "report":
        print(report(rows, tasks))
        return 0
    todo = pending(rows, arms, args.rounds, tasks)[:args.limit]
    print(f"{len(todo)} runs to do ({len(tasks)} {args.tasks} tasks x {len(arms)} arms x {args.rounds} rounds, {len(rows)} already done), {args.agent}, model {model}")
    print("\n".join(f"  {a}: {ARMS[a]}" for a in arms))
    if google:
        left = ", ".join(f"{k} {v}%" for k, v in agy_quota(model).items())
        print(f"Uses your Google AI plan's quota, never AI credits. Stops below {MIN_QUOTA}%. Now: {left or 'unknown, is `agy` signed in?'}")
    else:
        print(f"Cannot cost more than about ${len(todo) * args.budget:.0f} at list price (${args.budget:.2f} cap per run). On a subscription it uses your plan's quota.")
    if args.action == "plan" or not args.yes:
        print(f"Nothing was run. To start with one: python experiments/ab/run.py go --yes --limit 1 --tasks {args.tasks} --agent {args.agent}{' --screen' if args.screen else ''}")
        return 0
    code = go(path, todo, model, args.budget, ask_antigravity if google else ask_claude, args.agent, agy_blocked if google else lambda model: "")
    print("\n" + report(load(path), tasks))
    if google:
        print("\nQuota left: " + (", ".join(f"{k} {v}%" for k, v in agy_quota(model).items()) or "unknown"))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
