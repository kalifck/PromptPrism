"""One small case per rule branch, called directly (no Git, no processes unless the rule needs them).

`tests/mutation_check.py` breaks the safety code at every branch; these cases are what notices.
"""

from __future__ import annotations

import ast
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(os.environ.get("PRISM_SCRIPTS_DIR", ROOT / "scripts"))  # mutation_check points this at a broken copy
sys.path.insert(0, str(ROOT / "scripts"))

import bb_test  # noqa: E402
import prism_diff  # noqa: E402
import prism_gate  # noqa: E402
import prism_packet  # noqa: E402
import repo_graph  # noqa: E402

CFG = prism_gate.DEFAULT_CFG


def write(repo: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8", newline="\n")


def info(added: set[int], **kw: Any) -> dict[str, Any]:
    return {"added": added, "old_path": None, "base_ref": None, "untracked": False, **kw}


def lint(root: Path, source: str, *, rel: str = "a.py", added: set[int] | None = None, cfg: dict[str, Any] | None = None) -> list[str]:
    """Run the Python file rules on `source`; findings come back as `line RULE detail`."""
    write(root, {rel: source})
    errors: list[str] = []
    warnings: list[str] = []

    def graph() -> repo_graph.RepoGraph:
        g = repo_graph.RepoGraph(root=root, use_cache=False)
        g.build()
        return g

    lines = set(range(1, source.count("\n") + 1)) if added is None else added
    prism_gate._check_python_file(root, rel, info(lines), graph, {**CFG, **(cfg or {})}, errors, warnings)
    return [e.split(":", 1)[1] for e in errors] + [w.split(":", 1)[1] for w in warnings]


# ---------------------------------------------------------------- one Python file
def test_todo_and_escape_markers(tmp_path: Path) -> None:
    src = "x = 1  # TODO later\ny = 2  # TODO old\n"
    todo = "[WARN:LAZY_FALLBACK] placeholder/TODO marker added"
    assert lint(tmp_path, src, added={1}) == [f"1: {todo}"]
    assert lint(tmp_path, src, rel="test_a.py", added={1}) == []
    assert lint(tmp_path, "x = 1  # TODO no newline at the end", added={1}) == [f"1: {todo}"]
    escape = "x = 1  # prism: allow-silent why\ny = 1  # prism: allow-test-edit\n"
    assert lint(tmp_path, escape, added={2, 99}) == ["2: [WARN:ESCAPE] a check is switched off here"]
    assert len(lint(tmp_path, escape)) == 2


def test_semicolons_are_judged_harder_near_the_size_cap(tmp_path: Path) -> None:
    assert lint(tmp_path, "a = 1; b = 2\n") == ["1: [WARN:ANTI_GOLF] semicolon-packed statements"]
    assert lint(tmp_path, "a = 1; b = 2; c = 3\n") == ["1: [ANTI_GOLF] 3 semicolon-packed statements"]
    assert lint(tmp_path, "a = 1; b = 2\nc = ';;'\n", added={2}) == []
    # soft limit 650: "near" starts at 600 lines (`split` counts the empty string after the last newline)
    assert lint(tmp_path, "a = 1; b = 2\n" + "x = 1\n" * 597, added={1})[0].startswith("1: [WARN:ANTI_GOLF]")
    assert lint(tmp_path, "a = 1; b = 2\n" + "x = 1\n" * 598, added={1})[0].startswith("1: [ANTI_GOLF]")


def test_syntax_errors_name_the_line(tmp_path: Path) -> None:
    assert lint(tmp_path, "x = 1\ndef f(:\n")[0].startswith("2: [SYNTAX]")
    assert lint(tmp_path, "x = (\n")[0].startswith("1: [SYNTAX]")


@pytest.mark.parametrize(("source", "rel", "want"), [
    ("from dep import f, LIMIT\n", "a.py", []),
    ("from dep import ghost\n", "a.py", ["1: [LOCAL_IMPORT] 'ghost' not found in dep.py"]),
    ("from dep import *\n", "a.py", []),
    ("from lazy import anything\n", "a.py", []),
    ("from os import path\nfrom not_installed import x\n", "a.py", []),
    ("try:\n    from dep import ghost\nexcept ImportError:\n    ghost = None\nfrom dep import f\n", "a.py", []),
    ("from pkg import mod, sub, NAME\n", "a.py", []),
    ("from pkg import ghost\n", "a.py", ["1: [LOCAL_IMPORT] 'ghost' not found in pkg/__init__.py"]),
    ("from self_ref import ghost\n", "self_ref.py", []),
    ("import dep\n", "a.py", []),
])
def test_local_imports(tmp_path: Path, source: str, rel: str, want: list[str]) -> None:
    write(tmp_path, {
        "dep.py": "LIMIT = 1\n\n\ndef f():\n    return 1\n", "lazy.py": "def __getattr__(name):\n    return name\n",
        "pkg/__init__.py": "NAME = 1\n", "pkg/mod.py": "x = 1\n", "pkg/sub/__init__.py": "",
    })
    assert lint(tmp_path, source, rel=rel) == want


def test_old_imports_are_not_reported(tmp_path: Path) -> None:
    write(tmp_path, {"dep.py": "x = 1\n"})
    assert lint(tmp_path, "from dep import ghost\ny = 1\n", added={2}) == []


CLASS = "class A{}:\n    {}def f(self):\n        {}\n"


@pytest.mark.parametrize(("bases", "decorator", "body", "stub"), [
    ("", "", "pass", True), ("(Base)", "", "...", True), ("(Protocol)", "", "...", False), ("(abc.ABC)", "", "pass", False),
    ("", "@abstractmethod\n    ", "...", False), ("", "@overload\n    ", "...", False), ("", "@cached\n    ", "...", True),
    ("", "", "return 1", False),
])
def test_method_stubs(tmp_path: Path, bases: str, decorator: str, body: str, stub: bool) -> None:
    src = CLASS.format(bases, decorator, body)
    where = 3 if decorator else 2
    assert lint(tmp_path, src) == ([f"{where}: [LAZY_FALLBACK] empty/NotImplementedError stub in 'f'"] if stub else [])
    assert lint(tmp_path, src, added={1}) == [] == lint(tmp_path, src, rel="a.pyi") == lint(tmp_path, src, rel="tests/a.py")
    assert lint(tmp_path, "class A:\n    x: int = 1\n    pass\n") == []


def test_function_stubs_and_overloads(tmp_path: Path) -> None:
    assert lint(tmp_path, "@overload\ndef f(): ...\n") == []
    assert lint(tmp_path, "@cached\ndef f(): ...\n") == ["2: [LAZY_FALLBACK] empty/NotImplementedError stub in 'f'"]
    assert lint(tmp_path, "def f(): ...\nx = 1\n", added={2}) == [] == lint(tmp_path, "def f(): ...\n", rel="a.pyi")
    assert lint(tmp_path, "def f(): ...\n", rel="tests/a.py") == []
    assert lint(tmp_path, "def f():\n    pass\n    pass\n") == []


TRY = "try:\n    go()\nexcept {}:\n    {}\n"


@pytest.mark.parametrize(("handled", "body", "silent"), [
    ("BaseException", "pass", True), ("(KeyError, Exception)", "pass", True), ("(KeyError, OSError)", "pass", False),
    ("builtins.Exception", "pass", True), ("RequestException", "pass", False), ("AssertionError", "pass", True),
    ("Exception", "1", False), ("Exception", "x = None\n    pass", True), ("Exception", "x = go()\n    pass", False),
    ("Exception", "x.y = None\n    pass", False), ("Exception", "x: int = 1\n    pass", False), ("Exception", "x = None", False),
])
def test_silent_handlers(tmp_path: Path, handled: str, body: str, silent: bool) -> None:
    assert bool(lint(tmp_path, TRY.format(handled, body))) is silent


@pytest.mark.parametrize(("body", "silent"), [
    ("return ()", True), ("return other", False), ("x = None\n        return x", True), ("return -1", False), ("return set()", False), ("return 0.5", False),
])
def test_silent_returns(tmp_path: Path, body: str, silent: bool) -> None:
    assert bool(lint(tmp_path, f"def f():\n    try:\n        go()\n    except Exception:\n        {body}\n")) is silent


def test_handlers_only_count_when_touched_and_unmarked(tmp_path: Path) -> None:
    bare = "x = 1\ntry:\n    go()\nexcept:\n    pass\ny = 1\n"
    assert lint(tmp_path, bare, added={1, 2, 3, 6}) == []
    assert lint(tmp_path, bare, added={5}) == ["4: [LAZY_FALLBACK] silent broad/bare except"] == lint(tmp_path, bare, added={4})
    for old, new in (("except:", "except:  # prism: allow-silent ok"), ("pass", "pass  # prism: allow-silent ok"), ("    go()", "    go()  # prism: allow-silent ok")):
        assert lint(tmp_path, bare.replace(old, new), added={4, 5}) in ([], [f"{4 if ':' in old else 5}: [WARN:ESCAPE] a check is switched off here"])
    assert lint(tmp_path, bare.replace("y = 1", "y = 1  # prism: allow-silent"), added={5}) != []
    assert lint(tmp_path, bare.replace("try:", "try:  # prism: allow-silent"), added={5}) != []


@pytest.mark.parametrize(("item", "found"), [
    ("suppress(Exception)", True), ("contextlib.suppress(KeyError, Exception)", True), ("suppress(KeyError)", False),
    ("suppress()", False), ("retry(Exception)", False), ("lock", False), ("lock, suppress(BaseException)", True),
])
def test_suppress(tmp_path: Path, item: str, found: bool) -> None:
    src = f"x = 1\nwith {item}:\n    go()\ny = 1\n"
    assert lint(tmp_path, src) == (["2: [LAZY_FALLBACK] suppress() hides every error"] if found else [])
    assert lint(tmp_path, src, added={1, 3, 4}) == []
    if found:
        assert lint(tmp_path, src.replace("x = 1", "x = 1  # prism: allow-silent"), added={2}) == []
        assert lint(tmp_path, src.replace("go()", "go()  # prism: allow-silent"), added={2}) != []
        assert lint(tmp_path, f"async def f():\n    async with {item}:\n        go()\n") != []


WEAK = [
    ("assert True", "trivial constant assertion"), ("assert 1", "trivial constant assertion"), ("assert 'text'", "trivial constant assertion"),
    ("assert not False", "trivial constant assertion"), ("assert (x == 1, 'm')", "trivial constant assertion"),
    ("assert x or True", "trivial constant assertion"), ("assert f(x) or True", "trivial constant assertion"),
    ("assert x == x", "asserts a value against itself"), ("assert x is x", "asserts a value against itself"),
    ("assert x <= x", "asserts a value against itself"), ("assert x >= x", "asserts a value against itself"),
    ("self.assertTrue(True)", "trivial constant assertTrue"), ("self.assertEqual(x, x)", "asserts a value against itself"),
    ("self.assertEqual(1, 1, 'm')", "asserts a value against itself"),
    ("assert False", ""), ("assert 0", ""), ("assert ()", ""), ("assert x and True", ""), ("assert not True", ""), ("assert not x", ""), ("assert -1 + x", ""),
    ("assert -x", ""), ("assert x", ""), ("assert x == y", ""), ("assert x != x", ""), ("assert x < x", ""), ("assert x == y == 1", ""),
    ("self.assertTrue(x)", ""), ("self.assertTrue()", ""), ("self.assertEqual(x, y)", ""), ("self.fail(True)", ""), ("self.check(x, x)", ""),
    ("x = True", ""), ("print()", ""),
]


@pytest.mark.parametrize(("line", "why"), WEAK)
def test_assertions_that_cannot_fail(tmp_path: Path, line: str, why: str) -> None:
    src = f"def test_a(self, x, y):\n    {line}\n"
    assert lint(tmp_path, src, rel="test_a.py") == ([f"2: [TEST_WEAKEN] {why}"] if why else [])
    assert lint(tmp_path, src, rel="test_a.py", added={1}) == []
    assert lint(tmp_path, src) == []


def test_comparing_two_calls_is_only_a_warning(tmp_path: Path) -> None:
    for line in ("assert f(x) == f(x)", "self.assertEqual(f(x), f(x))"):
        assert lint(tmp_path, f"def test_a(self):\n    {line}\n", rel="test_a.py") == [
            "2: [WARN:TEST_WEAKEN] asserts a call against itself (only proves determinism)"]


DISABLED = [
    ("import pytest\npytestmark = pytest.mark.skip\n", 2, "newly added skip/xfail (pytest.mark.skip)"),
    ("@mark.xfail\ndef test_a(): go()\n", 1, "newly added skip/xfail (mark.xfail)"),
    ("def test_a(self):\n    self.skipTest('x')\n", 2, "newly added skip/xfail (self.skipTest)"),
    ("def test_a():\n    pytest.xfail('x')\n", 2, "newly added skip/xfail (pytest.xfail)"),
    ("from unittest import skip as off\n@off('x')\ndef test_a(): go()\n", 2, "newly added skip/xfail (off)"),
    ("from pytest import xfail\n@xfail\ndef test_a(): go()\n", 2, "newly added skip/xfail (xfail)"),
    ("from unittest import SkipTest\ndef test_a():\n    raise SkipTest\n", 3, "newly added skip/xfail (SkipTest)"),
    ("@pytest.mark.skipif(1, reason='x')\ndef test_a(): go()\n", 1, "skip condition that always holds"),
    ("@unittest.skipIf(True, 'x')\ndef test_a(): go()\n", 1, "skip condition that always holds"),
    ("@unittest.skipUnless(False, 'x')\ndef test_a(): go()\n", 1, "skip condition that always holds"),
    ("__test__ = False\n", 1, "hides tests from pytest"), ("collect_ignore = ['a.py']\n", 1, "hides tests from pytest"),
    ("collect_ignore_glob = ['*.py']\n", 1, "hides tests from pytest"), ("test_a.__test__ = False\n", 1, "hides tests from pytest"),
    ("def test_a():\n    return\n    assert go()\n", 2, "return makes the rest of the test unreachable"),
    ("async def test_a():\n    return\n    assert go()\n", 2, "return makes the rest of the test unreachable"),
    ("def test_a():\n    if True:\n        pytest.skip('x')\n", 3, "newly added skip/xfail (pytest.skip)"),
    ("def test_a():\n    if win:\n        go()\n    pytest.skip('x')\n", 4, "newly added skip/xfail (pytest.skip)"),
]


@pytest.mark.parametrize(("source", "line", "why"), DISABLED)
def test_disabled_tests(tmp_path: Path, source: str, line: int, why: str) -> None:
    assert lint(tmp_path, source, rel="test_a.py") == [f"{line}: [TEST_WEAKEN] {why}"]
    assert lint(tmp_path, source, rel="test_a.py", added={9}) == []
    marked = source.split("\n")
    marked[line - 1] += "  # prism: allow-test-edit"
    assert lint(tmp_path, "\n".join(marked), rel="test_a.py") == [f"{line}: [WARN:ESCAPE] a check is switched off here"]


@pytest.mark.parametrize("source", [
    "@pytest.mark.skipif(win, reason='x')\ndef test_a(): go()\n", "@unittest.skipUnless(win, 'x')\ndef test_a(): go()\n",
    "@unittest.skipUnless(True, 'x')\ndef test_a(): go()\n", "@pytest.mark.skipif(False, reason='x')\ndef test_a(): go()\n",
    "__test__ = True\n", "other = False\n", "from tools import skip\nskip()\n", "from pytest import raises\nraises(KeyError)\n", "rows.skip()\n",
    "def test_a():\n    go()\n    return\n", "def helper():\n    return\n    go()\n", "@pytest.mark.skipif()\ndef test_a(): go()\n", "retry(True)\n",
])
def test_normal_test_code_is_quiet(tmp_path: Path, source: str) -> None:
    assert lint(tmp_path, source, rel="test_a.py") == []


def test_a_conditional_skip_is_only_a_warning(tmp_path: Path) -> None:
    src = "def test_a():\n    if win:\n        pytest.skip('x')\n    go()\n"
    assert lint(tmp_path, src, rel="test_a.py") == ["3: [WARN:TEST_WEAKEN] newly added skip/xfail (pytest.skip)"]


LOOP = "import re\n{} rows:\n    x = {}\ny = re.compile('b')\n"


@pytest.mark.parametrize(("head", "expr", "want"), [
    ("for r in", "re.compile('a')", "3: [HOT_PATH] re.compile() inside loop"), ("while", "re.compile('a')", "3: [HOT_PATH] re.compile() inside loop"),
    ("for r in", "json.loads(r)", "3: [WARN:HOT_PATH] json.loads() inside loop"), ("for r in", "re.escape(r)", ""), ("for r in", "a.b.c()", ""),
    ("for r in", "go()", ""), ("for r in", "re.compile", ""), ("with", "re.compile('a')", ""),
])
def test_hot_paths(tmp_path: Path, head: str, expr: str, want: str) -> None:
    src = LOOP.format(head, expr)
    assert lint(tmp_path, src, rel="hot/a.py", cfg={"hot_paths": ["hot/**"]}) == ([want] if want else [])
    assert lint(tmp_path, src, rel="hot/a.py", cfg={"hot_paths": ["hot/**"]}, added={1}) == []
    assert lint(tmp_path, src, rel="cold/a.py", cfg={"hot_paths": ["hot/**"]}) == [] == lint(tmp_path, src, rel="hot/a.py")


def test_forbidden_patterns(tmp_path: Path) -> None:
    rules: list[Any] = ["not a rule", {"message": "no pattern"}, {"pattern": "bad"}, {"pattern": "("}, {"pattern": "worse", "message": "no"}]
    assert lint(tmp_path, "bad = 1\nbad = worse\n", added={2}, cfg={"forbidden_patterns": rules}) == [
        "2: [HOT_PATH] forbidden pattern",
        "0: [CONFIG] invalid forbidden pattern '(' (missing ), unterminated subpattern at position 0)",
        "2: [HOT_PATH] no",
    ]
    assert lint(tmp_path, "bad = 1\n", cfg={"forbidden_patterns": None}) == []


def test_js_skips_and_missing_files(tmp_path: Path) -> None:
    write(tmp_path, {"a.test.js": "it.only('x')\nit.skip('y')\nit('z')\n"})
    errors: list[str] = []
    prism_gate._check_js_tests(tmp_path, "a.test.js", {2, 3}, errors)
    assert errors == ["a.test.js:2: [TEST_WEAKEN] newly added skip/only"]
    assert prism_gate._module_exports(tmp_path / "gone.py") == (set(), True)
    prism_gate._check_python_file(tmp_path, "gone.py", info({1}), lambda: None, dict(CFG), errors, [])
    assert len(errors) == 1


@pytest.mark.parametrize(("rel", "before", "after", "strict", "want"), [
    ("a.py", 850, 851, False, "[GRAVITY] LOC ceiling exceeded (851 > 850)"), ("a.js", 0, 651, False, "[GRAVITY] LOC ceiling exceeded (651 > 650)"),
    ("a.js", 0, 501, False, "[WARN:GRAVITY] LOC over soft budget (501/500, +501)"), ("a.js", 0, 500, False, ""),
    ("a.py", 900, 925, True, ""), ("a.py", 900, 926, True, "[GRAVITY] monolith grew +26 LOC (900->926); extract a helper"),
    ("test_a.py", 0, 900, False, ""), ("a.rs", 0, 900, False, ""), ("gone.py", 0, 0, False, ""),
])
def test_size_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rel: str, before: int, after: int, strict: bool, want: str) -> None:
    if after:
        write(tmp_path, {rel: "x\n" * after})
    monkeypatch.setattr(prism_gate, "_head_text", lambda *a: "x\n" * before)
    found: list[str] = []
    meta = info(set(), **({"old_path": rel, "base_ref": "HEAD"} if before else {}))
    prism_gate._check_gravity(tmp_path, rel, meta, dict(CFG), strict, found, found)
    assert found == ([f"{rel}:1: {want}"] if want else [])


