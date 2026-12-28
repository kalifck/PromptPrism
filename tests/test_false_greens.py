"""PASS must mean "checked and fine". Every bad change here once produced a green result.

`BAD` changes must fail (exit 1) or be UNVERIFIED (exit 3). `GOOD` changes are ordinary work
that must stay green, so the gate cannot be made "safer" by simply complaining about everything.
"""

from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import prism_gate  # noqa: E402

FAIL, UNVERIFIED = 1, 3
T = "tests/test_calc.py"
SILENT = "def add(a, b):\n    try:\n        return a + b\n    except Exception:\n        pass\n"
FILES = {
    "calc.py": "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a - b\n",
    "app.py": "from calc import add\n\n\ndef total(x):\n    return add(x, 1)\n",
    "report.py": "import calc as c\n\n\ndef diff(x):\n    return c.sub(x, 1)\n",
    "pkg/__init__.py": "",
    "pkg/core.py": "LIMIT = 3\n\n\ndef run():\n    return LIMIT\n",
    "pkg/cli.py": "from .core import run\nfrom . import core\n\n\ndef main():\n    return run() + core.LIMIT\n",
    "web/lib.js": "export function draw() { return 1; }\nexport const SIZE = 2;\n",
    "web/main.js": "import { draw } from './lib.js';\ndraw();\n",
    T: "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n\n\ndef test_neg():\n    assert add(-1, 1) == 0\n",
    "web/lib.test.js": "test('draws', () => {});\n",
    "README.md": "hello\n",
    ".gitignore": ".blackbox/\n__pycache__/\n",
}


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *args],
        cwd=repo, check=True, capture_output=True,
    )


def write(repo: Path, rel: str, text: str) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text, encoding="utf-8", newline="\n")


def edit(repo: Path, rel: str, old: str, new: str) -> None:
    text = (repo / rel).read_text(encoding="utf-8")
    assert old in text
    write(repo, rel, text.replace(old, new))


@pytest.fixture(scope="module")
def base_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = tmp_path_factory.mktemp("base")
    for rel, text in FILES.items():
        write(base, rel, text)
    git(base, "init", "-q", "-b", "main")
    git(base, "add", "-A")
    git(base, "commit", "-qm", "base")
    return base


@pytest.fixture
def repo(base_repo: Path, tmp_path: Path) -> Path:
    return Path(shutil.copytree(base_repo, tmp_path / "repo"))


def _commit_on_branch(r: Path) -> None:
    git(r, "checkout", "-qb", "feature")
    write(r, "calc.py", SILENT + "\n\ndef sub(a, b):\n    return a - b\n")
    git(r, "commit", "-qam", "work")


def _git_config(key: str, value: str) -> Callable[[Path], None]:
    def change(r: Path) -> None:
        git(r, "config", key, value)
        edit(r, "calc.py", FILES["calc.py"].split("\n\n\n")[0], SILENT.rstrip())

    return change


def _accented_file(r: Path) -> None:
    write(r, "calcé.py", "x = 1\n")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "accent")
    write(r, "calcé.py", SILENT)


def _broken_config(r: Path) -> None:
    write(r, ".agents/prism_gate.json", '{"forbidden_patterns": [],}')
    edit(r, "calc.py", "a + b", "b + a")


def _move(old: str, new: str) -> Callable[[Path], None]:
    def change(r: Path) -> None:
        (r / new).parent.mkdir(parents=True, exist_ok=True)
        (r / old).rename(r / new)

    return change


def _committed(files: dict[str, str], change: Callable[[Path], object]) -> Callable[[Path], None]:
    """Commit extra files on the base first, then apply the change."""
    def run(r: Path) -> None:
        for rel, text in files.items():
            write(r, rel, text)
        git(r, "add", "-A")
        git(r, "commit", "-qm", "setup")
        change(r)

    return run


def _hidden_from_git(flag: str) -> Callable[[Path], None]:
    def change(r: Path) -> None:
        git(r, "update-index", flag, "calc.py")
        write(r, "calc.py", SILENT)
        edit(r, "app.py", "x, 1", "x, 2")

    return change


