#!/usr/bin/env python3
"""PromptPrism v3 — Diff-Scoped Deterministic Hallucination & Quality Gate (stdlib only).

Runs zero-token AST, tokenize, gravity, test-integrity, hot-path, and coupling checks
strictly on changed hunks/files, plus optional HEAD-delta-filtered external analyzers
(`ruff`, `ty`, opt-in `pyrefly`, `biome lint`, opt-in `tsconfig`-gated TS 7, `node --check`).

Wire format: `<file>:<line>: [<CODE>] <msg>` (parsed cleanly by `scripts/bb_test.py`).
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import tokenize
from typing import Any

SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import prism_diff  # type: ignore[import-not-found]
import repo_graph  # type: ignore[import-not-found]

DEFAULT_CFG: dict[str, Any] = {
    "soft_py_loc": 650,
    "hard_py_loc": 850,
    "soft_js_loc": 500,
    "hard_js_loc": 650,
    "monolith_warn_delta": 25,
    "monolith_hard_delta": 80,
    "hot_paths": [],
    "critical_files": [],
    "forbidden_patterns": [],
    "pyrefly_baseline": "",
    "loop_policy": "solo_opt_in",
}
ALLOW_SILENT_RE = re.compile(r"#\s*prism:\s*allow-silent\b", re.IGNORECASE)
ALLOW_TEST_RE = re.compile(r"#\s*prism:\s*allow-test-edit\b", re.IGNORECASE)
TODO_RE = re.compile(r"#\s*(TODO|FIXME|HACK|PLACEHOLDER|STUB)\b", re.IGNORECASE)
RUFF_LINE_RE = re.compile(r"^(?P<file>(?:[A-Za-z]:[\\/])?[^:]+):(?P<line>\d+):(?:\d+:)?\s*(?P<code>[A-Z]+\d+)\s+(?P<msg>.*)$")
TY_LINE_RE = re.compile(r"^(?P<file>(?:[A-Za-z]:[\\/])?[^:]+):(?P<line>\d+):(?:\d+:)?\s*(?P<sev>error|warning)\[(?P<code>[^\]]+)\]\s*(?P<msg>.*)$")
TS_LINE_RE = re.compile(r"^([^(\r\n]+)\((\d+),\d+\):\s*error\s+(TS\d+):\s*(.*)$")
JS_SKIP_RE = re.compile(r"\b(?:it|test|describe|suite)\.(?:skip|only|todo)\s*\(|\bx(?:it|describe|test)\s*\(")
# Conditional skips (`skipif`, `skipUnless`) are normal for platform-specific tests.
SKIP_RE = re.compile(r"(?:^|\.)(?:mark\.skip|mark\.xfail|pytest\.skip|pytest\.xfail|unittest\.skip|unittest\.SkipTest|skipTest)$")
MARKER_RE = re.compile(r"#\s*prism:\s*allow-(?:silent|test-edit)\b", re.IGNORECASE)
BROAD_ERRORS = frozenset({"Exception", "BaseException", "builtins.Exception", "builtins.BaseException", "AssertionError"})
RULE_FILES = (".agents/prism_gate.json", ".agents/couplings.json")
EXIT_UNVERIFIED = 3  # nothing failed, but the gate could not check what it was asked to check
UNFILTERED_RUFF = ("E9", "F821", "F822", "F823")


def load_gate_config(root: Path, problems: list[str] | None = None) -> dict[str, Any]:
    """Load `.agents/prism_gate.json`. A broken file is appended to `problems`, never ignored quietly."""
    cfg = dict(DEFAULT_CFG)
    p = root / ".agents" / "prism_gate.json"
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("expected a JSON object")
            cfg.update(raw)
        except (OSError, ValueError) as exc:
            if problems is not None:
                problems.append(f".agents/prism_gate.json is unreadable ({exc}), so its rules did not run")
    return cfg


def _head_text(root: Path, rel: str | None, base_ref: str | None) -> str | None:
    return prism_diff.file_at(root, base_ref, rel)


_is_test_file = prism_diff.is_test_file


def _norm_scope(raw: str, root: Path) -> str:
    return repo_graph._norm_rel(raw, root)


def collect_changes(
    root: Path, *, files: list[str] | None = None, base_ref: str | None = None
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Changed source files with added line numbers, plus warnings (used by the router)."""
    diff = prism_diff.collect_diff(root, base_ref)
    scoped = [_norm_scope(f, root) for f in (files or []) if f.strip()]
    changes = (diff.narrowed(scoped) if scoped else diff).changes
    warnings = [f".:0: [WARN:UNVERIFIED] {p}" for p in diff.problems]
    if not scoped and len(changes) > 10:
        warnings.append(f".:0: [WARN] unscoped check over {len(changes)} dirty files; pass explicit <files...> to focus")
    return changes, warnings