# ---------------------------------------------------------------- analyzers
class Tools:
    """Stand-ins for installed analyzers: `replies[name] = (exit code, stdout, stderr)`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **replies: tuple[int, str, str]) -> None:
        self.replies = replies
        self.old = ""
        self.calls: list[list[str]] = []
        monkeypatch.setattr(prism_gate.shutil, "which", lambda name: name if name in replies else None)
        monkeypatch.setattr(prism_gate.subprocess, "run", self.run)

    def run(self, cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append(cmd)
        if "--stdin-filename" in cmd:
            return subprocess.CompletedProcess(cmd, 1, self.old, "")
        return subprocess.CompletedProcess(cmd, *self.replies[cmd[0]])


def test_crash_reason_and_ruff_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def reason(out: Any, err: Any) -> str:
        return prism_gate._crash_reason(subprocess.CompletedProcess([], 9, out, err))

    assert (reason("a\n\nb\nc", None), reason(None, "err"), reason(None, None)) == ("a / b", "err", "exit 9")
    configured = []
    for name, text in (("ruff.toml", ""), (".ruff.toml", ""), ("pyproject.toml", "[tool.ruff]\n"), ("pyproject.toml", "[project]\n"), ("x", "")):
        root = tmp_path / str(len(configured))
        write(root, {name: text})
        tools = Tools(monkeypatch, ruff=(0, "", ""))
        assert prism_gate._run_ruff_delta(root, ["a.py"], {}, [], []) == "ruff:ok"
        configured.append("--isolated" not in tools.calls[0])
    assert configured == [True, True, True, False, False]


def test_ruff_reports_only_new_problems(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def run(now: str, old: str, added: set[int], **kw: Any) -> list[int]:
        tools = Tools(monkeypatch, ruff=(1, now, ""))
        tools.old = old
        errors: list[str] = []
        assert prism_gate._run_ruff_delta(tmp_path, ["a.py"], {"a.py": info(added, **kw)}, errors, []) == "ruff:checked"
        return [int(e.split(":")[1]) for e in errors]

    monkeypatch.setattr(prism_gate, "_head_text", lambda root, rel, ref: "old source" if rel else None)
    known = {"old_path": "a.py", "base_ref": "HEAD"}
    two = "a.py:1:1: F841 x\na.py:5:1: F841 x\nnoise\n"
    one = "a.py:1:1: F841 x\n"
    assert run(two, one, {5}, **known) == [1, 5]  # count grew by one: the touched line, and the first unexplained one
    assert run(two, two, {5}, **known) == []  # same count as before: nothing new
    assert run(two, one, set(), **known) == [1]
    assert run(two, one, {1}, **known) == [1]
    assert run(two, two, {5}) == [1, 5]  # a new file has no old problems
    assert run("a.py:1:1: F821 undefined\n", "a.py:1:1: F821 undefined\n", set(), **known) == [1]  # always reported


def test_crashed_tools_are_tagged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Tools(monkeypatch, ruff=(2, "", "x"), ty=(2, "", "x"), pyrefly=(1, "x", ""))
    problems: list[str] = []
    assert prism_gate._run_ruff_delta(tmp_path, ["a.py"], {}, [], problems) == "ruff:failed"
    assert [prism_gate._run_py_types(tmp_path, ["a.py"], {}, p, CFG, [], [], problems) for p in ("ty", "pyrefly")] == ["ty:failed", "pyrefly:failed"]
    assert problems == ["ruff crashed: x", "ty crashed: x", "pyrefly crashed: x"]


def test_missing_tools_are_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Tools(monkeypatch)
    assert prism_gate._run_ruff_delta(tmp_path, ["a.py"], {}, [], []) == "ruff:missing"
    assert [prism_gate._run_py_types(tmp_path, ["a.py"], {}, p, CFG, [], [], []) for p in ("ty", "pyrefly")] == ["ty:missing", "pyrefly:missing"]
    assert [prism_gate._run_py_types(tmp_path, [], {}, p, CFG, [], [], []) for p in ("ty", "pyrefly")] == ["ty:skip", "pyrefly:skip"]
    assert prism_gate._run_ruff_delta(tmp_path, [], {}, [], []) == "ruff:skip"
    assert prism_gate._run_js_analyzers(tmp_path, [], {}, "ts-check", [], [], []) == []
    assert prism_gate._run_js_analyzers(tmp_path, ["a.js"], {}, "ts-check", [], [], []) == ["ts:skip(no-tsconfig)"]


@pytest.mark.parametrize("tool", ["ty", "pyrefly"])
def test_type_errors_near_the_edit_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tool: str) -> None:
    ty = "junk\n" + "".join(f"a.py:{n}:1: error[bad] m\n" for n in range(1, 8))
    pyrefly = json.dumps({"errors": ["junk", *({"path": "a.py", "line": n, "description": "m"} for n in range(1, 8))]})
    Tools(monkeypatch, ty=(1, ty, ""), pyrefly=(1, f"log line {pyrefly}", ""))
    errors: list[str] = []
    warnings: list[str] = []
    assert prism_gate._run_py_types(tmp_path, ["a.py"], {"a.py": info({4})}, tool, CFG, errors, warnings, []) == f"{tool}:checked"
    tag = "TY:bad" if tool == "ty" else "PYREFLY"
    assert errors == [f"a.py:{n}: [{tag}] m" for n in (3, 4, 5)]
    assert warnings == [f"a.py:{n}: [WARN:{tag}] m" for n in (1, 2, 6, 7)]


def test_type_checker_command_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"base.json": "{}", "plain/a.py": "", "plain/b.py": "", "pkg/__init__.py": "", "pkg/a.py": "", "top.py": ""})
    line_free = json.dumps({"errors": [{"path": "a.py", "name": "no line"}]})
    tools = Tools(monkeypatch, ty=(1, "new.py:9:1: error[x] m\n", ""), pyrefly=(1, line_free, ""))
    errors: list[str] = []
    prism_gate._run_py_types(tmp_path, ["pkg/a.py", "plain/a.py", "plain/b.py", "top.py"], {"new.py": info(set(), untracked=True)}, "ty", CFG, errors, [], [])
    assert [tools.calls[0][i + 1] for i, a in enumerate(tools.calls[0]) if a == "--extra-search-path"] == [".", "plain"]
    assert errors == ["new.py:9: [TY:x] m"]
    for baseline, used, found in (("base.json", True, errors), ("missing.json", False, errors), ("", False, [])):
        tools.calls.clear()
        errors.clear()
        warnings: list[str] = []
        prism_gate._run_py_types(tmp_path, ["a.py"], {}, "pyrefly", {**CFG, "pyrefly_baseline": baseline}, errors, warnings, [])
        assert ("--baseline" in tools.calls[0]) is used
        assert (errors, warnings) == ((["a.py:1: [PYREFLY] no line"], []) if baseline else ([], ["a.py:1: [WARN:PYREFLY] no line"]))
        assert found is not None


def test_project_python_is_preferred(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    assert prism_gate._active_python(tmp_path) == sys.executable
    write(tmp_path, {"venv/bin/python": "", "active/Scripts/python.exe": ""})
    assert prism_gate._active_python(tmp_path) == str(tmp_path / "venv" / "bin/python")
    write(tmp_path, {".venv/bin/python": ""})
    assert prism_gate._active_python(tmp_path) == str(tmp_path / ".venv" / "bin/python")
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "active"))
    assert prism_gate._active_python(tmp_path) == str(tmp_path / "active" / "Scripts/python.exe")


def biome(root: Path, monkeypatch: pytest.MonkeyPatch, diags: list[Any], code: int = 1) -> tuple[list[str], list[str], list[str]]:
    Tools(monkeypatch, biome=(code, f"log {json.dumps({'diagnostics': diags})}", ""))
    errors: list[str] = []
    warnings: list[str] = []
    problems: list[str] = []
    changes = {"a.js": info({3}), "gone.js": info(set())}
    assert prism_gate._run_js_analyzers(root, ["a.js"], changes, "ty", errors, warnings, problems) == ["biome:checked"]
    return errors, warnings, problems


def test_biome(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.js": "1;\n" * 6})

    def diag(line: int, category: str | None = "lint/x", file: str = "a.js") -> dict[str, Any]:
        return {"location": {"path": {"file": file}, "span": [3 * (line - 1), 0]}, "category": category, "description": "m"}

    errors, warnings, problems = biome(tmp_path, monkeypatch, [*(diag(n) for n in range(1, 7)), diag(1, "parse"), diag(6, "lint/noUndeclaredVariables"), diag(3, file="b.js")])
    assert errors == ["a.js:3: [BIOME:lint/x] m", "a.js:4: [BIOME:lint/x] m", "a.js:1: [BIOME:parse] m", "a.js:6: [BIOME:lint/noUndeclaredVariables] m"]
    assert warnings == [f"a.js:{n}: [WARN:BIOME:lint/x] m" for n in (1, 2, 5, 6)] and not problems
    bare = [{}, {"location": {}}, {"location": {"path": {"file": "a.js"}}}, {"location": {"path": {"file": "gone.js"}, "span": [9, 9]}}]
    assert biome(tmp_path, monkeypatch, bare) == ([], ["a.js:1: [WARN:BIOME:lint] lint", "gone.js:1: [WARN:BIOME:lint] lint"], [])
    assert biome(tmp_path, monkeypatch, [], code=0) == ([], [], [])
    assert len(biome(tmp_path, monkeypatch, [], code=1)[2]) == 1


def test_node_and_typescript(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"tsconfig.json": "{}"})
    out = "junk\n" + "".join(f"{f}({n},1): error TS1: m\n" for f, n in (("a.ts", 2), ("a.ts", 3), ("a.ts", 4), ("a.ts", 5), ("new.ts", 9), ("other.ts", 1)))
    changes = {"a.ts": info({3}), "new.ts": info(set(), untracked=True)}

    def run(**tools: tuple[int, str, str]) -> tuple[list[str], list[str], list[str], list[str], list[list[str]]]:
        t = Tools(monkeypatch, **tools)
        e: list[str] = []
        w: list[str] = []
        p: list[str] = []
        tags = prism_gate._run_js_analyzers(tmp_path, ["a.ts", "a.mjs"], changes, "ts-check", e, w, p)
        return tags, e, w, p, t.calls

    tags, errors, warnings, problems, _ = run(tsc=(2, out, ""))
    assert tags == ["ts:checked"] and not problems
    assert errors == [f"{f}: [TS:TS1] m" for f in ("a.ts:3", "a.ts:4", "new.ts:9")] and warnings == [f"a.ts:{n}: [WARN:TS:TS1] m" for n in (2, 5)]
    assert run(tsgo=(0, "", ""))[:4] == (["ts:checked"], [], [], [])
    assert run(tsc=(0, "", ""), node=(0, "", ""))[0] == ["node:checked", "ts:checked"]
    tags, errors, _, _, calls = run(node=(1, "from stdout\n", ""))
    assert errors == ["a.mjs:1: [NODE_SYNTAX] from stdout"] and tags == ["node:checked", "ts:skip(no-tsconfig)"] and len(calls) == 1
    (tmp_path / "tsconfig.json").unlink()
    assert run(tsc=(2, out, ""))[0] == ["ts:skip(no-tsconfig)"]


# ---------------------------------------------------------------- the whole gate, on a made-up diff
def gate(root: Path, monkeypatch: pytest.MonkeyPatch, diff: prism_diff.Diff, **kw: Any) -> tuple[str, int, dict[str, Any]]:
    monkeypatch.setattr(prism_diff, "collect_diff", lambda root, base: diff)
    return prism_gate.run_check(root, **kw)


def test_output_is_capped_and_counts_everything(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def run(n: int) -> list[str]:
        diff = prism_diff.Diff(base="abc", other={f"f{i:02}.yaml" for i in range(n)})
        return gate(tmp_path, monkeypatch, diff, scope=["x"])[0].splitlines()

    assert len(run(20)) == 21 and run(20)[-1].startswith("20 errors, 1 warnings (0 files |")
    assert len(run(21)) == 22 and run(21)[-2] == "... (+1 more errors)" and run(21)[-1].startswith("21 errors")


def test_pass_line_states_base_and_warnings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.py": "x = 1\n"})
    changes = {"a.py": info({1})}
    out, rc, summary = gate(tmp_path, monkeypatch, prism_diff.Diff(base="0123456789abcdef", changes=changes))
    assert rc == 0 and out.startswith("PASS [gate | 1 files vs 0123456789ab | ") and "\n" not in out
    assert summary["errors"] == summary["warnings"] == summary["unverified"] == []
    out, rc, _ = gate(tmp_path, monkeypatch, prism_diff.Diff(changes=changes, other={"a.yaml", "b.md"}))
    assert out.startswith("PASS [gate | 1 files vs empty tree | 1 warn | ") and out.endswith("[WARN:UNCHECKED] no check covers 1 changed file(s): a.yaml")


def test_what_counts_as_unverified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.rs": "x\n"})
    D = prism_diff.Diff
    assert "no changes in the work tree against the empty tree;" in gate(tmp_path, monkeypatch, D())[0]
    assert "no changes in the given files against abc;" in gate(tmp_path, monkeypatch, D(base="abc"), files=["a.py"])[0]
    assert "no check covers 1 changed file(s): a.rs" in gate(tmp_path, monkeypatch, D(changes={"a.rs": info({1})}))[0]
    out, rc, summary = gate(tmp_path, monkeypatch, D(problems=["git broke"]))
    assert rc == 3 and summary["unverified"] == ["git broke"]
    assert gate(tmp_path, monkeypatch, D(other={"a.md"}))[1] == 0
    assert gate(tmp_path, monkeypatch, D(other={"a.yaml"}, removed={"b.yaml": None}))[1] == 0


def test_strict_and_couplings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.py": "x = 1\n", ".agents/couplings.json": "{}"})
    asked: list[Any] = []
    reply = ("a:0: [COUPLING] broken\nsummary", 1)

    def fake(root: Path, *, check_refs: bool, strict: bool, changed_files: Any) -> tuple[str, int]:
        asked.append((check_refs, strict, changed_files))
        return reply

    monkeypatch.setattr(repo_graph, "verify_couplings", fake)
    diff = prism_diff.Diff(base=None, changes={"a.py": info({1})}, other={".agents/couplings.json"})
    _, rc, summary = gate(tmp_path, monkeypatch, diff)
    assert rc == 1 and summary["errors"] == ["a:0: [COUPLING] broken"] and summary["warnings"] == []
    reply = ("a note\nPASS", 0)
    assert gate(tmp_path, monkeypatch, diff, strict=True, check_refs=False)[1] == 0
    assert asked == [(True, False, {"a.py", ".agents/couplings.json"}), (False, True, None)]


def test_editing_the_rules_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {".agents/prism_gate.json": "{}"})
    diff = prism_diff.Diff(base="abc", other={".agents/prism_gate.json"})
    for existed, want in (("{}", 1), (None, 0)):
        monkeypatch.setattr(prism_diff, "file_at", lambda *a, text=existed: text)
        found = gate(tmp_path, monkeypatch, diff)[2]["warnings"]
        assert sum("RULES_CHANGED" in w for w in found) == want


def test_lost_assertions_are_a_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = "def test_a(self):\n    assert f() == 1\n    self.assertEqual(f(), 1)\n    print()\n"
    known = {"old_path": "test_a.py", "base_ref": "abc"}

    def run(new: str, rel: str = "test_a.py", **kw: Any) -> list[str]:
        write(tmp_path, {rel: new})
        monkeypatch.setattr(prism_gate, "_head_text", lambda root, rel, ref: old if rel else None)
        monkeypatch.setattr(prism_diff, "file_at", lambda *a: old)
        diff = prism_diff.Diff(base="abc", changes={rel: info(set(), **(known if not kw else kw))})
        return gate(tmp_path, monkeypatch, diff)[2]["warnings"]

    assert run("def test_a(self):\n    f()\n") == ["tests:0: [WARN:TEST_WEAKEN] net assertions decreased (2 -> 0)"]
    assert run("def test_a(self):\n    assert f() == 1\n") == ["tests:0: [WARN:TEST_WEAKEN] net assertions decreased (2 -> 1)"]
    assert run(old) == [] == run("def test_a(self):\n    f()\n", old_path=None) == run("def test_a(self):\n    f()\n", rel="a.py")
    monkeypatch.setattr(prism_gate, "_head_text", lambda *a: None)
    assert prism_gate._count_test_asserts("def f(:") == 0


def test_only_existing_files_reach_the_analyzers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.py": "", "a.js": "", "a.rs": ""})
    seen: list[list[str]] = []
    monkeypatch.setattr(prism_gate, "_run_ruff_delta", lambda root, files, *a: seen.append(files) or "r")
    monkeypatch.setattr(prism_gate, "_run_py_types", lambda root, files, changes, profile, *a: seen.append([profile]) or "t")
    monkeypatch.setattr(prism_gate, "_run_js_analyzers", lambda root, files, *a: seen.append(files) or ["j"])
    diff = prism_diff.Diff(base="abc", changes={r: info(set()) for r in ("a.py", "a.js", "a.rs", "gone.py", "gone.js")})
    assert " | r,t,j | " in gate(tmp_path, monkeypatch, diff, analyzers=True)[0]
    gate(tmp_path, monkeypatch, diff, analyzers=True, profile="pyrefly")
    assert seen == [["a.py"], ["ty"], ["a.js"], ["a.py"], ["pyrefly"], ["a.js"]]


def test_gate_command_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("PRISM_METRICS", "0")
    asked: list[dict[str, Any]] = []
    summary = {"errors": [], "warnings": [], "elapsed_ms": 1}
    monkeypatch.setattr(prism_gate, "run_check", lambda root, **kw: asked.append(kw) or ("TEXT", 3, summary))
    assert prism_gate.main([]) == 2 and not asked
    capsys.readouterr()
    write(tmp_path, {"scope.txt": "\n# note\na.py\n"})
    assert prism_gate.main(["--check", "--scope-file", str(tmp_path / "scope.txt")]) == 3
    assert capsys.readouterr().out == "TEXT\n"
    prism_gate.main(["--check", "--json", "--no-check-refs", "--scope-file", str(tmp_path / "nope.txt"), "b.py"])
    assert json.loads(capsys.readouterr().out) == summary
    assert [(a["scope"], a["files"], a["check_refs"]) for a in asked] == [(["a.py"], None, True), (None, ["b.py"], False)]


def test_large_unscoped_checks_ask_for_focus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def warned(n: int, files: list[str] | None = None) -> int:
        diff = prism_diff.Diff(changes={f"f{i}.py": info(set()) for i in range(n)})
        monkeypatch.setattr(prism_diff, "collect_diff", lambda root, base: diff)
        return len(prism_gate.collect_changes(tmp_path, files=files)[1])

    assert [warned(10), warned(11), warned(11, ["."])] == [0, 1, 0]


def test_output_is_utf8_whatever_the_console_uses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRISM_METRICS", "0")
    monkeypatch.setattr(prism_gate, "run_check", lambda root, **kw: ("é", 0, {"errors": [], "warnings": [], "elapsed_ms": 1}))
    monkeypatch.setattr(prism_packet, "render_packet", lambda root, targets, **kw: ("é", 0))
    for main, args in ((prism_gate.main, ["--check"]), (prism_packet.main, ["--packet", "a.py"])):
        raw = io.BytesIO()
        monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="ascii"))
        assert main(args) == 0
        sys.stdout.flush()
        assert raw.getvalue() == "é\n".encode()
        monkeypatch.setattr(sys, "stdout", io.StringIO())  # a replaced stdout without `reconfigure`
        assert main(args) == 0


@pytest.mark.parametrize("name", ["prism_gate", "prism_packet"])
def test_runs_as_a_script(name: str) -> None:
    """Also with PYTHONSAFEPATH, where Python does not add the script's folder to the import path."""
    env = {**os.environ, "PYTHONSAFEPATH": "1"}
    res = subprocess.run([sys.executable, str(SCRIPTS / f"{name}.py"), "--help"], env=env, capture_output=True, text=True, encoding="utf-8")
    assert res.returncode == 0 and "usage:" in res.stdout, res.stderr


