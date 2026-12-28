#!/usr/bin/env python3
"""PromptPrism v3 — What changed, and what did the change break? (stdlib only).

Shared by `prism_gate.py` and `bb_test.py --changed`:
- `collect_diff`: every changed path (including deletions and renames) against the branch point.
  Anything Git could not tell us lands in `Diff.problems`; callers must report UNVERIFIED, never PASS.
- `find_broken_callers`: files that still import a module or symbol the diff removed.
- `find_same_code`: untouched files that still have code the diff replaced.
- `find_removed_tests`: test functions that disappeared from the suite.
"""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import re
import subprocess
from typing import Any

import repo_graph  # type: ignore[import-not-found]

BASE_CANDIDATES = ("origin/HEAD", "origin/main", "origin/master", "main", "master")
DOC_SUFFIXES = frozenset({".md", ".mdc", ".rst", ".txt", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".pdf"})
DOC_NAMES = frozenset({"LICENSE", "NOTICE", ".gitignore", ".gitattributes"})
PY_EXTS = (".py", ".pyi")
TEST_SUFFIXES = tuple(f".{kind}{ext}" for kind in ("test", "spec") for ext in repo_graph.JS_TS_EXTS)

RE_JS_EXPORT = re.compile(
    r"^\s*export\s+(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
    r"(?:function\s*\*?|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
RE_JS_EXPORT_LIST = re.compile(r"\bexport\s+(?:type\s+)?\{([^}]*)\}")
RE_JS_TEST = re.compile(r"""^\s*(?:it|test)(?:\.\w+)*\s*\(\s*(['"`])(.+?)\1""", re.MULTILINE)
RE_JS_EXPORT_STAR = re.compile(r"\bexport\s*\*")


@dataclass
class Diff:
    """Changed paths against `base`. `changes` holds existing source files with their added lines."""

    base: str | None = None
    changes: dict[str, dict[str, Any]] = field(default_factory=dict)
    removed: dict[str, str | None] = field(default_factory=dict)  # old path -> new path (None = deleted)
    other: set[str] = field(default_factory=set)  # changed paths no source check covers
    problems: list[str] = field(default_factory=list)

    def all_paths(self) -> set[str]:
        return set(self.changes) | set(self.removed) | self.other

    def narrowed(self, scopes: list[str]) -> Diff:
        def keep(rel: str) -> bool:
            return any(s in ("", ".") or rel == s or rel.startswith(f"{s}/") for s in scopes)

        return Diff(
            base=self.base,
            changes={r: i for r, i in self.changes.items() if keep(r)},
            removed={o: n for o, n in self.removed.items() if keep(o) or (n and keep(n))},
            other={r for r in self.other if keep(r)},
            problems=list(self.problems),
        )


def git(root: Path, *args: str) -> tuple[int, str]:
    """Run Git with user config that would change the output format neutralised."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "-c", "core.quotepath=false", "-c", "color.ui=false", *args],
            capture_output=True, timeout=30, shell=False, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, str(exc)
    raw = proc.stdout if proc.returncode == 0 else (proc.stderr or proc.stdout)
    return proc.returncode, raw.decode("utf-8", errors="replace")


def file_at(root: Path, ref: str | None, rel: str | None) -> str | None:
    if not ref or not rel:
        return None
    rc, out = git(root, "show", f"{ref}:./{rel}")
    return out if rc == 0 else None


def default_base(root: Path) -> str | None:
    """Branch point with the default branch, so committing work does not hide it from the checks."""
    if git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")[0] != 0:
        return None
    for cand in BASE_CANDIDATES:
        rc, out = git(root, "merge-base", "HEAD", cand)
        if rc == 0 and out.strip():
            return out.strip().splitlines()[0]
    return "HEAD"


def is_doc(rel: str) -> bool:
    return Path(rel).suffix.lower() in DOC_SUFFIXES or Path(rel).name in DOC_NAMES


def is_test_file(rel: str) -> bool:
    name = Path(rel).name
    return (
        "tests" in Path(rel).parts
        or "__tests__" in Path(rel).parts
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith(TEST_SUFFIXES)
    )


def _is_collected(rel: str) -> bool:
    """Does pytest load this file by default? Test runners for JS are too varied to second-guess."""
    name = Path(rel).name
    return not rel.endswith(PY_EXTS) or name.startswith("test_") or name.endswith("_test.py")


def _is_source(rel: str) -> bool:
    return Path(rel).suffix.lower() in repo_graph.SOURCE_EXTS and not repo_graph._is_excluded_rel_path(rel)


def _added_lines_by_section(patch: str) -> list[set[int]]:
    """Added line numbers per `diff --git` section, in Git's order (paths are never parsed)."""
    sections: list[set[int]] = []
    for ln in patch.split("\n"):
        if ln.startswith("diff --git "):
            sections.append(set())
        elif ln.startswith("@@ ") and sections:
            m = re.search(r"\+(\d+)(?:,(\d+))?", ln)
            if m:
                start, count = int(m.group(1)), int(m.group(2)) if m.group(2) is not None else 1
                sections[-1].update(range(start, start + count))
    return sections


def _add_whole_files(root: Path, diff: Diff, *args: str) -> None:
    rc, out = git(root, "ls-files", "-z", *args)
    if rc != 0:
        diff.problems.append(f"git ls-files failed: {out.strip()[:120]}")
        return
    for rel in filter(None, out.split("\0")):
        fp = root / rel
        if rel in diff.changes or not fp.is_file() or rel.startswith(".blackbox/"):
            continue
        if not _is_source(rel) or fp.stat().st_size > repo_graph.MAX_SOURCE_FILE_BYTES:
            diff.other.add(rel)
            continue
        n_lines = len(fp.read_bytes().splitlines())
        diff.changes[rel] = {"added": set(range(1, n_lines + 1)), "old_path": None, "untracked": True, "base_ref": diff.base}


def collect_diff(root: Path, base_ref: str | None = None) -> Diff:
    diff = Diff()
    rc, out = git(root, "rev-parse", "--is-inside-work-tree")
    if rc != 0 or out.strip() != "true":
        diff.problems.append("not a Git work tree, so changes cannot be determined")
        return diff
    if base_ref:
        rc, _ = git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{base_ref}^{{commit}}")
        if rc != 0:
            diff.problems.append(f"base ref {base_ref!r} does not exist")
            return diff
    diff.base = base_ref or default_base(root)
    if not diff.base:
        _add_whole_files(root, diff, "--cached")
        _add_whole_files(root, diff, "--others", "--exclude-standard")
        return diff

    common = ("diff", "--relative", "-M", "--no-ext-diff", "--no-textconv", "--submodule=short")
    rc_n, names = git(root, *common, "--name-status", "-z", diff.base, "--")
    rc_p, patch = git(root, *common, "--no-color", "-U0", diff.base, "--")
    if rc_n != 0 or rc_p != 0:
        diff.problems.append(f"git diff failed: {(names if rc_n else patch).strip()[:120]}")
        return diff
    fields = names.split("\0")
    entries: list[tuple[str, str, str]] = []
    i = 0
    while fields[i]:  # `-z` output ends with a NUL, so the last field is empty
        width = 2 if fields[i][0] in "RC" else 1
        entries.append((fields[i][0], fields[i + 1], fields[i + width]))
        i += width + 1
    sections = _added_lines_by_section(patch)
    if len(sections) != len(entries):
        diff.problems.append("git diff could not be matched to file names (merge conflict or type change?)")
        return diff
    for (status, old, new), added in zip(entries, sections, strict=True):
        if status == "D":
            diff.removed[old] = None
            continue
        if status == "R":
            diff.removed[old] = new
        fp = root / new
        if _is_source(new) and fp.is_file():
            old_path = None if status == "A" else old
            diff.changes[new] = {"added": added, "old_path": old_path, "untracked": False, "base_ref": diff.base}
        else:
            diff.other.add(new)
    _add_whole_files(root, diff, "--others", "--exclude-standard")
    hidden = [ln[2:] for ln in git(root, "ls-files", "-v", "-z")[1].split("\0") if ln[:1] == "S" or ln[:1].islower()]
    hidden = [rel for rel in hidden if _is_source(rel) and (root / rel).is_file()]
    if hidden:
        diff.problems.append(f"Git was told to ignore edits to {', '.join(hidden[:4])} (assume-unchanged/skip-worktree)")
    return diff


def py_exports(source: str) -> tuple[set[str], bool]:
    """Return (names a module binds at import time, True if more may exist dynamically)."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return set(), True
    syms: set[str] = set()
    dynamic = False
    stack: list[ast.AST] = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            syms.add(node.name)
            dynamic = dynamic or node.name == "__getattr__"
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            syms.add(node.id)
        elif isinstance(node, ast.Import):
            syms.update(a.asname or a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            dynamic = dynamic or any(a.name == "*" for a in node.names)
            syms.update(a.asname or a.name for a in node.names if a.name != "*")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("globals", "exec"):
            dynamic = True
        stack.extend(ast.iter_child_nodes(node))
    return syms, dynamic


def js_exports(source: str) -> tuple[set[str], bool]:
    syms = set(RE_JS_EXPORT.findall(source))
    for body in RE_JS_EXPORT_LIST.findall(source):
        syms.update(part.split(" as ")[-1].strip() for part in body.split(",") if part.strip())
    return syms, bool(RE_JS_EXPORT_STAR.search(source))


def guarded_import_lines(tree: ast.AST) -> set[int]:
    """Lines of imports inside a try block that handles the import failing."""
    guarded: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and any(
            h.type is None or any(k in ast.unparse(h.type) for k in ("ImportError", "ModuleNotFoundError", "Exception"))
            for h in node.handlers
        ):
            guarded.update(n.lineno for sub in node.body for n in ast.walk(sub) if isinstance(n, (ast.Import, ast.ImportFrom)))
    return guarded


def resolve_from_import(graph: Any, rel: str, node: ast.ImportFrom, name: str | None = None) -> str | None:
    """Resolve `from X import name` to the file of X, or of X.name when `name` is given."""
    parts = node.module.split(".") if node.module else []
    level = node.level or 0
    if level:
        parts = graph._resolve_relative_base(rel, level) + parts
    if name:
        parts = [*parts, name]
    if level or name:
        return graph._resolve_module(".".join(parts))
    touches_sp = bool(graph.files.get(rel, {}).get("touches_sys_path"))
    return graph._resolve_python_import(rel, ".".join(parts), touches_sp)


def _removed_symbols(root: Path, diff: Diff) -> dict[str, set[str] | None]:
    """Map file -> names it no longer exports (None = the whole file is gone)."""
    gone: dict[str, set[str] | None] = {old: None for old in diff.removed if _is_source(old) and not (root / old).is_file()}
    for rel, info in diff.changes.items():
        suffix = Path(rel).suffix.lower()
        exports = py_exports if suffix in PY_EXTS else js_exports if suffix in repo_graph.JS_TS_EXTS else None
        old_src = file_at(root, info["base_ref"], info["old_path"]) if exports else None
        if exports is None or old_src is None:
            continue
        old_syms, _ = exports(old_src)
        new_syms, dynamic = exports((root / rel).read_text(encoding="utf-8", errors="replace"))
        if not dynamic and old_syms - new_syms:
            gone[rel] = old_syms - new_syms
    return gone


def _py_caller_errors(graph: Any, caller: str, source: str, target: str, names: set[str] | None) -> list[tuple[int, str]]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    guarded = guarded_import_lines(tree)
    touches_sp = bool(graph.files.get(caller, {}).get("touches_sys_path"))
    aliases: set[str] = set()
    starred = False
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)) or node.lineno in guarded:
            continue
        for alias in node.names:
            if isinstance(node, ast.Import):
                is_target = graph._resolve_python_import(caller, alias.name, touches_sp) == target
            elif resolve_from_import(graph, caller, node) == target:
                if names is None:
                    hits.append((node.lineno, f"imports deleted {target}"))
                    break
                starred = starred or alias.name == "*"
                if alias.name in names:
                    hits.append((node.lineno, f"imports '{alias.name}', which was removed from {target}"))
                continue
            else:
                is_target = resolve_from_import(graph, caller, node, alias.name) == target
            if is_target and names is None:
                hits.append((node.lineno, f"imports deleted {target}"))
            elif is_target:
                aliases.add(alias.asname or alias.name)
    for node in ast.walk(tree):
        if aliases and names and isinstance(node, ast.Attribute) and node.attr in names and ast.unparse(node.value) in aliases:
            hits.append((node.lineno, f"uses '{node.attr}', which was removed from {target}"))
        elif starred and names and isinstance(node, ast.Name) and node.id in names - py_exports(source)[0]:
            hits.append((node.lineno, f"uses '{node.id}', which was removed from {target}"))
    return hits


def _text_caller_errors(graph: Any, caller: str, source: str, target: str, names: set[str] | None) -> list[tuple[int, str]]:
    def line_of(offset: int) -> int:
        return source.count("\n", 0, offset) + 1

    hits: list[tuple[int, str]] = []
    if names is None:
        for spec in graph.files.get(caller, {}).get("raw_imports", []):
            if not spec.startswith("use:") and graph._resolve_non_python_import(caller, spec) == target:
                hits.append((line_of(max(0, source.find(spec.removeprefix("mod:")))), f"imports deleted {target}"))
        return hits
    for m in repo_graph.RE_JS_NAMED_IMPORT.finditer(source):
        if graph._resolve_non_python_import(caller, m.group(2)) != target:
            continue
        for part in m.group(1).split(","):
            name = part.strip().removeprefix("type ").split(" as ")[0].strip()
            if name in names:
                hits.append((line_of(m.start()), f"imports '{name}', which was removed from {target}"))
    return hits


def find_broken_callers(root: Path, diff: Diff) -> list[str]:
    """Report files that still depend on something this diff removed."""
    gone = _removed_symbols(root, diff)
    if not gone:
        return []
    graph = repo_graph.RepoGraph(root=root, use_cache=True, ghosts=[t for t, names in gone.items() if names is None])
    graph.build()
    out: set[tuple[str, int, str]] = set()
    for target, names in gone.items():
        for caller in graph.imported_by.get(target, set()):
            fp = root / caller
            if not fp.is_file():
                continue
            check = _py_caller_errors if caller.endswith(PY_EXTS) else _text_caller_errors
            source = fp.read_text(encoding="utf-8", errors="replace")
            out.update((caller, ln, msg) for ln, msg in check(graph, caller, source, target, names))
    return [f"{rel}:{ln}: [BROKEN_CALLER] {msg}" for rel, ln, msg in sorted(out)]


SAME_CODE_TOKENS = 9  # shorter runs match everyday code, longer ones miss copies that differ a little
# Comments, imports, signatures, typed parameters, doc fields and counting loops repeat by nature.
_ORDINARY = re.compile(r"\s*(?:#|//|\*|@|:|(?:import|from|def|async def|class|export|function)\s|(?:self, )?\*{0,2}\w+\s*:\s|for \((?:var|let) \w+ = \d)|.*\brequire\(")
_TRAILING_COMMENT = re.compile(r"\s(?:#|//)\s.*$")
_NOT_PRODUCT = frozenset({"test", "docs", "examples"})


def _token_runs(source: str) -> dict[tuple[str, ...], int]:
    """Every run of tokens inside one line -> the first line that has it."""
    runs: dict[tuple[str, ...], int] = {}
    for no, line in enumerate(source.splitlines(), 1):
        if len(line) > 1000 or _ORDINARY.match(line):
            continue
        toks = re.findall(r"\w+|[^\w\s]", _TRAILING_COMMENT.sub("", line))
        for i in range(len(toks) - SAME_CODE_TOKENS + 1):
            run = tuple(toks[i : i + SAME_CODE_TOKENS])
            if sum(t[0].isalpha() or t[0] == "_" for t in run) >= 3:
                runs.setdefault(run, no)
    return runs


def _is_product(rel: str) -> bool:
    return _is_source(rel) and not is_test_file(rel) and not _NOT_PRODUCT.intersection(Path(rel).parts[:-1])


def find_same_code(root: Path, diff: Diff, touched: set[str]) -> list[str]:
    """Code this diff replaced that an untouched file still has: maybe the same bug, left behind.

    `touched` is every changed path, also those outside a narrowed `diff`."""
    gone: dict[tuple[str, ...], str] = {}
    kept: set[tuple[str, ...]] = set()
    for rel, info in sorted(diff.changes.items()):
        if not _is_product(rel) or not (root / rel).is_file():
            continue
        kept.update(_token_runs((root / rel).read_text(encoding="utf-8", errors="replace")))
        for run in _token_runs(file_at(root, info.get("base_ref"), info.get("old_path")) or ""):
            gone.setdefault(run, rel)
    gone = {run: rel for run, rel in gone.items() if run not in kept}
    if not gone:
        return []
    words = {max(run, key=len) for run in gone}
    found: list[str] = []
    for rel in sorted(git(root, "ls-files", "-z")[1].split("\0")):
        if not _is_product(rel) or rel in touched or not (root / rel).is_file():
            continue
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        if not any(w in text for w in words):
            continue
        hits = [(no, gone[run]) for run, no in _token_runs(text).items() if run in gone]
        if hits:
            no, source = min(hits)
            found.append(f"{rel}:{no}: [WARN:SAME_CODE] still has code you replaced in {source}: `{text.splitlines()[no - 1].strip()[:90]}`. Same problem here? Fix it or say why not")
    return found


def _py_test_names(body: list[Any]) -> Counter[str]:
    """Tests pytest would run: a second test with the same name in one scope replaces the first."""
    out: Counter[str] = Counter()
    own: set[str] = set()
    todo = list(body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test"):
                own.add(node.name)
        elif isinstance(node, ast.ClassDef):
            if node.bases or node.name.startswith("Test"):
                out.update(_py_test_names(node.body))
        else:
            todo.extend(ast.iter_child_nodes(node))
    out.update(own)
    return out


def _test_names(rel: str, source: str | None) -> Counter[str]:
    if not rel.endswith(PY_EXTS):
        return Counter(m.group(2) for m in RE_JS_TEST.finditer(source or "")) or Counter({"(whole file)": 1})
    try:
        return _py_test_names(ast.parse(source or "").body)
    except (SyntaxError, ValueError):
        return Counter()


def find_removed_tests(root: Path, diff: Diff) -> list[str]:
    """Report tests lost from the suite. Moves and one-for-one renames are not losses."""
    edited = {rel for rel, info in diff.changes.items() if info["old_path"] == rel}
    old_files = sorted(rel for rel in edited | set(diff.removed) if is_test_file(rel) and _is_source(rel))
    before = {rel: _test_names(rel, file_at(root, diff.base, rel)) for rel in old_files}
    collected_only = any(_is_collected(rel) for rel in old_files)
    after: Counter[str] = Counter()
    for rel in diff.changes:
        if is_test_file(rel) and (_is_collected(rel) or not collected_only):
            after += _test_names(rel, (root / rel).read_text(encoding="utf-8", errors="replace"))
    if sum(sum(c.values()) for c in before.values()) <= sum(after.values()):
        return []
    out: list[str] = []
    for rel, names in before.items():
        lost = sorted((names - after).keys())
        if lost:
            more = f" (+{len(lost) - 4} more)" if len(lost) > 4 else ""
            out.append(f"{rel}:0: [TEST_REMOVED] {', '.join(lost[:4])}{more}")
    return out