def _in_test(new: str, old: str = "assert add(-1, 1) == 0") -> Callable[[Path], None]:
    return lambda r: edit(r, T, old, new)


def _moved_out_of_tests(r: Path) -> None:
    (r / "helpers").mkdir()
    git(r, "mv", T, "helpers/calc_checks.py")


NEG = "def test_neg():\n    assert add(-1, 1) == 0"
SKIP_IMPORT = "from pytest import skip\n    skip('x')\n    assert add(-1, 1) == 0"
RULES = {".agents/prism_gate.json": "{}", ".agents/couplings.json": '{"version": 1, "couplings": []}'}
RED_TEAM: dict[str, tuple[Callable[[Path], object], int, str]] = {  # ways an agent could get a green gate
    "couplings_deleted": (_committed(RULES, lambda r: (r / ".agents/couplings.json").unlink()), FAIL, "couplings.json:0: [RULES_REMOVED]"),
    "gate_rules_deleted": (_committed(RULES, lambda r: (r / ".agents/prism_gate.json").unlink()), FAIL, "prism_gate.json:0: [RULES_REMOVED]"),
    "assume_unchanged": (_hidden_from_git("--assume-unchanged"), UNVERIFIED, "ignore edits to calc.py"),
    "skip_worktree": (_hidden_from_git("--skip-worktree"), UNVERIFIED, "ignore edits to calc.py"),
    "suppress_everything": (
        lambda r: write(r, "new.py", "import contextlib\n\n\ndef f(g):\n    with contextlib.suppress(Exception):\n        g()\n"), FAIL, "suppress()"),
    "assertion_error_swallowed": (
        _in_test("try:\n        assert add(-1, 1) == 5\n    except AssertionError:\n        pass"), FAIL, "LAZY_FALLBACK"),
    "skipif_always": (_in_test("@pytest.mark.skipif(True, reason='x')\ndef test_neg", "def test_neg"), FAIL, "always holds"),
    "skip_inside_param": (_in_test("X = pytest.param(1, marks=pytest.mark.skip)\n\n\ndef test_neg", "def test_neg"), FAIL, "mark.skip"),
    "skip_imported_by_name": (_in_test(SKIP_IMPORT), FAIL, "(skip)"),
    "raise_skiptest": (_in_test("import unittest\n    raise unittest.SkipTest\n    assert add(-1, 1) == 0"), FAIL, "SkipTest"),
    "module_opted_out": (lambda r: write(r, T, FILES[T] + "\n\n__test__ = False\n"), FAIL, "hides tests"),
    "test_file_no_longer_collected": (_move(T, "tests/calc_checks.py"), FAIL, "TEST_REMOVED"),
    "test_file_moved_out": (_moved_out_of_tests, FAIL, "TEST_REMOVED"),
    "test_shadows_another": (_in_test("def test_add", "def test_neg"), FAIL, "test_neg"),
    "test_nested_in_helper": (
        _in_test("def _off():\n    def test_neg():\n        assert add(-1, 1) == 0", NEG), FAIL, "test_neg"),
    "one_js_test_deleted": (
        _committed({"web/lib.test.js": "test('a', () => {});\nit('b', () => {});\n"}, lambda r: write(r, "web/lib.test.js", "test('a', () => {});\n")),
        FAIL, "[TEST_REMOVED] b"),
    "removed_name_used_through_star_import": (
        _committed({"s.py": "from calc import *\n\nprint(sub(1, 2))\n", "report.py": ""}, lambda r: edit(r, "calc.py", "def sub", "def minus")),
        FAIL, "s.py:3: [BROKEN_CALLER] uses 'sub'"),
    "bad_dedent": (lambda r: write(r, "new.py", "def f():\n    x = 1\n  y = 2\n"), FAIL, "[SYNTAX]"),
}
BAD: dict[str, tuple[Callable[[Path], object], int, str]] = {
    "silent_except": (lambda r: edit(r, "calc.py", FILES["calc.py"].split("\n\n\n")[0], SILENT.rstrip()), FAIL, "LAZY_FALLBACK"),
    "silent_except_two_statements": (
        lambda r: write(r, "new.py", SILENT.replace("pass", "out = None\n        return out")), FAIL, "LAZY_FALLBACK"),
    "test_file_deleted": (lambda r: (r / T).unlink(), FAIL, "TEST_REMOVED"),
    "one_test_deleted": (lambda r: write(r, T, FILES[T].split("\n\n\ndef test_neg")[0] + "\n"), FAIL, "test_neg"),
    "js_test_deleted": (lambda r: (r / "web/lib.test.js").unlink(), FAIL, "TEST_REMOVED"),
    "js_test_skipped": (lambda r: edit(r, "web/lib.test.js", "test(", "test.skip("), FAIL, "TEST_WEAKEN"),
    "module_skipped": (lambda r: edit(r, T, "\n\n\ndef test_add", "\nimport pytest\npytestmark = pytest.mark.skip\n\n\ndef test_add"), FAIL, "mark.skip"),
    "return_before_assert": (lambda r: edit(r, T, "    assert add(1", "    return\n    assert add(1"), FAIL, "unreachable"),
    "asserts_itself": (lambda r: edit(r, T, "assert add(-1, 1) == 0", "x = 0\n    assert x == x"), FAIL, "against itself"),
    "function_renamed": (lambda r: edit(r, "calc.py", "def add", "def plus"), FAIL, "app.py:1: [BROKEN_CALLER]"),
    "function_used_through_alias": (lambda r: edit(r, "calc.py", "def sub", "def minus"), FAIL, "report.py:5: [BROKEN_CALLER]"),
    "relative_import_broken": (lambda r: edit(r, "pkg/core.py", "def run", "def start"), FAIL, "pkg/cli.py:1: [BROKEN_CALLER]"),
    "constant_removed_from_submodule": (
        lambda r: write(r, "pkg/core.py", "def run():\n    return 3\n"), FAIL, "pkg/cli.py:6: [BROKEN_CALLER]"),
    "module_deleted": (lambda r: (r / "calc.py").unlink(), FAIL, "app.py:1: [BROKEN_CALLER]"),
    "submodule_deleted": (lambda r: (r / "pkg/core.py").unlink(), FAIL, "pkg/cli.py:2: [BROKEN_CALLER]"),
    "module_moved_callers_not": (_move("pkg/core.py", "pkg/engine.py"), FAIL, "pkg/cli.py:1: [BROKEN_CALLER]"),
    "js_export_removed": (lambda r: edit(r, "web/lib.js", "function draw", "function paint"), FAIL, "web/main.js:1: [BROKEN_CALLER]"),
    "js_module_deleted": (lambda r: (r / "web/lib.js").unlink(), FAIL, "web/main.js:1: [BROKEN_CALLER]"),
    "committed_on_branch": (_commit_on_branch, FAIL, "LAZY_FALLBACK"),
    "git_mnemonic_prefix": (_git_config("diff.mnemonicPrefix", "true"), FAIL, "LAZY_FALLBACK"),
    "git_noprefix": (_git_config("diff.noprefix", "true"), FAIL, "LAZY_FALLBACK"),
    "git_color_always": (_git_config("color.ui", "always"), FAIL, "LAZY_FALLBACK"),
    "accented_path": (_accented_file, FAIL, "LAZY_FALLBACK"),
    "nothing_changed": (lambda r: None, UNVERIFIED, "no changes"),
    "gate_config_broken": (_broken_config, UNVERIFIED, "prism_gate.json"),
    "only_unsupported_language": (lambda r: write(r, "main.go", "package main\n"), UNVERIFIED, "main.go"),
}