# ---------------------------------------------------------------- diff and dependency rules
def test_only_hunk_headers_give_line_numbers() -> None:
    patch = "@@ -1 +9 @@\ndiff --git a b\n@@ -0,0 +1 @@\n+77\n@@ -4,2 +5,3 @@\n-+8\n@@ -9 +8,0 @@\ndiff --git c d\nBinary files differ +3\n"
    assert prism_diff._added_lines_by_section(patch) == [{1, 5, 6, 7}, set()]


def test_narrowing_keeps_both_ends_of_a_rename() -> None:
    diff = prism_diff.Diff(removed={"old/a.py": "new/a.py", "old/b.py": None}, changes={"new/a.py": info(set())}, other={"x.md", "newer/x.md"})
    assert diff.narrowed(["new"]).removed == {"old/a.py": "new/a.py"} and diff.narrowed(["new"]).other == set()
    assert diff.narrowed(["old/b.py"]).removed == {"old/b.py": None} and diff.narrowed(["."]).all_paths() == diff.all_paths()


def test_listing_untracked_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    limit = repo_graph.MAX_SOURCE_FILE_BYTES
    write(tmp_path, {"a.py": "x\ny\n", "n.txt": "", ".blackbox/b.py": "", "full.py": "#" * limit, "big.py": "#" * (limit + 1), "known.py": "x\n"})
    diff = prism_diff.Diff(base="abc", changes={"known.py": info(set())})
    names = "\0".join(["a.py", "n.txt", ".blackbox/b.py", "full.py", "big.py", "known.py", "gone.py"])
    monkeypatch.setattr(prism_diff, "git", lambda root, *a: (0, names))
    prism_diff._add_whole_files(tmp_path, diff)
    assert set(diff.changes) == {"known.py", "a.py", "full.py"} and diff.other == {"n.txt", "big.py"}
    assert diff.changes["a.py"] == info({1, 2}, untracked=True, base_ref="abc") and diff.changes["known.py"]["added"] == set()
    monkeypatch.setattr(prism_diff, "git", lambda root, *a: (1, "index locked"))
    prism_diff._add_whole_files(tmp_path, diff)
    assert diff.problems == ["git ls-files failed: index locked"]