def _module_exports(path: Path) -> tuple[set[str], bool]:
    try:
        return prism_diff.py_exports(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return set(), True


def _is_silent_handler(handler: ast.ExceptHandler) -> bool:
    if not _is_broad(handler.type):
        return False
    *setup, stmt = handler.body
    local_names = set()
    for s in setup:  # `x = None; return x` is as silent as `return None`
        if not (isinstance(s, ast.Assign) and isinstance(s.value, ast.Constant) and all(isinstance(t, ast.Name) for t in s.targets)):
            return False
        local_names.update(t.id for t in s.targets if isinstance(t, ast.Name))
    if isinstance(stmt, (ast.Pass, ast.Continue)) or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis):
        return True
    if isinstance(stmt, ast.Return):
        val = stmt.value
        if isinstance(val, ast.Name) and val.id in local_names:
            return True
        if val is None or (isinstance(val, ast.Constant) and val.value in (None, "", 0, False)):
            return True
        if isinstance(val, (ast.List, ast.Dict, ast.Tuple, ast.Set)) and not getattr(val, "elts", getattr(val, "keys", [])):
            return True
    return False


def _is_stub_body(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    stmts = list(fn.body)
    if stmts and isinstance(stmts[0], ast.Expr) and isinstance(stmts[0].value, ast.Constant) and isinstance(stmts[0].value.value, str):
        stmts = stmts[1:]
    if len(stmts) != 1:
        return False
    s = stmts[0]
    if isinstance(s, ast.Pass) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and s.value.value is Ellipsis):
        return True
    if isinstance(s, ast.Raise) and s.exc is not None:
        return "NotImplementedError" in ast.unparse(s.exc)
    return False


def _is_broad(handled: ast.expr | None) -> bool:
    """`except:`, `except Exception` and friends. A name like `RequestException` is a specific error."""
    if handled is None:
        return True
    return any(ast.unparse(t) in BROAD_ERRORS for t in (handled.elts if isinstance(handled, ast.Tuple) else [handled]))


def _always_true(test: ast.expr) -> bool:
    if isinstance(test, ast.Constant):
        return bool(test.value)
    if isinstance(test, ast.Tuple):  # `assert (x == 1, "message")`
        return bool(test.elts)
    if isinstance(test, ast.BoolOp):
        return (any if isinstance(test.op, ast.Or) else all)(_always_true(v) for v in test.values)
    return isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(test.operand, ast.Constant) and not test.operand.value


def _same_value(left: ast.expr, right: ast.expr) -> bool:
    return ast.dump(left) == ast.dump(right)


def _assert_problem(node: ast.AST) -> str:
    """Why an assertion cannot fail ("" if it can)."""
    if isinstance(node, ast.Assert):
        if _always_true(node.test):
            return "trivial constant assertion"
        test = node.test
        if isinstance(test, ast.Compare) and isinstance(test.ops[0], (ast.Eq, ast.Is, ast.LtE, ast.GtE)) and _same_value(test.left, test.comparators[-1]):
            return "asserts a value against itself"
    elif isinstance(node, ast.Call) and node.args:
        name = ast.unparse(node.func)
        if name.endswith("assertTrue") and _always_true(node.args[0]):
            return "trivial constant assertTrue"
        if name.endswith("assertEqual") and _same_value(node.args[0], node.args[1]):
            return "asserts a value against itself"
    return ""


def _disabled_by(node: ast.AST, skip_names: set[str]) -> str:
    """How a node stops tests from running ("" if it does not)."""
    if isinstance(node, (ast.Attribute, ast.Name)):
        name = ast.unparse(node)
        return f"newly added skip/xfail ({name})" if SKIP_RE.search(name) or name in skip_names else ""
    if isinstance(node, ast.Call) and node.args:
        kind = ast.unparse(node.func).rpartition(".")[2].lower()
        first = node.args[0]
        if (kind == "skipif" and _always_true(first)) or (kind == "skipunless" and isinstance(first, ast.Constant) and not first.value):
            return "skip condition that always holds"
    if isinstance(node, ast.Assign):
        names = {ast.unparse(t).rpartition(".")[2] for t in node.targets}
        if names & {"collect_ignore", "collect_ignore_glob"} or ("__test__" in names and ast.unparse(node.value) == "False"):
            return "hides tests from pytest"
    return ""