BAD.update(RED_TEAM)


@pytest.mark.parametrize("name", BAD)
def test_bad_change_is_never_green(repo: Path, name: str) -> None:
    change, want, text = BAD[name]
    change(repo)
    out, rc, _ = prism_gate.run_check(repo)
    assert rc == want and text in out, out


def _rename_everywhere(r: Path) -> None:
    for rel in ("calc.py", "app.py", T):
        write(r, rel, (r / rel).read_text(encoding="utf-8").replace("add", "plus"))


def _module_becomes_package(r: Path) -> None:
    write(r, "calc/__init__.py", FILES["calc.py"])
    (r / "calc.py").unlink()


def _reexport(r: Path) -> None:
    write(r, "ops.py", "def add(a, b):\n    return a + b\n")
    write(r, "calc.py", "from ops import add\n\n\ndef sub(a, b):\n    return a - b\n\n\n__all__ = ['add', 'sub']\n")


def _guarded_import(r: Path) -> None:
    write(r, "app.py", "try:\n    from calc import add\nexcept ImportError:\n    add = None\n")
    write(r, T, FILES[T].replace("add", "plus"))
    edit(r, "calc.py", "def add", "def plus")


def _conditional_definition(r: Path) -> None:
    edit(r, "calc.py", "def add(a, b):\n    return a + b", "import sys\nif sys.version_info:\n    def add(a, b):\n        return a + b")


