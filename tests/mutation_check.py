#!/usr/bin/env python3
"""Do the tests notice when the safety code breaks? Breaks every site once and runs the tests that reach it.

    python tests/mutation_check.py                 # everything in MODULES
    python tests/mutation_check.py prism_diff      # one module

Works on in-memory copies: no file in the repository is modified. A break no test can notice usually
means the code is redundant: simplify it. Exit code 0 only when every break is caught. Needs Python 3.12+ (`sys.monitoring`).
"""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import contextlib
import faulthandler
import io
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
from types import CodeType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
MODULES: dict[str, tuple[str, ...]] = {  # module -> functions to check (none listed = all of them)
    "prism_gate": (), "prism_diff": (), "prism_packet": (),
    "bb_test": ("_footer_counts", "_hides_exit_code", "_why_unverified", "_git_changed_files", "_select_changed_tests"),
}
TEST_FILES = ("tests/test_every_rule.py", "tests/test_gate_and_router_rules.py", "tests/test_false_greens.py", "tests/test_install_and_packet.py", "tests/test_same_code.py")
SKIP_SLOW = "not wrapper and not test_changed and not passing_run and not installer and not hook"
HANG_S = 15  # per test; the slowest one takes about two seconds
WORKERS = int(os.environ.get("MUTATION_WORKERS") or max(2, min(12, (os.cpu_count() or 4) - 4)))
FLIP = {
    ast.Eq: ["!="], ast.NotEq: ["=="], ast.In: ["not in"], ast.NotIn: ["in"], ast.Is: ["is not"], ast.IsNot: ["is"],
    ast.Lt: [">=", "<="], ast.LtE: [">", "<"], ast.Gt: ["<=", ">="], ast.GtE: ["<", ">"],
}


def mutants(source: str) -> list[dict[str, Any]]:
    """One entry per break: flipped/boundary comparison, negated condition, and<->or, dropped collection call,
    dropped `not`, lost return value, ignored `continue`/`break`. Numbers are left out on purpose: most are
    display limits, and a test that pins those only gets in the way."""
    tree = ast.parse(source)
    raw = source.encode()
    starts = [0]
    for line in raw.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    owner: dict[ast.AST, str] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            owner.update(dict.fromkeys(ast.walk(fn), fn.name))

    def text(node: ast.AST) -> str:
        return ast.get_source_segment(source, node) or ""

    out: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        found: list[tuple[ast.expr | ast.stmt, str]] = []
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            found += [(node, f"({text(node.left)} {op} {text(node.comparators[0])})") for op in FLIP.get(type(node.ops[0]), [])]
        elif isinstance(node, (ast.If, ast.IfExp)):
            found.append((node.test, f"(not ({text(node.test)}))"))
        elif isinstance(node, ast.BoolOp):
            joiner = " or " if isinstance(node.op, ast.And) else " and "
            found.append((node, "(" + joiner.join(f"({text(v)})" for v in node.values) + ")"))
        elif (
            isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr in ("append", "extend", "add", "update", "discard")
        ):
            found.append((node, "None"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            found.append((node, f"bool({text(node.operand)})"))
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Constant) and not node.value.value:
            found.append((node, "return True"))
        elif isinstance(node, ast.Return) and node.value:
            found.append((node, "return None"))
        elif isinstance(node, (ast.Continue, ast.Break)):
            found.append((node, "pass"))
        for target, new in found:
            begin = starts[target.lineno - 1] + target.col_offset
            end = starts[(target.end_lineno or 0) - 1] + (target.end_col_offset or 0)
            mutated = (raw[:begin] + new.encode() + raw[end:]).decode()
            try:
                ast.parse(mutated)
            except SyntaxError:
                continue
            out.append({
                "where": owner.get(node, "<module>"), "line": target.lineno, "last": target.end_lineno,
                "old": " ".join(text(target).split()), "new": " ".join(new.split()), "source": mutated,
            })
    return out


# ---------------------------------------------------------------- worker process
class Recorder:
    """Pytest plugin: which test reaches which line of the checked modules, how long each takes, what failed."""

    def __init__(self, paths: dict[str, str]) -> None:
        self.names = {os.path.normcase(path): name for name, path in paths.items()}
        self.hits: dict[str, set[str]] = defaultdict(set)
        self.current = ""
        self.seconds: dict[str, float] = {}
        self.failed: list[str] = []

    def on_line(self, code: CodeType, line: int) -> Any:
        name = self.names.get(os.path.normcase(code.co_filename))
        if name is None:
            return sys.monitoring.DISABLE
        self.hits[f"{name}:{line}"].add(self.current)
        return None

    def pytest_runtest_logstart(self, nodeid: str, location: object) -> None:
        self.current = nodeid
        if not self.names:  # running a break, not recording
            faulthandler.dump_traceback_later(HANG_S, exit=True, file=sys.__stderr__ or 2)

    def pytest_runtest_logreport(self, report: Any) -> None:
        self.seconds[report.nodeid] = self.seconds.get(report.nodeid, 0.0) + report.duration
        if report.failed:
            self.failed.append(report.nodeid)


class OnlyThese:
    """Pytest plugin: run exactly these tests in this order (much faster than naming each on the command line)."""

    def __init__(self, tests: list[str]) -> None:
        self.rank = {t: i for i, t in enumerate(tests)}

    def pytest_collection_modifyitems(self, items: list[Any]) -> None:
        items[:] = sorted((i for i in items if i.nodeid in self.rank), key=lambda i: self.rank[i.nodeid])


def run_pytest(args: list[str], plugins: list[object] | None = None) -> int:
    import pytest

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return int(pytest.main(["-x", "-q", "-p", "no:cacheprovider", "--no-header", "--rootdir", str(ROOT), *args], plugins))


def judge(job: dict[str, Any]) -> dict[str, Any]:
    """Run the given tests against a changed module. Only a real test failure counts as caught."""
    module, path = sys.modules[job["module"]], SCRIPTS / f"{job['module']}.py"
    try:
        exec(compile(job["source"], str(path), "exec"), module.__dict__)  # noqa: S102
        rec = Recorder({})
        files = sorted({t.split("::")[0] for t in job["tests"]})
        code = run_pytest(files, [rec, OnlyThese(job["tests"])])
        if (code, bool(rec.failed)) not in ((0, False), (1, True)):
            return {"caught": False, "broken": f"pytest exit code {code}, failed tests: {rec.failed}"}
        return {"caught": bool(rec.failed), "failed": rec.failed}
    except Exception as exc:  # the break stops the module from loading
        return {"caught": True, "crash": repr(exc)}
    finally:
        faulthandler.cancel_dump_traceback_later()
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), module.__dict__)  # noqa: S102