def _check_test_weakening(rel: str, tree: ast.Module, lines: list[str], added: set[int], errors: list[str], warnings: list[str]) -> None:
    unreachable: set[int] = set()
    conditional: set[int] = set()
    skip_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            unreachable.update(s.lineno for s in node.body[:-1] if isinstance(s, ast.Return))
        elif isinstance(node, ast.If) and not _always_true(node.test):
            conditional.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
        elif isinstance(node, ast.ImportFrom) and node.module in ("pytest", "unittest"):
            skip_names.update(a.asname or a.name for a in node.names if a.name in ("skip", "xfail", "SkipTest"))
    found: set[tuple[int, str, bool]] = set()
    for node in ast.walk(tree):
        lno = getattr(node, "lineno", 0)
        if lno not in added or ALLOW_TEST_RE.search(lines[lno - 1]):
            continue
        weak = _assert_problem(node)
        disabled = "return makes the rest of the test unreachable" if isinstance(node, ast.Return) and lno in unreachable else _disabled_by(node, skip_names)
        if weak and any(isinstance(n, ast.Call) for n in ast.walk(node) if n is not node):
            found.add((lno, "asserts a call against itself (only proves determinism)" if "itself" in weak else weak, "itself" not in weak))
        elif weak:
            found.add((lno, weak, True))
        elif disabled:
            found.add((lno, disabled, lno not in conditional))  # `if win32: pytest.skip()` is ordinary
    for lno, why, is_error in sorted(found):
        (errors if is_error else warnings).append(f"{rel}:{lno}: [{'' if is_error else 'WARN:'}TEST_WEAKEN] {why}")


def _count_test_asserts(source: str) -> int:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return 0
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.Assert)
        or (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr.startswith("assert"))
    )


def _check_python_file(
    root: Path,
    rel: str,
    info: dict[str, Any],
    get_graph: Any,
    cfg: dict[str, Any],
    errors: list[str],
    warnings: list[str],
) -> None:
    fp = root / rel
    if not fp.is_file():
        return
    source = fp.read_text(encoding="utf-8", errors="replace")
    lines = source.split("\n")  # like Git and Python: `splitlines` would also split on form feeds
    added = {n for n in info["added"] if n <= len(lines)}
    is_test = _is_test_file(rel)

    if not is_test:
        for ln_no in sorted(added):
            if TODO_RE.search(lines[ln_no - 1]):
                warnings.append(f"{rel}:{ln_no}: [WARN:LAZY_FALLBACK] placeholder/TODO marker added")
    warnings.extend(f"{rel}:{n}: [WARN:ESCAPE] a check is switched off here" for n in sorted(added) if MARKER_RE.search(lines[n - 1]))

    near_cap = len(lines) >= int(cfg["soft_py_loc"]) - 50
    try:
        semis = Counter(tok.start[0] for tok in tokenize.generate_tokens(io.StringIO(source).readline) if tok.type == tokenize.OP and tok.string == ";" and tok.start[0] in added)
        for ln_no, count in sorted(semis.items()):
            if count >= 2 or near_cap:
                errors.append(f"{rel}:{ln_no}: [ANTI_GOLF] {count + 1} semicolon-packed statements")
            else:
                warnings.append(f"{rel}:{ln_no}: [WARN:ANTI_GOLF] semicolon-packed statements")
    except (tokenize.TokenError, SyntaxError):  # reported as [SYNTAX] just below
        pass

    try:
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        errors.append(f"{rel}:{exc.lineno or 1}: [SYNTAX] {exc.msg}")
        return

    # [LOCAL_IMPORT] (lazily build RepoGraph only if added ImportFrom nodes exist)
    added_imports = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.lineno in added]
    if added_imports:
        guarded = prism_diff.guarded_import_lines(tree)
        graph = get_graph()
        export_cache: dict[str, tuple[set[str], bool]] = {}
        for node in added_imports:
            if node.lineno in guarded:
                continue
            target = prism_diff.resolve_from_import(graph, rel, node)
            if not target or target == rel:
                continue
            if target not in export_cache:
                export_cache[target] = _module_exports(root / target)
            syms, dynamic = export_cache[target]
            if dynamic:
                continue
            pkg_dir = (root / target).parent if target.endswith("__init__.py") else None
            for alias in node.names:
                if alias.name == "*" or alias.name in syms:
                    continue
                if pkg_dir and ((pkg_dir / f"{alias.name}.py").is_file() or (pkg_dir / alias.name / "__init__.py").is_file()):
                    continue
                errors.append(f"{rel}:{node.lineno}: [LOCAL_IMPORT] '{alias.name}' not found in {target}")

    # [LAZY_FALLBACK]
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            end_ln = node.end_lineno or node.lineno
            if any(ln in added for ln in range(node.lineno, end_ln + 1)) and _is_silent_handler(node):
                if not any(ALLOW_SILENT_RE.search(c) for c in lines[max(0, node.lineno - 2) : min(len(lines), end_ln)]):
                    errors.append(f"{rel}:{node.lineno}: [LAZY_FALLBACK] silent broad/bare except")
        elif isinstance(node, (ast.With, ast.AsyncWith)) and node.lineno in added:
            calls = [i.context_expr for i in node.items if isinstance(i.context_expr, ast.Call)]
            if any(ast.unparse(c.func).endswith("suppress") and any(_is_broad(a) for a in c.args) for c in calls):
                if not ALLOW_SILENT_RE.search("\n".join(lines[max(0, node.lineno - 2) : node.lineno])):
                    errors.append(f"{rel}:{node.lineno}: [LAZY_FALLBACK] suppress() hides every error")
        elif not is_test and not rel.endswith(".pyi") and isinstance(node, ast.ClassDef):
            is_proto = any("Protocol" in ast.unparse(b) or "ABC" in ast.unparse(b) for b in node.bases)
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.lineno in added:
                    decs = {ast.unparse(d) for d in item.decorator_list}
                    if not is_proto and not any(k in d for d in decs for k in ("abstractmethod", "overload")) and _is_stub_body(item):
                        errors.append(f"{rel}:{item.lineno}: [LAZY_FALLBACK] empty/NotImplementedError stub in '{item.name}'")
    for node in tree.body:
        if not is_test and not rel.endswith(".pyi") and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.lineno in added:
            if not any("overload" in ast.unparse(d) for d in node.decorator_list) and _is_stub_body(node):
                errors.append(f"{rel}:{node.lineno}: [LAZY_FALLBACK] empty/NotImplementedError stub in '{node.name}'")

    if is_test:
        _check_test_weakening(rel, tree, lines, added, errors, warnings)

    # [HOT_PATH] (config-driven only)
    hot_globs = [str(g) for g in (cfg.get("hot_paths") or [])]
    if hot_globs and any(repo_graph._glob_match(rel, g) for g in hot_globs):
        for node in ast.walk(tree):
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and sub.lineno in added and isinstance(sub.func, ast.Attribute) and isinstance(sub.func.value, ast.Name):
                        pair = f"{sub.func.value.id}.{sub.func.attr}"
                        if pair == "re.compile":
                            errors.append(f"{rel}:{sub.lineno}: [HOT_PATH] re.compile() inside loop")
                        elif pair in ("re.search", "re.match", "json.loads", "json.dumps"):
                            warnings.append(f"{rel}:{sub.lineno}: [WARN:HOT_PATH] {pair}() inside loop")
    for fp_rule in cfg.get("forbidden_patterns") or []:
        if not isinstance(fp_rule, dict) or not fp_rule.get("pattern"):
            continue
        if any(repo_graph._glob_match(rel, str(e)) for e in (fp_rule.get("exclude") or [])):
            continue
        try:
            rx = re.compile(str(fp_rule["pattern"]))
        except re.error as exc:
            errors.append(f".agents/prism_gate.json:0: [CONFIG] invalid forbidden pattern {fp_rule['pattern']!r} ({exc})")
            continue
        for ln_no in sorted(added):
            if rx.search(lines[ln_no - 1]):
                errors.append(f"{rel}:{ln_no}: [HOT_PATH] {fp_rule.get('message') or 'forbidden pattern'}")