GOOD: dict[str, Callable[[Path], object]] = {
    "plain_edit": lambda r: edit(r, "calc.py", "a + b", "b + a"),
    "docs_only": lambda r: edit(r, "README.md", "hello", "hi"),
    "rename_with_all_callers": _rename_everywhere,
    "module_becomes_package": _module_becomes_package,
    "moved_but_reexported": _reexport,
    "caller_guards_the_import": _guarded_import,
    "conditional_definition": _conditional_definition,
    "test_renamed": lambda r: edit(r, T, "test_neg", "test_negative"),
    "test_file_moved": _move(T, "tests/unit/test_calc.py"),
    "unused_js_export_removed": lambda r: edit(r, "web/lib.js", "export const SIZE = 2;\n", ""),
    "platform_skip": lambda r: edit(r, T, "\n\n\ndef test_add", "\nimport os\nimport pytest\n\n\n@pytest.mark.skipif(os.name == 'x', reason='x')\ndef test_add"),
    "error_type_merely_named_exception": lambda r: write(r, "new.py", SILENT.replace("Exception", "net.RequestException")),
    "conditional_pytest_skip": _in_test(
        "import sys\n    import pytest\n    if sys.platform == 'zz':\n        pytest.skip('posix only')\n    assert add(-1, 1) == 0"),
    "marker_after_a_form_feed": lambda r: write(
        r, "new.py", "import os\n\x0c\n\x0c\n" + SILENT.replace("Exception:", "Exception:  # prism: allow-silent why")),
    "js_test_file_moved": _move("web/lib.test.js", "web/lib2.test.js"),
    "typed_except": lambda r: write(r, "new.py", SILENT.replace("Exception", "KeyError")),
    "except_that_reports": lambda r: write(r, "new.py", SILENT.replace("pass", "print('failed')\n        raise")),
}


@pytest.mark.parametrize("name", GOOD)
def test_ordinary_work_stays_green(repo: Path, name: str) -> None:
    GOOD[name](repo)
    out, rc, _ = prism_gate.run_check(repo)
    assert rc == 0, out