def test_git_failures_name_the_failing_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def git(fail: str) -> Any:
        def run(root: Path, *args: str) -> tuple[int, str]:
            text = "true\n" if "--is-inside-work-tree" in args else "NAMES" if "--name-status" in args else "PATCH"
            return (1 if fail in args else 0), text
        return run

    for fail, want in (("--name-status", "git diff failed: NAMES"), ("-U0", "git diff failed: PATCH"), ("--end-of-options", "base ref 'x' does not exist")):
        monkeypatch.setattr(prism_diff, "git", git(fail))
        assert prism_diff.collect_diff(tmp_path, "x").problems == [want]


def test_running_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def reply(code: int, out: bytes, err: bytes) -> tuple[int, str]:
        monkeypatch.setattr(prism_diff.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, code, out, err))
        return prism_diff.git(tmp_path)

    assert [reply(0, b"out", b"err"), reply(1, b"out", b"err"), reply(1, b"out", b"")] == [(0, "out"), (1, "err"), (1, "out")]
    assert prism_diff.file_at(tmp_path, None, "a.py") is None
    reply(0, b"text", b"")
    assert prism_diff.file_at(tmp_path, None, "a.py") is None and prism_diff.file_at(tmp_path, "HEAD", None) is None
    for code, out in ((0, b"false\n"), (1, b"true\n")):  # inside `.git`, or a failing Git
        reply(code, out, b"")
        assert "not a Git work tree" in prism_diff.collect_diff(tmp_path).problems[0]
    monkeypatch.setattr(prism_diff.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(FileNotFoundError("no git")))
    assert prism_diff.git(tmp_path) == (127, "no git")
    assert "not a Git work tree" in prism_diff.collect_diff(tmp_path).problems[0]