def _check_gravity(
    root: Path, rel: str, info: dict[str, Any], cfg: dict[str, Any], strict: bool, errors: list[str], warnings: list[str]
) -> None:
    if _is_test_file(rel) or not (root / rel).is_file():
        return
    ext = Path(rel).suffix.lower()
    is_py, is_js = ext in (".py", ".pyi"), ext in repo_graph.JS_TS_EXTS
    if not (is_py or is_js):
        return
    soft = int(cfg["soft_py_loc"] if is_py else cfg["soft_js_loc"])
    hard = int(cfg["hard_py_loc"] if is_py else cfg["hard_js_loc"])
    new_loc = len((root / rel).read_bytes().splitlines())
    head_src = _head_text(root, info.get("old_path"), info.get("base_ref"))
    head_loc = len((head_src or "").encode().splitlines())
    delta = new_loc - head_loc
    if head_loc <= hard:
        if new_loc > hard:
            errors.append(f"{rel}:1: [GRAVITY] LOC ceiling exceeded ({new_loc} > {hard})")
        elif new_loc > soft and delta > 0:
            warnings.append(f"{rel}:1: [WARN:GRAVITY] LOC over soft budget ({new_loc}/{soft}, +{delta})")
    elif delta > int(cfg["monolith_hard_delta"]) or (strict and delta > int(cfg["monolith_warn_delta"])):
        errors.append(f"{rel}:1: [GRAVITY] monolith grew +{delta} LOC ({head_loc}->{new_loc}); extract a helper")
    elif delta > int(cfg["monolith_warn_delta"]):
        warnings.append(f"{rel}:1: [WARN:GRAVITY] monolith grew +{delta} LOC ({head_loc}->{new_loc})")


def _crash_reason(proc: subprocess.CompletedProcess[str]) -> str:
    text = f"{proc.stderr or ''}\n{proc.stdout or ''}"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return " / ".join(lines[:2])[:200] or f"exit {proc.returncode}"