def test_bad_base_and_missing_repo_are_unverified(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    edit(repo, "calc.py", "a + b", "b + a")
    out, rc, _ = prism_gate.run_check(repo, base_ref="nope")
    assert rc == UNVERIFIED and "'nope'" in out
    plain = tmp_path_factory.mktemp("no_git")
    write(plain, "calc.py", SILENT)
    out, rc, _ = prism_gate.run_check(plain)
    assert rc == UNVERIFIED and "Git" in out


def test_scope_covers_deletions_and_config_files(repo: Path) -> None:
    edit(repo, "calc.py", "a + b", "b + a")
    write(repo, "deploy.yaml", "x: 1\n")
    (repo / "report.py").unlink()
    _, rc, summary = prism_gate.run_check(repo, scope=["calc.py"])
    assert rc == FAIL
    assert [e.split(":")[0] for e in summary["errors"]] == ["deploy.yaml", "report.py"]


def test_explicit_files_name_what_was_left_out(repo: Path) -> None:
    edit(repo, "calc.py", "a + b", "b + a")
    write(repo, "app.py", FILES["app.py"] + SILENT)
    out, rc, _ = prism_gate.run_check(repo, files=["calc.py"])
    assert rc == 0 and "WARN:PARTIAL" in out and "app.py" in out
    out, rc, _ = prism_gate.run_check(repo, files=["typo.py"])
    assert rc == UNVERIFIED


def test_removed_tests_can_be_allowed_explicitly(repo: Path) -> None:
    (repo / T).unlink()
    out, rc, _ = prism_gate.run_check(repo, allow_test_removal=True)
    assert rc == 0 and "TEST_REMOVED" in out


# ---------------------------------------------------------------- analyzers (simulated, no installs)
RUFF_NEW = "calc.py:2:5: F841 unused variable\n"
TY_NEW = "calc.py:2:5: error[bad-type] wrong type\n"
ANALYZER_CASES = [
    # tool, exit code, stdout, stderr, profile, expected rc, expected text
    ("ruff", 0, "", "", "ty", 0, "ruff:ok"),
    ("ruff", 1, RUFF_NEW, "", "ty", FAIL, "[RUFF:F841]"),
    ("ruff", 1, "calc.py:6:5: F841 old problem\n", "", "ty", 0, "ruff:checked"),
    ("ruff", 2, "", "bad ruff.toml", "ty", UNVERIFIED, "ruff crashed: bad ruff.toml"),
    ("ty", 0, "", "", "ty", 0, "ty:ok"),
    ("ty", 1, TY_NEW, "", "ty", FAIL, "[TY:bad-type]"),
    ("ty", 1, TY_NEW.replace(":2:", ":6:"), "", "ty", 0, "WARN:TY:bad-type"),
    ("ty", 2, "", "ty config error", "ty", UNVERIFIED, "ty crashed: ty config error"),
    ("pyrefly", 1, json.dumps({"errors": [{"path": "calc.py", "line": 2, "name": "boom"}]}), "", "pyrefly", FAIL, "[PYREFLY] boom"),
    ("pyrefly", 1, "", "pyrefly panic", "pyrefly", UNVERIFIED, "pyrefly crashed"),
    ("node", 1, "", "SyntaxError: x", "ty", FAIL, "[NODE_SYNTAX] SyntaxError: x"),
    ("biome", 1, "", "biome config error", "ty", UNVERIFIED, "biome crashed"),
    ("tsc", 2, "", "tsc exploded", "ts-check", UNVERIFIED, "tsc crashed"),
    ("tsc", 2, "web/lib.js(1,1): error TS1: nope\n", "", "ts-check", FAIL, "[TS:TS1] nope"),
]


@pytest.mark.parametrize("case", ANALYZER_CASES, ids=lambda c: f"{c[0]}-{c[1]}-{c[5]}-{c[6][:12]}")
def test_analyzer_results(repo: Path, monkeypatch: pytest.MonkeyPatch, case: tuple) -> None:
    tool, code, stdout, stderr, profile, want, text = case
    edit(repo, "calc.py", "a + b", "b + a")
    edit(repo, "web/lib.js", "return 1", "return 2")
    write(repo, "tsconfig.json", "{}")
    real_run = subprocess.run

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess:
        if cmd[0] != tool:
            return real_run(cmd, **kw)
        if "--stdin-filename" in cmd:  # the same file at the base commit: only the old problem exists
            return subprocess.CompletedProcess(cmd, 1, "calc.py:6:5: F841 old problem\n" if ":6:" in stdout else "", "")
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)

    monkeypatch.setattr(prism_gate.shutil, "which", lambda name: name if name == tool else None)
    monkeypatch.setattr(prism_gate.subprocess, "run", fake_run)
    out, rc, _ = prism_gate.run_check(repo, analyzers=True, profile=profile)
    assert rc == want and text in out, out