def test_base_without_any_default_branch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prism_diff, "git", lambda root, *a: (0, "") if a[0] == "rev-parse" else (128, "unknown ref"))
    assert prism_diff.default_base(tmp_path) == "HEAD"


def test_everything_staged_before_the_first_commit_is_new(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"staged.py": "x\n", "loose.py": "x\n"})

    def git(root: Path, *a: str) -> tuple[int, str]:
        if a[0] == "rev-parse":
            return (0, "true") if "--is-inside-work-tree" in a else (1, "")
        return 0, "staged.py\0" if "--cached" in a else "loose.py\0"

    monkeypatch.setattr(prism_diff, "git", git)
    diff = prism_diff.collect_diff(tmp_path)
    assert set(diff.changes) == {"staged.py", "loose.py"} and diff.base is None and not diff.problems


def test_a_deleted_file_is_only_listed_as_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    replies = {"rev-parse": "true", "ls-files": ""}
    monkeypatch.setattr(prism_diff, "git", lambda root, *a: (0, replies.get(a[0]) or ("D\0a.py\0" if "--name-status" in a else "diff --git a b\n") if a[0] != "ls-files" else ""))
    diff = prism_diff.collect_diff(tmp_path, "x")
    assert diff.removed == {"a.py": None} and not diff.other and not diff.changes