def _check_js_tests(root: Path, rel: str, added: set[int], errors: list[str]) -> None:
    lines = (root / rel).read_text(encoding="utf-8", errors="replace").split("\n")
    for ln_no in sorted(added):
        if JS_SKIP_RE.search(lines[ln_no - 1]):
            errors.append(f"{rel}:{ln_no}: [TEST_WEAKEN] newly added skip/only")


def _active_python(root: Path) -> str:
    roots = [Path(os.environ["VIRTUAL_ENV"])] if os.environ.get("VIRTUAL_ENV") else []
    roots.extend([root / ".venv", root / "venv"])
    for base in roots:
        for sub in ("Scripts/python.exe", "bin/python"):
            if (base / sub).is_file():
                return str(base / sub)
    return sys.executable


def _has_ruff_config(root: Path) -> bool:
    if (root / "ruff.toml").is_file() or (root / ".ruff.toml").is_file():
        return True
    pp = root / "pyproject.toml"
    return pp.is_file() and "[tool.ruff" in pp.read_text(encoding="utf-8", errors="replace")


def _run_ruff_delta(root: Path, py_files: list[str], changes: dict[str, dict[str, Any]], errors: list[str], problems: list[str]) -> str:
    if not py_files:
        return "ruff:skip"
    exe = shutil.which("ruff")
    if not exe:
        return "ruff:missing"
    base_flags = ["check", "--output-format", "concise", "--no-fix"]
    if not _has_ruff_config(root):
        base_flags.extend(["--isolated", "--select", "E9,F,B"])
    proc = subprocess.run([exe, *base_flags, *py_files], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, check=False)
    if proc.returncode == 0:
        return "ruff:ok"
    if proc.returncode != 1:
        problems.append(f"ruff crashed: {_crash_reason(proc)}")
        return "ruff:failed"
    cur_by_file: dict[str, list[tuple[int, str, str]]] = {}
    for ln in (proc.stdout or "").splitlines():
        m = RUFF_LINE_RE.match(ln.strip())
        if m:
            cur_by_file.setdefault(_norm_scope(m.group("file"), root), []).append((int(m.group("line")), m.group("code"), m.group("msg")))
    for rel, diags in cur_by_file.items():
        info = changes.get(rel, {})
        head_src = _head_text(root, info.get("old_path"), info.get("base_ref"))
        head_counts: Counter[str] = Counter()
        if head_src is not None:
            hp = subprocess.run([exe, *base_flags, "--stdin-filename", rel, "-"], input=head_src, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, check=False)
            for hln in (hp.stdout or "").splitlines():
                hm = RUFF_LINE_RE.match(hln.strip())
                if hm:
                    head_counts[hm.group("code")] += 1
        cur_counts, added, emitted = Counter(c for _, c, _ in diags), info.get("added", set()), Counter()
        for lno, code, msg in diags:
            delta_new = cur_counts[code] - head_counts[code]
            if code.startswith(UNFILTERED_RUFF) or (delta_new > 0 and (lno in added or emitted[code] < delta_new)):
                errors.append(f"{rel}:{lno}: [RUFF:{code}] {msg}")
                emitted[code] += 1
    return "ruff:checked"


