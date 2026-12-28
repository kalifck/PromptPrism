"""Table tests for individual gate rules, router thresholds and call-site extraction (in-process, fast)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import prism_diff  # noqa: E402
import prism_gate  # noqa: E402
import prism_packet  # noqa: E402


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *args],
        cwd=repo, check=True, capture_output=True,
    )


def write(repo: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8", newline="\n")


def init(repo: Path, files: dict[str, str]) -> Path:
    write(repo, files)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    return repo


def errors_for(repo: Path) -> list[str]:
    return prism_gate.run_check(repo)[2]["errors"]


HANDLERS = [
    ("pass", True), ("...", True), ("continue", True), ("return", True), ("return None", True), ("return []", True),
    ("return {}", True), ("return ''", True), ("return 0", True), ("return False", True),
    ("return [1]", False), ("return {'a': 1}", False), ("return True", False), ("return 5", False),
    ("log(1)", False), ("raise", False), ("x = log(1)\n            return x", False),
]


@pytest.mark.parametrize(("body", "silent"), HANDLERS)
def test_which_handlers_count_as_silent(tmp_path: Path, body: str, silent: bool) -> None:
    write(tmp_path, {"a.py": f"def f(log):\n    for _ in range(2):\n        try:\n            log(0)\n        except Exception:\n            {body}\n"})
    info = {"added": set(range(1, 9)), "old_path": None, "base_ref": None}
    errors: list[str] = []
    prism_gate._check_python_file(tmp_path, "a.py", info, lambda: None, dict(prism_gate.DEFAULT_CFG), errors, [])
    assert errors == (["a.py:5: [LAZY_FALLBACK] silent broad/bare except"] if silent else [])


@pytest.mark.parametrize(("body", "stub"), [
    ("pass", True), ("...", True), ("raise NotImplementedError", True), ("'''doc'''\n    pass", True),
    ("return 1", False), ("raise ValueError(1)", False), ("'''doc'''\n    return 1", False),
])
def test_which_functions_count_as_stubs(tmp_path: Path, body: str, stub: bool) -> None:
    write(tmp_path, {"a.py": f"def f():\n    {body}\n"})
    info = {"added": {1, 2, 3}, "old_path": None, "base_ref": None}
    errors: list[str] = []
    prism_gate._check_python_file(tmp_path, "a.py", info, lambda: None, dict(prism_gate.DEFAULT_CFG), errors, [])
    assert bool(errors) is stub


@pytest.mark.parametrize(("before", "after", "code"), [
    (0, 851, "GRAVITY"), (0, 850, "WARN:GRAVITY"), (0, 650, ""), (0, 651, "WARN:GRAVITY"), (700, 700, ""), (700, 690, ""), (700, 701, "WARN:GRAVITY"),
    (900, 925, ""), (900, 926, "WARN:GRAVITY"), (900, 980, "WARN:GRAVITY"), (900, 981, "GRAVITY"), (900, 860, ""),
])
def test_size_limits(tmp_path: Path, before: int, after: int, code: str) -> None:
    init(tmp_path, {"seed.txt": "x\n", **({"a.py": "x = 1\n" * before} if before else {})})
    write(tmp_path, {"a.py": "y = 1\n" + "x = 1\n" * (after - 1)})
    _, _, summary = prism_gate.run_check(tmp_path)
    found = [*summary["errors"], *summary["warnings"]]
    assert [f.split("[")[1].split("]")[0] for f in found] == ([code] if code else [])


def test_forbidden_patterns_exclusions_and_bad_regex(tmp_path: Path) -> None:
    rule = {"pattern": "eval", "exclude": ["ok.py"], "message": "no eval"}
    init(tmp_path, {".agents/prism_gate.json": json.dumps({"forbidden_patterns": [rule]}), "ok.py": "a = 1\n", "bad.py": "a = 1\n"})
    write(tmp_path, {"ok.py": "a = eval\n", "bad.py": "a = eval\n"})
    assert errors_for(tmp_path) == ["bad.py:1: [HOT_PATH] no eval"]
    write(tmp_path, {".agents/prism_gate.json": json.dumps({"forbidden_patterns": [{"pattern": "("}]})})
    assert all("[CONFIG]" in e for e in errors_for(tmp_path))


def test_scope_file_formats(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRISM_METRICS", "0")
    repo = init(tmp_path / "r", {"a.py": "a = 1\n", "b.py": "b = 1\n", "c.py": "c = 1\n"})
    write(repo, {"a.py": "a = 2\n", "b.py": "b = 2\n", "c.py": "c = 2\n"})
    for text, want in (("SCOPE: a.py, b.py\nc.py\n", 0), ("SCOPE: a.py, b.py\n# c.py\n", 1), ("a.py\nb.py\n", 1)):
        write(tmp_path, {"scope.txt": text})
        assert prism_gate.main(["--root", str(repo), "--check", "--scope-file", str(tmp_path / "scope.txt")]) == want
    assert "c.py:1: [SCOPE]" in capsys.readouterr().out


def test_errors_and_unverified_are_both_reported(tmp_path: Path) -> None:
    init(tmp_path, {"a.py": "a = 1\n"})
    write(tmp_path, {"a.py": "def f(:\n", ".agents/prism_gate.json": "{"})
    out, rc, _ = prism_gate.run_check(tmp_path)
    assert rc == 1 and "[SYNTAX]" in out and "UNVERIFIED: .agents/prism_gate.json" in out


# ---------------------------------------------------------------- diff collection
def test_staged_rename_keeps_history_and_breaks_old_importers(tmp_path: Path) -> None:
    init(tmp_path, {"a.py": "def f():\n    return 1\n", "use.py": "import a\n", "old.txt": "one\ntwo\nthree\n"})
    git(tmp_path, "mv", "a.py", "b.py")
    git(tmp_path, "mv", "old.txt", "new.txt")
    diff = prism_diff.collect_diff(tmp_path)
    assert diff.removed == {"a.py": "b.py", "old.txt": "new.txt"}
    assert diff.changes["b.py"]["old_path"] == "a.py" and diff.changes["b.py"]["added"] == set()
    assert diff.other == {"new.txt"} and not diff.problems
    assert errors_for(tmp_path) == ["use.py:1: [BROKEN_CALLER] imports deleted a.py"]


def test_merge_conflict_and_git_failure_are_problems(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    init(tmp_path, {"a.py": "a = 1\n"})
    git(tmp_path, "checkout", "-qb", "other")
    write(tmp_path, {"a.py": "a = 2\n"})
    git(tmp_path, "commit", "-qam", "two")
    git(tmp_path, "checkout", "-q", "main")
    write(tmp_path, {"a.py": "a = 3\n"})
    git(tmp_path, "commit", "-qam", "three")
    with pytest.raises(subprocess.CalledProcessError):
        git(tmp_path, "merge", "other")
    _, rc, _ = prism_gate.run_check(tmp_path)
    assert rc != 0
    real = prism_diff.git
    monkeypatch.setattr(prism_diff, "git", lambda root, *a: (128, "fatal: boom") if a[0] == "diff" else real(root, *a))
    assert prism_diff.collect_diff(tmp_path).problems == ["git diff failed: fatal: boom"]
    monkeypatch.setattr(prism_diff, "_added_lines_by_section", lambda patch: [])
    monkeypatch.setattr(prism_diff, "git", real)
    assert "could not be matched" in prism_diff.collect_diff(tmp_path).problems[0]


# ---------------------------------------------------------------- router and packet
def route(repo: Path, *files: str, phase: str = "pre") -> tuple[int, str]:
    res = prism_packet.compute_route(repo, files=list(files) or None, phase=phase)
    assert res["subagents_cap"] == res["tier"]
    return res["tier"], " | ".join(res["reasons"])


def test_router_file_count_and_language(tmp_path: Path) -> None:
    names = [f"m{i}.py" for i in range(6)]
    init(tmp_path, {**dict.fromkeys(names, "x = 1\n"), "a.js": "var a = 1;\n", "tests/test_m.py": "def test_a():\n    assert 1 + 1\n"})
    assert route(tmp_path, *names[:2]) == (0, "")
    assert route(tmp_path, *names[:2], "tests/test_m.py") == (0, "")
    assert route(tmp_path, *names[:3]) == (1, "3 prod files (3-5)")
    assert route(tmp_path, *names[:5]) == (1, "5 prod files (3-5)")
    assert route(tmp_path, *names) == (2, "6 prod files (>=6)")
    assert route(tmp_path, "m0.py", "a.js") == (2, "cross-language change")


@pytest.mark.parametrize(("callers", "tier", "text"), [(2, 0, ""), (3, 1, "chokepoint core.py (fan_in=3)"), (5, 2, "high chokepoint core.py (fan_in=5)")])
def test_router_fan_in(tmp_path: Path, callers: int, tier: int, text: str) -> None:
    users = {f"tests/test_u{i}.py": "import core\n" for i in range(callers)}
    init(tmp_path, {"core.py": "x = 1\n", "conftest.py": "import sys\nsys.path.insert(0, '.')\n", **users})
    assert route(tmp_path, "core.py") == (tier, text)


def test_router_config_safety_and_missing_tests(tmp_path: Path) -> None:
    cfg = {"critical_files": ["pay/**"], "hot_paths": ["hot/**"]}
    init(tmp_path, {
        ".agents/prism_gate.json": json.dumps(cfg), "pay/a.py": "x = 1\n", "hot/b.py": "x = 1\n",
        "safety_rules.py": "x = 1\n", "lone.py": "x = 1\n", "user.py": "import lone\n",
    })
    assert route(tmp_path, "pay/a.py") == (2, "critical/safety file pay/a.py")
    assert route(tmp_path, "hot/b.py") == (1, "hot-path file hot/b.py")
    assert route(tmp_path, "safety_rules.py")[0] == 2
    assert route(tmp_path, "lone.py") == (1, "0 test oracles for lone.py")


@pytest.mark.parametrize(("before", "after", "tier", "text"), [
    (100, 180, 0, ""), (100, 181, 1, "gravity delta a.py +81"), (660, 685, 0, ""), (660, 686, 1, "gravity delta a.py +26"),
    (900, 981, 2, "monolith a.py grew +81"),
])
def test_router_growth_after_editing(tmp_path: Path, before: int, after: int, tier: int, text: str) -> None:
    init(tmp_path, {"a.py": "x = 1\n" * before})
    write(tmp_path, {"a.py": "x = 1\n" * after})
    got_tier, reasons = route(tmp_path, phase="post")
    assert got_tier == tier and (text in reasons if text else not reasons)


def test_callsites_and_neighbourhood(tmp_path: Path) -> None:
    init(tmp_path, {
        "dep.py": "x = 1\n", "core.py": "import dep\n\n\ndef compute(a):\n    return a\n\n\ndef _hidden():\n    return 1\n",
        "one.py": "from core import compute\n# compute(0)\ny = compute(1)\nz = compute(2)\n", "two.py": "import core\n", "alone.py": "def solo():\n    return 1\n",
        "AGENTS.md": "# Spine\nplain line\n- MUST keep units in mm\n",
    })
    assert prism_packet.render_callsites(tmp_path, ["core.py"])[0].splitlines()[1:] == ["one.py:3: y = compute(1)", "one.py:4: z = compute(2)"]
    assert len(prism_packet.render_callsites(tmp_path, ["core.py"], max_lines=1)[0].splitlines()) == 2
    assert "no direct call expressions" in prism_packet.render_callsites(tmp_path, ["core.py::_hidden"])[0]
    assert "0 1-hop callers" in prism_packet.render_callsites(tmp_path, ["alone.py"])[0]
    assert prism_packet.render_callsites(tmp_path, ["missing.py"])[0] == "CALLSITES: (none)"
    packet, rc = prism_packet.render_packet(tmp_path, ["core.py"])
    assert rc == 0 and "Callers (2): one.py, two.py\nDeps (1): dep.py" in packet
    assert packet.index("MUST keep units") < packet.index("plain line") and packet.count("MUST keep units") == 1
    assert prism_packet.render_packet(tmp_path, [])[1] == prism_packet.render_packet(tmp_path, ["missing.py"])[1] == 2


def test_packet_includes_configured_stub_command(tmp_path: Path) -> None:
    write(tmp_path, {"stubs.py": "print('STUB-OUTPUT')\n", "core.py": "x = 1\n"})
    exe = Path(sys.executable).as_posix()
    write(tmp_path, {".agents/prism_gate.json": json.dumps({"skeleton_cmd": f"{exe} stubs.py"})})
    assert "## Repo Contract Stubs\nSTUB-OUTPUT" in prism_packet.render_packet(tmp_path, ["core.py"])[0]