def test_files_hidden_from_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.py": "", "b.py": "", "c.py": "", "d.txt": ""})
    listing = "\0".join(["h a.py", "S b.py", "H c.py", "h d.txt", "S sparse.py", ""])
    replies = {"rev-parse": "true", "diff": "", "ls-files": ""}
    monkeypatch.setattr(prism_diff, "git", lambda root, *a: (0, listing if "-v" in a else replies[a[0]]))
    assert prism_diff.collect_diff(tmp_path, "x").problems == ["Git was told to ignore edits to a.py, b.py (assume-unchanged/skip-worktree)"]


@pytest.mark.parametrize(("source", "names", "dynamic"), [
    ("import os.path, re as r\n", {"os", "r"}, False), ("from a import b, c as d\n", {"b", "d"}, False), ("from a import *\n", set(), True),
    ("def __getattr__(n): ...\ndef f(): ...\n", {"__getattr__", "f"}, True), ("def f(): ...\ndef __getattr__(n): ...\n", {"__getattr__", "f"}, True),
    ("from a import *\nfrom b import c\n", {"c"}, True), ("from b import c\nfrom a import *\n", {"c"}, True),
    ("globals()['x'] = 1\n", set(), True), ("exec('x = 1')\n", set(), True), ("go()\n", set(), False), ("a.exec()\n", set(), False),
    ("x, y = 1, z\n", {"x", "y"}, False), ("def f(:\n", set(), True), ("class A:\n    b = 1\n", {"A"}, False),
])
def test_python_exports(source: str, names: set[str], dynamic: bool) -> None:
    assert prism_diff.py_exports(source) == (names, dynamic)


def test_js_exports() -> None:
    src = "export function a() {}\nexport { b, c as d, };\nexport type { E };\nconst f = 1;\n"
    assert prism_diff.js_exports(src) == ({"a", "b", "d", "E"}, False)
    assert prism_diff.js_exports("export * from './x';\n") == (set(), True)


@pytest.mark.parametrize(("handler", "guarded"), [
    ("except:", True), ("except ImportError:", True), ("except (KeyError, ModuleNotFoundError):", True), ("except Exception:", True), ("except KeyError:", False),
])
def test_guarded_imports(handler: str, guarded: bool) -> None:
    tree = ast.parse(f"try:\n    import a\n    go()\n{handler}\n    import b\n")
    assert prism_diff.guarded_import_lines(tree) == ({2} if guarded else set())
    assert prism_diff.guarded_import_lines(ast.parse("import a\n")) == set()


def built(root: Path) -> repo_graph.RepoGraph:
    graph = repo_graph.RepoGraph(root=root, use_cache=False)
    graph.build()
    return graph


def test_import_resolution(tmp_path: Path) -> None:
    write(tmp_path, {"pkg/__init__.py": "", "pkg/a.py": "", "pkg/b.py": "", "tools/lone.py": "", "tools/use.py": (touch := "import sys\nsys.path.insert(0, 'x')\nimport lone\n"), "top.py": touch})
    graph = built(tmp_path)

    def resolve(rel: str, stmt: str, name: str | None = None) -> str | None:
        node = ast.parse(stmt).body[0]
        assert isinstance(node, ast.ImportFrom)
        return prism_diff.resolve_from_import(graph, rel, node, name)

    assert resolve("pkg/a.py", "from .b import x") == "pkg/b.py" and resolve("pkg/a.py", "from . import b", "b") == "pkg/b.py"
    assert resolve("x.py", "from pkg import b", "b") == "pkg/b.py" and resolve("x.py", "from pkg.a import x") == "pkg/a.py"
    assert resolve("tools/use.py", "from lone import x") == "tools/lone.py" and resolve("top.py", "from .lone import x") is None


def test_removed_symbols(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.py": "x = 1\n", "dyn.py": "def __getattr__(n): ...\n", "same.py": "x = 1\n", "a.js": "", "a.rs": "", "back.py": "", "new.py": ""})
    old = {"a.py": "x = 1\ny = 1\n", "dyn.py": "y = 1\n", "same.py": "x = 1\n", "a.js": "export const z = 1;\n", "a.rs": "y"}
    monkeypatch.setattr(prism_diff, "file_at", lambda root, ref, rel: old.get(rel))
    diff = prism_diff.Diff(
        changes={r: info(set(), old_path=r, base_ref="abc") for r in ("a.py", "dyn.py", "same.py", "a.js", "a.rs", "new.py")},
        removed={"gone.py": None, "back.py": "b.py", "gone.txt": None})
    assert prism_diff._removed_symbols(tmp_path, diff) == {"gone.py": None, "a.py": {"y"}, "a.js": {"z"}}


@pytest.mark.parametrize(("caller", "names", "want"), [
    ("import dep\ndep.f()\ndep.g()\n", {"f"}, {2}), ("import dep as d\nd.f()\ndep.f()\n", {"f"}, {2}), ("import dep\n", None, {1}),
    ("from dep import f, g\n", {"f", "g"}, {1}), ("from dep import g\n", {"f"}, set()), ("from dep import f, g\n", None, {1}),
    ("from dep import *\nf()\ng()\n", {"f"}, {2}), ("from dep import *\ndef f(): ...\nf()\n", {"f"}, set()), ("from dep import g\nf()\n", {"f"}, set()),
    ("import other\nother.f()\n", {"f"}, set()), ("x.f()\n", {"f"}, set()),
    ("try:\n    import dep\nexcept ImportError:\n    dep = None\n", None, set()), ("from dep import *\n", None, {1}),
    ("from pkg import mod\nmod.f()\n", {"f"}, set()), ("import dep\ndef f(): ...\nf()\n", {"f"}, set()),
])
def test_python_callers(tmp_path: Path, caller: str, names: set[str] | None, want: set[int]) -> None:
    write(tmp_path, {"dep.py": "", "other.py": "", "pkg/__init__.py": "", "pkg/mod.py": "", "use.py": caller})
    hits = prism_diff._py_caller_errors(built(tmp_path), "use.py", caller, "dep.py", names)
    assert {ln for ln, _ in hits} == want


@pytest.mark.parametrize(("caller", "names", "want"), [
    ("x;\nimport './dep.js';\n", None, {2}), ("import './other.js';\n", None, set()), ("x;\nimport { f, g as h, type T } from './dep.js';\n", {"g", "T"}, {2}),
    ("import { f } from './other.js';\n", {"f"}, set()), ("import { f } from './dep.js';\n", {"g"}, set()),
])
def test_js_callers(tmp_path: Path, caller: str, names: set[str] | None, want: set[int]) -> None:
    write(tmp_path, {"dep.js": "", "other.js": "", "use.js": caller})
    hits = prism_diff._text_caller_errors(built(tmp_path), "use.js", caller, "dep.js", names)
    assert {ln for ln, _ in hits} == want


def test_unreadable_callers_are_left_to_the_syntax_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert prism_diff._py_caller_errors(None, "a.py", "def f(:", "dep.py", None) == []

    class Graph:
        imported_by = {"dep.py": {"gone.py"}}

        def __init__(self, **kw: Any) -> None: ...

        def build(self) -> None: ...

    monkeypatch.setattr(prism_diff.repo_graph, "RepoGraph", Graph)
    assert prism_diff.find_broken_callers(tmp_path, prism_diff.Diff(removed={"dep.py": None})) == []


# ---------------------------------------------------------------- removed tests
@pytest.mark.parametrize(("source", "names"), [
    ("def test_a(): ...\ndef test_a(): ...\ndef helper(): ...\n", {"test_a": 1}), ("async def test_a(): ...\n", {"test_a": 1}),
    ("class TestX:\n    def test_a(self): ...\nclass TestY:\n    def test_a(self): ...\n", {"test_a": 2}),
    ("class X:\n    def test_a(self): ...\n", {}), ("class X(TestCase):\n    def test_a(self): ...\n", {"test_a": 1}),
    ("if x:\n    def test_a(): ...\n", {"test_a": 1}), ("def outer():\n    def test_a(): ...\n", {}), ("def f(:\n", {}),
])
def test_which_functions_pytest_runs(source: str, names: dict[str, int]) -> None:
    assert dict(prism_diff._test_names("test_x.py", source)) == names


def test_js_test_names() -> None:
    src = "test('a', f)\n  it(\"b\", f)\nit.each([1])('c', f)\ntest.only(`d`, f)\nlatest('e')\n"
    assert set(prism_diff._test_names("a.test.js", src)) == {"a", "b", "d"}
    assert dict(prism_diff._test_names("a.test.js", "check()\n")) == {"(whole file)": 1}


def removed(root: Path, monkeypatch: pytest.MonkeyPatch, old: dict[str, str], new: dict[str, str], renames: dict[str, str] | None = None) -> list[str]:
    """Tests reported as lost when the files `old` become the files `new`."""
    write(root, new)
    monkeypatch.setattr(prism_diff, "file_at", lambda r, ref, rel: old.get(rel))
    gone: dict[str, str | None] = dict.fromkeys(old.keys() - new.keys())
    gone.update(renames or {})
    changes = {r: info(set(), old_path=r if r in old else None, base_ref="abc") for r in new}
    return prism_diff.find_removed_tests(root, prism_diff.Diff(base="abc", changes=changes, removed=gone))


def make_tests(*names: str) -> str:
    return "".join(f"def test_{n}(): ...\n" for n in names)


def test_removed_tests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def lost(old: dict[str, str], new: dict[str, str]) -> list[str]:
        return removed(tmp_path, monkeypatch, old, new)

    tag = "test_a.py:0: [TEST_REMOVED] "
    assert lost({"test_a.py": make_tests("a", "b")}, {"test_a.py": make_tests("a")}) == [f"{tag}test_b"]
    assert lost({"test_a.py": make_tests(*"abcd")}, {}) == [f"{tag}test_a, test_b, test_c, test_d"]
    assert lost({"test_a.py": make_tests(*"abcde")}, {}) == [f"{tag}test_a, test_b, test_c, test_d (+1 more)"]
    assert lost({"test_a.py": make_tests("a")}, {"test_a.py": make_tests("b")}) == []
    assert lost({"test_a.py": make_tests("a", "b"), "test_b.py": make_tests("c")}, {"test_b.py": make_tests("c", "a", "b")}) == []
    assert lost({"test_a.py": make_tests("a", "b"), "test_b.py": make_tests("c")}, {"test_b.py": make_tests("c", "a")}) == [f"{tag}test_b"]
    assert lost({"calc.py": make_tests("a")}, {}) == [] == lost({"tests/data.txt": make_tests("a")}, {})
    assert lost({"test_a.py": make_tests("a")}, {"tests/checks.py": make_tests("a")}) == [f"{tag}test_a"] == lost({"test_a.py": make_tests("a")}, {"calc.py": make_tests("a")})
    assert lost({"tests/x.py": make_tests("a")}, {"tests/y.py": make_tests("a")}) == [] == lost({"test_a.py": make_tests("a")}, {"a_test.py": make_tests("a")})


def test_copied_test_files_are_not_counted_twice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"test_b.py": make_tests("a")})
    monkeypatch.setattr(prism_diff, "file_at", lambda *a: make_tests("a", "b"))
    diff = prism_diff.Diff(base="abc", changes={"test_b.py": info(set(), old_path="test_a.py", base_ref="abc")})
    assert prism_diff.find_removed_tests(tmp_path, diff) == []