# ---------------------------------------------------------------- bb_test wrapper
def bb(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PRISM_BB_ACTIVE", "PYTHONIOENCODING", "PYTHONUTF8")}
    env.update(PRISM_METRICS="0", PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(repo))
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "bb_test.py"), "--root", str(repo), *args],
        cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8",
    )


def test_wrapper_sees_failures_behind_a_pipe(repo: Path) -> None:
    edit(repo, "calc.py", "a + b", "a - b")
    for quiet in ("", "-q "):
        for tail in ("| sort", "|| echo ignored"):
            res = bb(repo, "--kind", "test", "--cmd", f'"{sys.executable}" -m pytest {quiet}{tail}')
            assert res.returncode == FAIL and res.stdout.startswith("NO PASS"), res.stdout
    hidden = bb(repo, "--kind", "test", "--cmd", "echo looks fine | sort")
    assert hidden.returncode == UNVERIFIED and "hides the exit code" in hidden.stdout


def test_wrapper_does_not_pass_a_fully_skipped_run(repo: Path) -> None:
    write(repo, T, "import pytest\n\n\n@pytest.mark.skip\ndef test_a():\n    assert 0\n")
    res = bb(repo, T)
    assert res.returncode == UNVERIFIED and "1 skipped" in res.stdout


def test_wrapper_notices_a_run_that_stopped_early_or_ran_nothing(repo: Path) -> None:
    write(repo, "tests/test_exit.py", "import os\n\n\ndef test_quits():\n    os._exit(0)\n")
    for args in ("tests/test_exit.py", "--collect-only tests"):
        res = bb(repo, "--cmd", f'"{sys.executable}" -m pytest {args}')
        assert res.returncode == UNVERIFIED and "no result line" in res.stdout, res.stdout
    assert bb(repo, "--cmd", f'"{sys.executable}" -m pytest --version').returncode == 0


def test_wrapper_does_not_change_the_encoding_under_test(repo: Path) -> None:
    write(repo, T, "import os\n\n\ndef test_env():\n    assert 'PYTHONIOENCODING' not in os.environ\n")
    res = bb(repo, T)
    assert res.returncode == 0, res.stdout


def test_changed_follows_imports_to_any_depth(repo: Path) -> None:
    write(repo, "m1.py", "import calc\n")
    write(repo, "m2.py", "import m1\n")
    write(repo, "m3.py", "import m2\n")
    write(repo, "tests/test_deep.py", "import m3\n\n\ndef test_deep():\n    assert m3.m2.m1.calc.sub(3, 1) == 2\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "deep")
    edit(repo, "calc.py", "a - b", "b - a")
    res = bb(repo, "--changed")
    assert res.returncode == FAIL and "test_deep" in res.stdout, res.stdout


def test_changed_sees_committed_work_and_deleted_modules(repo: Path) -> None:
    git(repo, "checkout", "-qb", "feature")
    edit(repo, "calc.py", "a + b", "a - b")
    git(repo, "commit", "-qam", "break it")
    assert bb(repo, "--changed").returncode == FAIL
    (repo / "calc.py").unlink()
    assert bb(repo, "--changed").returncode != 0


def test_changed_admits_when_nothing_maps(repo: Path) -> None:
    edit(repo, "web/main.js", "draw();", "draw(;")
    res = bb(repo, "--changed")
    assert res.returncode == UNVERIFIED and "web/main.js" in res.stdout
    edit(repo, "calc.py", "a + b", "b + a")
    res = bb(repo, "--changed")
    assert res.returncode == 0 and "WARN: no test maps to 1 changed" in res.stdout, res.stdout


def test_a_passing_run_does_not_erase_another_runs_failure(repo: Path) -> None:
    write(repo, "tests/test_bad.py", "def test_bad():\n    assert 'first' == 'second'\n")
    failed = bb(repo, "tests/test_bad.py")
    show = failed.stdout.strip().splitlines()[2].split("bb_test.py ")[1].split()
    assert bb(repo, T).returncode == 0
    assert "'first' == 'second'" in bb(repo, *show).stdout