def _run_py_types(
    root: Path, py_files: list[str], changes: dict[str, dict[str, Any]], profile: str, cfg: dict[str, Any], errors: list[str], warnings: list[str], problems: list[str]
) -> str:
    if not py_files:
        return f"{profile}:skip"
    py_exe = _active_python(root)
    if profile == "pyrefly":
        exe = shutil.which("pyrefly")
        if not exe:
            return "pyrefly:missing"
        cmd = [exe, "check", "--output-format", "json", "--python-interpreter-path", py_exe]
        bl = str(cfg.get("pyrefly_baseline") or "").strip()
        if bl and (root / bl).is_file():
            cmd.extend(["--baseline", bl])
        proc = subprocess.run([*cmd, *py_files], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, check=False)
        raw = proc.stdout or ""
        try:
            payload = json.loads(raw[raw.find("{") :] if "{" in raw else "{}")
            items = payload.get("errors", [])
        except ValueError:
            items = []
        if proc.returncode != 0 and not items:
            problems.append(f"pyrefly crashed: {_crash_reason(proc)}")
            return "pyrefly:failed"
        for item in items:
            if not isinstance(item, dict):
                continue
            rel, lno = _norm_scope(str(item.get("path") or ""), root), int(item.get("line") or 1)
            msg = str(item.get("concise_description") or item.get("description") or item.get("name") or "type error")
            added = changes.get(rel, {}).get("added", set())
            (errors if (bl or lno in added or (lno - 1) in added or (lno + 1) in added) else warnings).append(
                f"{rel}:{lno}: [{'PYREFLY' if (bl or lno in added or (lno - 1) in added or (lno + 1) in added) else 'WARN:PYREFLY'}] {msg}"
            )
        return "pyrefly:checked"

    exe = shutil.which("ty")
    if not exe:
        return "ty:missing"
    search_paths = ["."]
    for rel in py_files:
        parent = Path(rel).parent.as_posix()
        if parent != "." and not (root / parent / "__init__.py").is_file() and parent not in search_paths:
            search_paths.append(parent)
    extra_args = [tok for sp in search_paths for tok in ("--extra-search-path", sp)]
    proc = subprocess.run([exe, "check", "--output-format", "concise", *extra_args, "--python", py_exe, *py_files], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, check=False)
    if proc.returncode == 0:
        return "ty:ok"
    if proc.returncode != 1:
        problems.append(f"ty crashed: {_crash_reason(proc)}")
        return "ty:failed"
    for ln in (proc.stdout or "").splitlines():
        m = TY_LINE_RE.match(ln.strip())
        if not m:
            continue
        rel, lno, code, msg = _norm_scope(m.group("file"), root), int(m.group("line")), m.group("code"), m.group("msg")
        added = changes.get(rel, {}).get("added", set())
        if lno in added or (lno - 1) in added or (lno + 1) in added or changes.get(rel, {}).get("untracked"):
            errors.append(f"{rel}:{lno}: [TY:{code}] {msg}")
        else:
            warnings.append(f"{rel}:{lno}: [WARN:TY:{code}] {msg}")
    return "ty:checked"


def _run_js_analyzers(
    root: Path, js_files: list[str], changes: dict[str, dict[str, Any]], profile: str, errors: list[str], warnings: list[str], problems: list[str]
) -> list[str]:
    tags: list[str] = []
    if not js_files:
        return tags
    node = shutil.which("node")
    if node:
        for rel in js_files:
            if Path(rel).suffix.lower() in (".js", ".mjs", ".cjs"):
                p = subprocess.run([node, "--check", rel], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, check=False)
                if p.returncode != 0:
                    first = next((l.strip() for l in (p.stderr or p.stdout).splitlines() if l.strip()), "syntax error")
                    errors.append(f"{rel}:1: [NODE_SYNTAX] {first}")
        tags.append("node:checked")

    biome = shutil.which("biome")
    if biome:
        bp = subprocess.run([biome, "lint", "--diagnostic-level=error", "--reporter=json", *js_files], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, check=False)
        raw = bp.stdout or ""
        try:
            diags = json.loads(raw[raw.find("{") :] if "{" in raw else "{}").get("diagnostics", [])
        except ValueError:
            diags = []
        if bp.returncode != 0 and not diags:
            problems.append(f"biome crashed: {_crash_reason(bp)}")
        for d in diags:
            loc = d.get("location") or {}
            rel = _norm_scope(str((loc.get("path") or {}).get("file") or ""), root)
            if rel not in changes:
                continue
            span = loc.get("span") or [0, 0]
            src_txt = (root / rel).read_text(encoding="utf-8", errors="replace") if (root / rel).is_file() else ""
            lno = src_txt.count("\n", 0, int(span[0])) + 1 if src_txt else 1
            cat, msg, added = str(d.get("category") or "lint"), str(d.get("description") or "lint"), changes[rel]["added"]
            if "parse" in cat or "noUndeclaredVariables" in cat or lno in added or (lno - 1) in added:
                errors.append(f"{rel}:{lno}: [BIOME:{cat}] {msg}")
            else:
                warnings.append(f"{rel}:{lno}: [WARN:BIOME:{cat}] {msg}")
        tags.append("biome:checked")

    if profile == "ts-check":
        ts_cfg = next((c for c in ("tsconfig.json", "jsconfig.json") if (root / c).is_file()), None)
        ts_exe = shutil.which("tsgo") or shutil.which("tsc")
        if ts_cfg and ts_exe:
            tp = subprocess.run([ts_exe, "-p", ts_cfg, "--noEmit"], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False, check=False)
            if tp.returncode != 0 and not any(TS_LINE_RE.match(ln.strip()) for ln in (tp.stdout or "").splitlines()):
                problems.append(f"{Path(ts_exe).stem} crashed: {_crash_reason(tp)}")
            for ln in (tp.stdout or "").splitlines():
                m = TS_LINE_RE.match(ln.strip())
                if not m:
                    continue
                rel, lno = _norm_scope(m.group(1), root), int(m.group(2))
                if rel in changes:
                    added = changes[rel]["added"]
                    if lno in added or (lno - 1) in added or changes[rel]["untracked"]:
                        errors.append(f"{rel}:{lno}: [TS:{m.group(3)}] {m.group(4)}")
                    else:
                        warnings.append(f"{rel}:{lno}: [WARN:TS:{m.group(3)}] {m.group(4)}")
            tags.append("ts:checked")
        else:
            tags.append("ts:skip(no-tsconfig)")
    return tags