def record(test_file: str) -> dict[str, Any]:
    rec, mon = Recorder({name: str(SCRIPTS / f"{name}.py") for name in MODULES}), sys.monitoring
    mon.use_tool_id(mon.COVERAGE_ID, "mutation_check")
    mon.register_callback(mon.COVERAGE_ID, mon.events.LINE, rec.on_line)
    mon.set_events(mon.COVERAGE_ID, mon.events.LINE)
    code = run_pytest([test_file, "-k", SKIP_SLOW], [rec])
    mon.set_events(mon.COVERAGE_ID, 0)
    return {"code": code, "hits": {k: sorted(v) for k, v in rec.hits.items()}, "seconds": rec.seconds}


def worker() -> None:
    os.environ.update(PRISM_METRICS="0", PYTHONDONTWRITEBYTECODE="1")
    os.chdir(ROOT)
    sys.path.insert(0, str(SCRIPTS))
    protocol = os.fdopen(os.dup(1), "w", encoding="utf-8")
    for name in MODULES:
        __import__(name)
    for raw in sys.stdin:
        job = json.loads(raw)
        protocol.write(json.dumps(record(job["record"]) if "record" in job else judge(job)) + "\n")
        protocol.flush()


# ---------------------------------------------------------------- driver
class Worker:
    def __init__(self) -> None:
        self.start()

    def start(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, __file__, "--worker"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
        )

    def ask(self, job: dict[str, Any]) -> dict[str, Any]:
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(json.dumps(job) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if line:
            return json.loads(line)
        self.proc.wait()
        self.start()
        return {"caught": True, "crash": "hang"}

    def stop(self) -> None:
        assert self.proc.stdin
        self.proc.stdin.close()
        self.proc.wait()


def ask_once(job: dict[str, Any]) -> dict[str, Any]:
    w = Worker()
    try:
        return w.ask(job)
    finally:
        w.stop()


def _survives_as_script(name: str, source: str) -> bool:
    """Start-up code only runs in a real process, so break a copy of the scripts folder and start that."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(shutil.copytree(SCRIPTS, Path(tmp) / "scripts", ignore=shutil.ignore_patterns("__pycache__")))
        (copy / f"{name}.py").write_text(source, encoding="utf-8", newline="\n")
        env = {**os.environ, "PRISM_SCRIPTS_DIR": str(copy), "PYTHONDONTWRITEBYTECODE": "1"}
        test = f"{TEST_FILES[0]}::test_runs_as_a_script[{name}]"
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", test]
        return subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, check=False).returncode == 0


def check(names: list[str]) -> list[str]:
    """Print a summary per module and return everything that is wrong."""
    with ThreadPoolExecutor(len(TEST_FILES)) as pool:
        recorded = list(pool.map(lambda path: ask_once({"record": path}), TEST_FILES))
    if any(r["code"] != 0 for r in recorded):
        return ["the tests fail before any break"]
    hits: dict[str, set[str]] = defaultdict(set)
    seconds: dict[str, float] = {}
    for r in recorded:
        seconds.update(r["seconds"])
        for line, ids in r["hits"].items():
            hits[line].update(ids)

    jobs: list[dict[str, Any]] = []
    for name in names:
        source = (SCRIPTS / f"{name}.py").read_text(encoding="utf-8")
        quick = [t for t in seconds if t.startswith(TEST_FILES[0])]
        jobs.append({"module": name, "source": source + "\n# harmless\n", "tests": quick, "where": "", "control": True})
        for m in mutants(source):
            if not MODULES[name] or m["where"] in MODULES[name]:
                reach = set().union(*(hits.get(f"{name}:{n}", set()) for n in range(m["line"], m["last"] + 1))) - {""}
                # A test that enters a rarely visited line just below the break is the likeliest to notice it.
                near_lines = [hits.get(f"{name}:{n}", set()) for n in range(m["line"], m["last"] + 5)]
                rarity = {t: min(len(ids) for ids in near_lines if t in ids) for t in reach}
                jobs.append({**m, "module": name, "tests": sorted(reach, key=lambda t: (rarity[t], seconds[t]))})
    todo: queue.Queue[dict[str, Any]] = queue.Queue()
    for job in jobs:
        todo.put(job)
    # Tests that already caught a break in the same function go first.
    catches: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)

    def drain() -> None:
        w = Worker()
        while True:
            try:
                job = todo.get_nowait()
            except queue.Empty:
                break
            if job["where"] == "<module>":
                job["caught"] = not _survives_as_script(job["module"], job["source"])
                continue
            near = catches[job["module"], job["where"]]
            order = sorted(job["tests"], key=lambda t: -near[t])  # stable: keeps the order above
            quick = [t for t in order if t.startswith(TEST_FILES[0])]
            job["caught"] = False
            for tests in (quick, [t for t in order if t not in quick]):  # most breaks never need the slow files
                if tests and not job["caught"]:
                    job.update(w.ask({"module": job["module"], "source": job["source"], "tests": tests}))
            near.update(job.get("failed", []))
        w.stop()

    threads = [threading.Thread(target=drain) for _ in range(WORKERS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    problems: list[str] = []
    for name in names:
        control, *mine = [j for j in jobs if j["module"] == name]
        if control["caught"] or "broken" in control:  # the check must be able to say "nobody noticed"
            problems.append(f"{name}: a harmless edit was reported as caught, so this result means nothing")
        problems += [f"{name}: could not judge a break: {j['broken']}" for j in mine if "broken" in j]
        missed = [j for j in mine if not j["caught"]]
        for j in missed:
            reach_text = f"{len(j['tests'])} tests reach it" if j["tests"] else "NO TEST REACHES IT"
            problems.append(f"{name}.py:{j['line']} {j['where']}: {j['old'][:150]}  ->  {j['new'][:150]}  ({reach_text})")
        crashed = sum("crash" in j for j in mine)
        print(f"{name}: {len(mine) - len(missed)} of {len(mine)} breaks caught ({crashed} by a hang or failed import)")
    return problems


def main() -> int:
    if sys.argv[1:2] == ["--worker"]:
        worker()
        return 0
    if sys.version_info < (3, 12):
        print("mutation_check needs Python 3.12+", file=sys.stderr)
        return 2
    problems = check(sys.argv[1:] or list(MODULES))
    print("\n".join(problems))
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