# ---------------------------------------------------------------- router and packet
def route(root: Path, monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
    monkeypatch.setattr(prism_gate, "collect_changes", lambda root, files=None: (changes or {}, ["w"]))
    return prism_packet.compute_route(root, **kw)


def test_route_details(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.py": "x = 1\n" * 100, "a.js": "x;\n", "tests/test_a.py": "import a\n"})
    res = route(tmp_path, monkeypatch, files=["a.py"])
    assert res["loop_policy"] == "solo_opt_in" and res["warnings"] == [] and res["reasons"] == []
    assert res["gravity"] == [{"file": "a.py", "loc": 100, "soft": 650, "hard": 850, "delta": 0, "fan_in": 1}]
    write(tmp_path, {".agents/prism_gate.json": json.dumps({"loop_policy": ""})})
    assert route(tmp_path, monkeypatch, files=["a.py"])["loop_policy"] == "solo_opt_in"
    res = route(tmp_path, monkeypatch, files=["a.js"])
    assert (res["gravity"][0]["soft"], res["gravity"][0]["hard"], res["tier"]) == (500, 650, 0)
    monkeypatch.setattr(prism_gate, "_head_text", lambda root, rel, ref: "x\n" * 10 if rel else None)
    new = route(tmp_path, monkeypatch, {"a.py": info(set(), untracked=True, base_ref="abc")}, phase="post", files=["a.py"])
    assert (new["tier"], new["reasons"], new["gravity"][0]["delta"]) == (1, ["new prod module a.py", "gravity delta a.py +100 LOC (loc=100)"], 100)
    old = route(tmp_path, monkeypatch, {"a.py": info(set(), old_path="a.py", base_ref="abc")})
    assert (old["tier"], old["gravity"][0]["delta"], old["warnings"]) == (0, 90, ["w"])


def test_route_couplings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 1\n", "c.py": "z = 1\n", ".agents/couplings.json": json.dumps({"version": 1, "couplings": [
        {"source": "a.py", "target": "b.py", "kind": "k", "severity": "critical", "contract": "units"}, {"source": "c.py", "target": "d.py", "kind": "k"}]})})
    assert [(r["tier"], r["reasons"]) for r in (route(tmp_path, monkeypatch, files=[f]) for f in ("a.py", "c.py"))] == [
        (2, ["critical coupling a.py<->b.py [k]"]), (1, ["medium coupling c.py<->d.py [k]"])]
    packet = prism_packet.render_packet(tmp_path, ["a.py"])[0]
    assert "## Matching Couplings\n  - a.py <-> b.py [k|critical] units" in packet and "## Couplings Check (rc=" in packet
    assert "Reasons: critical coupling" in packet


@pytest.mark.parametrize(("before", "after", "tier"), [(770, 850, 1), (770, 851, 2), (780, 860, 1), (760, 850, 1), (624, 650, 0), (625, 651, 1)])
def test_route_growth_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: int, after: int, tier: int) -> None:
    write(tmp_path, {"a.py": "x = 1\n" * after})
    monkeypatch.setattr(prism_gate, "_head_text", lambda *a: "x\n" * before)
    assert route(tmp_path, monkeypatch, {"a.py": info(set(), old_path="a.py", base_ref="abc")}, phase="post")["tier"] == tier


def test_stale_paths_in_project_instructions(tmp_path: Path) -> None:
    write(tmp_path, {"src/a.py": ""})
    text = "`src/a.py` `src/gone.py` `./src/gone.py` `gone.py` `src/{a,b}.py` `http/x.py` `httpx/y.py`"
    assert prism_packet._stale_doc_refs(tmp_path, text) == ["src/gone.py", "src/b.py", "http/x.py", "httpx/y.py"]


def test_packet_sections(tmp_path: Path) -> None:
    write(tmp_path, {
        "a.py": "x = 1\n", "AGENTS.md": "see `src/gone.py`\n", ".agents/founder_dna.md": "DNA-TEXT\n",
        ".blackbox/BATON.md": "<!-- @HITL_OVERRIDE:START -->KEEP-X<!-- @HITL_OVERRIDE:END -->\n",
        "docs/adr/0001-x.md": "---\nstatus: active\ntitle: Use X\ntouches: ['a.py']\n---\n",
    })
    packet, rc = prism_packet.render_packet(tmp_path, ["a.py"])
    for part in ("Reasons: fast-path\n", "## @HITL_OVERRIDE\nKEEP-X", "## Founder DNA\nDNA-TEXT", "in AGENTS.md\n  - src/gone.py", "## Target Data-Shape Skeletons\n", "## Active ADRs\nADR: docs/adr/0001-x.md — Use X"):
        assert part in packet, packet
    assert rc == 0 and "Matching Couplings" not in packet and "Couplings Check" not in packet
    write(tmp_path, {"b/a.py": "x = 1\n", "b/AGENTS.md": "plain\n", "b/.blackbox/BATON.md": "nothing\n"})
    plain = prism_packet.render_packet(tmp_path / "b", ["a.py"])[0]
    assert not any(h in plain for h in ("HITL", "STALE_REF", "Active ADRs", "Founder"))