def run_check(
    root: Path,
    *,
    files: list[str] | None = None,
    base_ref: str | None = None,
    scope: list[str] | None = None,
    analyzers: bool = False,
    profile: str = "ty",
    strict: bool = False,
    check_refs: bool = True,
    allow_test_removal: bool = False,
) -> tuple[str, int, dict[str, Any]]:
    t0 = time.perf_counter()
    root = root.resolve()
    problems: list[str] = []
    errors: list[str] = []
    warnings: list[str] = []
    cfg = load_gate_config(root, problems)
    diff = prism_diff.collect_diff(root, base_ref)
    problems.extend(diff.problems)
    for rule in RULE_FILES:
        if rule in diff.removed:
            errors.append(f"{rule}:0: [RULES_REMOVED] this diff deletes the project's own checks")
        elif rule in diff.other and prism_diff.file_at(root, diff.base, rule) is not None:
            warnings.append(f"{rule}:0: [WARN:RULES_CHANGED] this diff edits the rules it is checked by")
    scoped = [_norm_scope(f, root) for f in (files or []) if f.strip()]
    touched = diff.all_paths()
    if scoped:
        skipped = touched
        diff = diff.narrowed(scoped)
        skipped = {p for p in skipped - diff.all_paths() if not prism_diff.is_doc(p)}
        if skipped:
            warnings.append(f".:0: [WARN:PARTIAL] {len(skipped)} other changed file(s) not checked: {', '.join(sorted(skipped)[:4])}")
    changes = diff.changes

    if scope:
        allowed = {_norm_scope(s, root) for s in scope if s.strip()}
        for rel in sorted(diff.all_paths()):
            if rel not in allowed and not _is_test_file(rel):
                errors.append(f"{rel}:1: [SCOPE] edited outside declared contract scope")

    graph_box: list[repo_graph.RepoGraph] = []

    def get_graph() -> repo_graph.RepoGraph:
        if not graph_box:
            g = repo_graph.RepoGraph(root=root, use_cache=True)
            g.build()
            graph_box.append(g)
        return graph_box[0]

    head_asserts = cur_asserts = 0
    for rel, info in sorted(changes.items()):
        _check_gravity(root, rel, info, cfg, strict, errors, warnings)
        if Path(rel).suffix.lower() in repo_graph.JS_TS_EXTS and _is_test_file(rel):
            _check_js_tests(root, rel, info["added"], errors)
        if rel.endswith((".py", ".pyi")):
            _check_python_file(root, rel, info, get_graph, cfg, errors, warnings)
            if _is_test_file(rel) and (root / rel).is_file():
                old_src = _head_text(root, info.get("old_path"), info.get("base_ref"))
                if old_src is not None:
                    head_asserts += _count_test_asserts(old_src)
                    cur_asserts += _count_test_asserts((root / rel).read_text(encoding="utf-8", errors="replace"))
    if cur_asserts < head_asserts:
        warnings.append(f"tests:0: [WARN:TEST_WEAKEN] net assertions decreased ({head_asserts} -> {cur_asserts})")

    errors.extend(prism_diff.find_broken_callers(root, diff))
    same = prism_diff.find_same_code(root, diff, touched)
    warnings[:0] = same[:3] + ([f".:0: [WARN:SAME_CODE] and {len(same) - 3} more file(s)"] if len(same) > 3 else [])
    (warnings if allow_test_removal else errors).extend(prism_diff.find_removed_tests(root, diff))

    if (root / ".agents" / "couplings.json").is_file():
        c_scope = None if strict else diff.all_paths()
        c_out, c_rc = repo_graph.verify_couplings(root, check_refs=check_refs, strict=strict, changed_files=c_scope)
        diff.other.discard(".agents/couplings.json")
        if c_rc != 0:
            errors.extend(c_out.splitlines()[:-1])

    analyzer_tags: list[str] = []
    if analyzers:
        py_files = [r for r in sorted(changes) if r.endswith(".py") and (root / r).is_file()]
        js_files = [r for r in sorted(changes) if Path(r).suffix.lower() in repo_graph.JS_TS_EXTS and (root / r).is_file()]
        analyzer_tags.append(_run_ruff_delta(root, py_files, changes, errors, problems))
        analyzer_tags.append(_run_py_types(root, py_files, changes, "pyrefly" if profile == "pyrefly" else "ty", cfg, errors, warnings, problems))
        analyzer_tags.extend(_run_js_analyzers(root, js_files, changes, profile, errors, warnings, problems))

    checkable = (*prism_diff.PY_EXTS, *repo_graph.JS_TS_EXTS)
    unchecked = sorted(p for p in diff.other | {c for c in changes if not c.endswith(checkable)} if not prism_diff.is_doc(p))
    if not diff.all_paths() and not problems:
        where = "the given files" if scoped else "the work tree"
        problems.append(f"no changes in {where} against {diff.base[:12] if diff.base else 'the empty tree'}; pass --base <ref> to check committed work")
    elif unchecked:
        detail = f"no check covers {len(unchecked)} changed file(s): {', '.join(unchecked[:4])}"
        if errors or diff.removed or any(c.endswith(checkable) for c in changes):
            warnings.append(f".:0: [WARN:UNCHECKED] {detail}")
        else:
            problems.append(detail)

    ms = int(round((time.perf_counter() - t0) * 1000))
    summary = {"files_checked": len(changes) + len(diff.removed), "errors": errors, "warnings": warnings, "unverified": problems, "analyzers": analyzer_tags, "elapsed_ms": ms}
    if errors:
        out_lines = errors[:20] + ([f"... (+{len(errors) - 20} more errors)"] if len(errors) > 20 else [])
        out_lines.extend(f"UNVERIFIED: {p}" for p in problems)
        out_lines.append(f"{len(errors)} errors, {len(warnings)} warnings ({len(changes)} files | {ms}ms)")
        return "\n".join(out_lines), 1, summary
    if problems:
        return "\n".join([f"UNVERIFIED [gate | {problems[0]} | {ms}ms]", *problems[1:4], *warnings[:5]]), EXIT_UNVERIFIED, summary
    w_tag = f" | {len(warnings)} warn" if warnings else ""
    a_tag = f" | {','.join(analyzer_tags)}" if analyzer_tags else ""
    out = f"PASS [gate | {len(changes) + len(diff.removed)} files vs {diff.base[:12] if diff.base else 'empty tree'}{w_tag}{a_tag} | {ms}ms]"
    return ("\n".join([out, *warnings[:5]]) if warnings else out), 0, summary


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="prism_gate.py", description="PromptPrism v3 diff-scoped deterministic gate.")
    p.add_argument("--root", default=".", help="Repository root directory.")
    p.add_argument("--check", action="store_true", help="Run diff-scoped deterministic gate.")
    p.add_argument("--base", default=None, help="Git base ref (default: branch point with origin/main, main or master).")
    p.add_argument("--scope", action="append", default=[], help="Allowed file path (repeatable).")
    p.add_argument("--scope-file", default=None, help="File with allowed paths (one per line or SCOPE: header).")
    p.add_argument("--analyzers", action="store_true", help="Also run installed external analyzers (ruff/ty/biome/node).")
    p.add_argument("--profile", choices=("ty", "pyrefly", "ts-check"), default="ty", help="Optional analyzer profile.")
    p.add_argument("--strict", action="store_true", help="Fail on monolith warn deltas and passive critical couplings.")
    p.add_argument("--allow-test-removal", action="store_true", help="Report removed tests as warnings (say why in the commit).")
    p.add_argument("--no-check-refs", action="store_true", help="Skip coupling file/symbol existence checks.")
    p.add_argument("--json", action="store_true", help="Emit JSON result payload.")
    p.add_argument("files", nargs="*", help="Optional explicit file scope.")
    return p