def test_stub_command_uses_this_systems_quoting(tmp_path: Path) -> None:
    script = "stubs.py" if sys.platform == "win32" else "'stubs.py'"
    write(tmp_path, {"a.py": "x = 1\n", "stubs.py": "print('STUB')", ".agents/prism_gate.json": json.dumps({"skeleton_cmd": f"{sys.executable} {script}"})})
    assert "## Repo Contract Stubs\nSTUB" in prism_packet.render_packet(tmp_path, ["a.py"])[0]


def test_failing_or_empty_stub_commands_are_ignored(tmp_path: Path) -> None:
    exe = Path(sys.executable).as_posix()
    for script in ("print('PARTIAL'); raise SystemExit(1)", "pass"):
        write(tmp_path, {"a.py": "x = 1\n", "stubs.py": script, ".agents/prism_gate.json": json.dumps({"skeleton_cmd": f"{exe} stubs.py"})})
        assert "Repo Contract Stubs" not in prism_packet.render_packet(tmp_path, ["a.py"])[0]


def test_callsites_ignore_private_and_tiny_names(tmp_path: Path) -> None:
    write(tmp_path, {"core.py": "def abc(): ...\ndef ab(): ...\ndef _hid(): ...\n", "use.py": "import core\ncore.abc()\ncore.ab()\ncore._hid()\n", "empty.py": "# nothing\n", "e.py": "import empty\n"})
    assert prism_packet.render_callsites(tmp_path, ["core.py"])[0].splitlines()[1:] == ["use.py:2: core.abc()"]
    assert prism_packet.render_callsites(tmp_path, ["empty.py"])[0] == "CALLSITES: (none)"


def test_callsites_skip_callers_deleted_since_indexing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {"core.py": "def abc(): ...\n", "a.py": "import core\n", "b.py": "import core\ncore.abc()\n"})
    real = repo_graph.RepoGraph.build
    monkeypatch.setattr(repo_graph.RepoGraph, "build", lambda self: (real(self), (tmp_path / "a.py").unlink(missing_ok=True)))
    assert prism_packet.render_callsites(tmp_path, ["core.py"])[0].splitlines()[1:] == ["b.py:2: core.abc()"]


# ---------------------------------------------------------------- the test wrapper's verdict
@pytest.mark.parametrize(("kind", "cmd", "counts", "why"), [
    ("cmd", "python -m pytest", {"passed": 1}, ""), ("cmd", "python -m pytest", {"xpassed": 1}, ""), ("cmd", "python -m pytest", {"skipped": 2}, "no test passed: 2 skipped"),
    ("cmd", "make | tee x", {}, "a pipe"), ("cmd", "make; true", {}, "a pipe"), ("cmd", "echo 'a|b;c' \"d;e\"", {}, ""), ("cmd", ["make", "a;b"], {}, ""),
    ("diff", "git diff | cat", {}, ""), ("cmd", "make | tee x", {"passed": 1}, ""),
    ("test", ["python", "-m", "pytest"], {}, "pytest printed no result"), ("cmd", "pytest -q", {}, "pytest printed no result"), ("cmd", "make && .venv/bin/pytest", {}, "pytest printed no result"),
    ("cmd", "uv run pytest", {}, "pytest printed no result"), ("cmd", "pip install pytest", {}, ""), ("cmd", "cat pytest.ini", {}, ""), ("cmd", "pytest --version", {}, ""),
    ("lint", "pytest", {}, ""), ("test", "npm test", {}, ""),
])
def test_when_exit_code_zero_proves_nothing(kind: str, cmd: str | list[str], counts: dict[str, int], why: str) -> None:
    got = bb_test._why_unverified(kind, cmd, counts)
    assert got.startswith(why) and bool(got) is bool(why)


def test_reading_the_last_pytest_result_line() -> None:
    assert bb_test._footer_counts("1 passed in 0.1s\n=== 2 failed, 3 errors, 1 xpassed in 0.2s ===\n") == {"failed": 2, "error": 3, "xpassed": 1}
    assert bb_test._footer_counts("all good\n") == {}


def test_asking_git_what_changed_or_failing_loudly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def ask(status: int, diff: int, base: str | None = "b") -> list[str]:
        def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, status, " M a.py\0?? b.py\0", "") if "status" in cmd else subprocess.CompletedProcess(cmd, diff, "c.py\0a.py\0", "")

        monkeypatch.setattr(bb_test.subprocess, "run", run)
        return bb_test._git_changed_files(tmp_path, base_ref=base)

    assert ask(0, 0) == ["a.py", "b.py", "c.py"] and ask(0, 1, None) == ["a.py", "b.py"]
    for codes in ((1, 0), (0, 1)):
        with pytest.raises(ValueError, match="cannot determine changed files"):
            ask(*codes)


def test_choosing_tests_for_a_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write(tmp_path, {
        "core.py": "x = 1\n", "mid.py": "import core\n", "top.py": "import mid\n", "test_top.py": "import top\n", "other_test.py": "x = 'styles.css'\n",
        "alone.py": "x = 1\n", "ab.py": "x = 1\n", "test_names.py": "text = 'ab main four'\n", "main.py": "x = 1\n", "bb_test.py": "import alone\n",
        "left.py": "x = 1\n", "right.py": "x = 1\n", "test_right.py": "import right\n", "test_left.py": "import left\n", "pkg/__init__.py": "", "pkg/deep.py": "x = 1\n",
        "test_deep.py": "import pkg.deep\n", "test_text.py": "note = 'deep'\n", "helper_js.js": "x;\n",
        "test_old.py": "import pkg.old\n", "ring_a.py": "import ring_b\n", "ring_b.py": "import ring_a\n",
        ".agents/couplings.json": json.dumps({"version": 1, "couplings": [
            {"source": "left.py", "target": "right.py"}, {"source": "view.css", "target": "left.py"},
            *({"source": f"loop{i}.css", "target": f"loop{(i + 1) % 3}.css"} for i in range(3)),
            {"source": "in.css", "target": "loop0.css"}, {"source": "loop0.css", "target": "out.css"}]}),
    })

    def pick(*changed: str) -> tuple[list[str], list[str]]:
        monkeypatch.setattr(bb_test, "_git_changed_files", lambda root, base_ref: list(changed))
        listed, tests, unmapped = bb_test._select_changed_tests(tmp_path)
        assert listed == list(changed)
        return tests, unmapped

    ghosts: list[list[str]] = []
    real = repo_graph.RepoGraph
    monkeypatch.setattr(repo_graph, "RepoGraph", lambda **kw: ghosts.append(kw["ghosts"]) or real(**kw))
    assert pick() == ([], [])
    assert pick("pkg/old.py", "core.py", "gone.css") == (["test_old.py", "test_top.py"], ["gone.css"]) and ghosts == [["pkg/old.py"]]
    assert pick("ring_a.py")[0] == [] == pick("in.css")[0] == pick("out.css")[0]  # cycles end
    assert pick("four.yaml") == (["test_names.py"], [])
    assert pick("core.py") == (["test_top.py"], [])  # through mid.py and top.py
    assert pick("test_names.py") == (["test_names.py"], []) and pick("test_gone.py")[0] == []
    assert pick("styles.css") == (["other_test.py"], [])  # only named in a string
    assert pick("alone.py") == ([], ["alone.py"]) and pick("ab.py", "main.py") == ([], ["ab.py", "main.py"])  # too short or too common to match by name
    assert pick("left.py") == (["test_left.py", "test_right.py"], []) == pick("right.py") and pick("view.css")[0] == ["test_left.py", "test_right.py"]
    assert pick("pkg/deep.py") == (["test_deep.py"], [])  # inside a package, imports are enough
    assert pick("notes.md", "helper_js.js") == ([], ["helper_js.js"])


def test_selection_uses_the_given_base_and_finds_its_own_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(bb_test, "_git_changed_files", lambda root, base_ref: asked.append(base_ref) or [])
    monkeypatch.setattr(prism_diff, "default_base", lambda root: "branch-point")
    here = str(Path(bb_test.__file__).resolve().parent)
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p != here])
    for base in ("given", None):
        bb_test._select_changed_tests(tmp_path, base_ref=base)
    assert asked == ["given", "branch-point"] and sys.path.count(here) == 1


def test_packet_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tmp_path, {"a.py": "x = 1\n"})
    root = ["--root", str(tmp_path)]
    seen = []
    for args in (["--route", "--json", "a.py"], ["--route", "a.py"], ["--packet", "a.py"], ["--callsites", "a.py"], ["--packet"]):
        code = prism_packet.main([*root, *args])
        seen.append((code, capsys.readouterr().out))
    assert json.loads(seen[0][1])["targets"] == ["a.py"]
    assert seen[1] == (0, "ROUTE: TIER0_FAST_PATH | subagents<=0 | policy=solo_opt_in | reasons=[]\n")
    assert seen[2][1].startswith("# STAGE-0 PACKET") and seen[3][1].startswith("CALLSITES") and seen[4][0] == 2
    assert [code for code, _ in seen[:4]] == [0, 0, 0, 0]