def main(argv: list[str] | None = None) -> int:
    reconf = getattr(sys.stdout, "reconfigure", None)
    if callable(reconf):
        reconf(encoding="utf-8", newline="\n")
    args = build_parser().parse_args(argv)
    if not args.check:
        build_parser().print_help()
        return 2
    scope = list(args.scope)
    if args.scope_file and Path(args.scope_file).is_file():
        for ln in Path(args.scope_file).read_text(encoding="utf-8", errors="replace").splitlines():
            s = ln.strip()
            if s.upper().startswith("SCOPE:"):
                scope.extend(t.strip() for t in s.split(":", 1)[1].split(",") if t.strip())
            elif s and not s.startswith("#"):
                scope.append(s)
    out, rc, summary = run_check(
        Path(args.root), files=args.files or None, base_ref=args.base, scope=scope or None,
        analyzers=args.analyzers, profile=args.profile, strict=args.strict, check_refs=not args.no_check_refs,
        allow_test_removal=args.allow_test_removal,
    )
    print(json.dumps(summary, indent=2) if args.json else out)
    try:
        import prism_gain  # type: ignore[import-not-found]
        prism_gain.log_event(
            Path(args.root), tool="prism_gate", mode="check", kind="gate",
            emitted_bytes=len((out + "\n").encode("utf-8")), exit_code=rc,
            elapsed_ms=summary["elapsed_ms"],
            meta_json={"errors": len(summary["errors"]), "warnings": len(summary["warnings"])},
        )
    except Exception:  # prism: allow-silent best-effort telemetry
        pass
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
