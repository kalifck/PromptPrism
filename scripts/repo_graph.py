#!/usr/bin/env python3
"""PromptPrism v2 — Active AST Blast-Radius & Chokepoint Engine (stdlib only).

Features:
- Python 3.10+ stdlib `ast` scanner with `mtime_ns`/size cache in `.blackbox/graph_cache.json`.
- Dirty-file resilience: gracefully falls back to regex scanning + prior cache on `SyntaxError`.
- Fan-out archetype collapse: collapses > 8 uniform leaf modules in a directory to
  `dir/* (<N> modules -> canary: <1 representative module>)`.
- Dark-matter overlay: merges explicit cross-language / buffer / CLI edges from
  `.agents/couplings.json` when present.
- CLI modes:
  * `--impact <symbol_or_file>`: < 35 lines of signatures, 1-hop AST callers, collapsed pools,
    and matching couplings.json edges.
  * `--lock-check <files_A...> -- <files_B...>`: detects direct overlaps, cross-edges, and
    shared 1-hop dependency/fixture chokepoints with `WRITE: W1 | READ-ONLY: W2` locks.
  * `--write-map`: writes `.agents/rules/module-map.md` (`trigger: model_decision`, < 12,000 bytes).
  * `--verify-couplings`: executes optional couplings.json `asserts` (no AST build; `file:line: [COUPLING]`).
  * `--outline <file>`: read-only signature outline of a > 400-line neighbor file.
- Gated ADRs: `docs/adr/*.md` (<= 15 lines, else ignored silently) with `status: active` and a
  `touches` glob matching an `--impact` target add <= 2 `ADR:` lines. Never loaded globally.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

CACHE_VERSION = 4
FANOUT_COLLAPSE_THRESHOLD = 8  # Strictly > 8 (i.e. 9+ modules)
MAX_IMPACT_LINES = 34
MAX_MAP_BYTES = 11_800  # Strictly < 12,000 bytes (platform hard ceiling: 24,000)
MAX_SOURCE_FILE_BYTES = 512 * 1024  # 512 KB hard cap against giant data blobs
SLICE_CAP_BYTES = 12_000  # ~3,000 tokens: realistic 150-250 line view_file slice
ADR_MAX_LINES = 15  # longer ADR files are ignored (no output) to keep the gate cheap
ADR_MAX_SHOWN = 2
OUTLINE_MIN_LINES = 400
OUTLINE_MAX_ENTRIES = 120
MAX_COUPLING_ERRORS = 10

JS_TS_EXTS = frozenset({".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx"})
C_CPP_EXTS = frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"})
RUST_EXTS = frozenset({".rs"})
SOURCE_EXTS = frozenset({".py"}) | JS_TS_EXTS | C_CPP_EXTS | RUST_EXTS
JS_TS_TRY_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")

SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".blackbox",
        ".worktrees",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "dist",
        "build",
        ".tox",
        ".eggs",
        "site-packages",
        "output",
        "scratch",
        "exports",
        "backups",
    }
)


def _is_excluded_dir(name: str) -> bool:
    low = name.lower()
    return (
        name in SKIP_DIRS
        or low in SKIP_DIRS
        or "venv" in low
        or low.endswith(".egg-info")
    )


def _is_excluded_rel_path(rel_posix: str) -> bool:
    parts = rel_posix.split("/")[:-1]
    return any(_is_excluded_dir(p) for p in parts)

RE_IMPORT = re.compile(r"^\s*import\s+([A-Za-z0-9_.,\s]+?)(?:\s+as\s+[A-Za-z0-9_]+)?\s*(?:#.*)?$")
RE_FROM_IMPORT = re.compile(
    r"^\s*from\s+(\.+[A-Za-z0-9_.]*|[A-Za-z0-9_.]+)\s+import\s+([A-Za-z0-9_.*,\s()]+?)(?:#.*)?$"
)
RE_CLASS = re.compile(r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)\s*(\([^)]*\))?\s*:")
RE_DEF = re.compile(r"^([ \t]*)(async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)")

RE_JS_IMPORT = re.compile(
    r"""(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]|(?:import|require)\s*\(\s*['"]([^'"]+)['"]\s*\)"""
)
RE_JS_SYM = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?"
    r"(function|class|interface|type|enum|const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)"
)
RE_C_INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"]+)"')
RE_C_SYM = re.compile(
    r"^\s*(?:template\s*<[^>]*>\s*)?(?:(struct|class|enum|namespace)\s+([A-Za-z_][A-Za-z0-9_]*)"
    r"|(?:static\s+|inline\s+|extern\s+|virtual\s+|constexpr\s+)*"
    r"[A-Za-z_][A-Za-z0-9_:<>*&\s]{1,40}\s+([A-Za-z_][A-Za-z0-9_]*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:\{|;))"
)
RE_RS_MOD = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z_][A-Za-z0-9_]*)\s*;")
RE_RS_USE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?use\s+((?:crate|super|self)(?:::[A-Za-z_][A-Za-z0-9_]*)+)")
RE_RS_SYM = re.compile(
    r"^\s*(pub(?:\([^)]*\))?\s+)?(?:async\s+|unsafe\s+)?(fn|struct|enum|trait|type|const)\s+([A-Za-z_][A-Za-z0-9_]*)"
)


JS_BUILTIN_GLOBALS = frozenset(
    {
        "addEventListener", "removeEventListener", "devicePixelRatio", "location",
        "history", "navigator", "document", "console", "Math", "JSON", "Date",
        "Object", "Array", "String", "Number", "Boolean", "Promise", "Map", "Set",
        "Error", "RegExp", "URL", "AudioContext", "CSS", "matchMedia", "innerWidth",
        "innerHeight", "requestAnimationFrame", "cancelAnimationFrame", "setTimeout",
        "clearTimeout", "setInterval", "clearInterval", "fetch", "localStorage",
        "sessionStorage", "performance", "crypto", "Event", "CustomEvent", "DataView",
        "ArrayBuffer", "Float32Array", "Int32Array", "Uint32Array", "Uint16Array",
        "Uint8Array", "TextDecoder", "TextEncoder", "WebGL2RenderingContext",
        "Image", "Blob", "File", "FileReader", "Worker", "ResizeObserver",
        "IntersectionObserver", "MutationObserver", "HTMLElement", "CanvasRenderingContext2D",
    }
)
RE_JS_NAMED_IMPORT = re.compile(
    r"""import\s*\{([^}]+)\}\s*from\s*['"]([^'"]+)['"]"""
)
RE_JS_WINDOW_DEF = re.compile(
    r"""(?:^|[^\w$.])(?:window|globalThis)\.([A-Za-z_$][A-Za-z0-9_$]*)\s*=(?!=)"""
)
RE_JS_OBJ_ASSIGN_GLOBAL = re.compile(
    r"""Object\.assign\(\s*(?:globalThis|window)\s*,\s*\{([^}]*)\}""",
    re.DOTALL,
)
RE_JS_EXPORT_CONST = re.compile(
    r"""^\s*export\s+(?:const|let|var)\s+([A-Z][A-Za-z0-9_$]*)\s*="""
)


_JS_REGEX_PREV = frozenset("=(:,[!&|?{};~+-*%^<>")


def _strip_js_comments_strings(source: str) -> str:
    """Linear-time JS comment, regex-literal, and string-literal stripper (zero backtracking)."""
    out: list[str] = []
    i, n = 0, len(source)
    prev_sig = ""
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and source[i] != "\n":
                i += 1
            out.append(" ")
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                if source[i] == "\n":
                    out.append("\n")
                i += 1
            i = min(n, i + 2)
            out.append(" ")
        elif ch == "/" and (not prev_sig or prev_sig in _JS_REGEX_PREV):
            j = i + 1
            in_cls = False
            closed = False
            while j < n and source[j] != "\n":
                c = source[j]
                if c == "\\" and j + 1 < n and source[j + 1] != "\n":
                    j += 2
                    continue
                if c == "[":
                    in_cls = True
                elif c == "]" and in_cls:
                    in_cls = False
                elif c == "/" and not in_cls:
                    closed = True
                    j += 1
                    while j < n and source[j].isalpha():
                        j += 1
                    break
                j += 1
            if closed:
                out.append(" ")
                prev_sig = ")"
                i = j
            else:
                out.append(ch)
                prev_sig = ch
                i += 1
        elif ch in ("'", '"', "`"):
            q = ch
            out.append(" ")
            i += 1
            while i < n and source[i] != q:
                if source[i] == "\\" and i + 1 < n:
                    if source[i + 1] == "\n":
                        out.append("\n")
                    i += 2
                    continue
                if source[i] == "\n":
                    out.append("\n")
                    if q != "`":
                        i += 1
                        break
                i += 1
            else:
                i = min(n, i + 1)
            prev_sig = ")"
        else:
            out.append(ch)
            if not ch.isspace():
                prev_sig = ch
            i += 1
    return "".join(out)


def _parse_non_python(source: str, rel_posix: str) -> dict[str, Any]:
    """Zero-dep stdlib regex import & symbol extractor for JS/TS, C/C++, and Rust."""
    ext = Path(rel_posix).suffix.lower()
    raw_imports: list[str] = []
    symbols: list[dict[str, Any]] = []
    seen_syms: set[str] = set()
    js_defs: list[str] = []
    js_bridges: dict[str, str] = {}
    js_refs: list[str] = []
    lines = source.splitlines()

    if ext in JS_TS_EXTS:
        for m in RE_JS_IMPORT.finditer(source):
            spec = (m.group(1) or m.group(2) or "").strip()
            if spec and spec not in raw_imports:
                raw_imports.append(spec)
        imported_from: dict[str, str] = {}
        for m in RE_JS_NAMED_IMPORT.finditer(source):
            spec = m.group(2).strip()
            for part in m.group(1).split(","):
                tok = part.strip()
                if not tok:
                    continue
                local = tok.split(" as ")[-1].strip()
                if local:
                    imported_from[local] = spec
        stripped = _strip_js_comments_strings(source)
        def_set: set[str] = set()
        for ln, line in enumerate(lines, 1):
            if line.startswith((" ", "\t")):
                continue
            m = RE_JS_SYM.match(line)
            if m and m.group(2) not in seen_syms:
                seen_syms.add(m.group(2))
                symbols.append({
                    "name": m.group(2), "kind": m.group(1),
                    "signature": line.strip()[:96].rstrip("{").strip(),
                    "lineno": ln, "public": line.lstrip().startswith("export") or m.group(1) in ("function", "class"),
                })
                if m.group(1) in ("class", "function") and m.group(2) not in JS_BUILTIN_GLOBALS:
                    def_set.add(m.group(2))
            mc = RE_JS_EXPORT_CONST.match(line)
            if mc and mc.group(1) not in JS_BUILTIN_GLOBALS:
                def_set.add(mc.group(1))
        for m in RE_JS_WINDOW_DEF.finditer(stripped):
            name = m.group(1)
            if name not in JS_BUILTIN_GLOBALS and not name.startswith("_"):
                def_set.add(name)
        for m in RE_JS_OBJ_ASSIGN_GLOBAL.finditer(stripped):
            for entry in m.group(1).split(","):
                key = entry.strip().split(":", 1)[0].strip()
                if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", key):
                    continue
                if key in JS_BUILTIN_GLOBALS or key.startswith("_"):
                    continue
                if key in imported_from:
                    js_bridges[key] = imported_from[key]
                else:
                    def_set.add(key)
        js_defs = sorted(def_set)
        # Collect candidate referenced identifiers (window/globalThis props + PascalCase bare tokens).
        ref_set: set[str] = set()
        for m in re.finditer(r"(?:window|globalThis)\.([A-Za-z_$][A-Za-z0-9_$]*)", stripped):
            if m.group(1) not in JS_BUILTIN_GLOBALS:
                ref_set.add(m.group(1))
        for m in re.finditer(r"(?<![.\w$])([A-Z][A-Za-z0-9_$]{3,})\b", stripped):
            tok = m.group(1)
            if not tok.isupper() and tok not in JS_BUILTIN_GLOBALS:
                ref_set.add(tok)
        js_refs = sorted(ref_set)
    elif ext in C_CPP_EXTS:
        for ln, line in enumerate(lines, 1):
            mi = RE_C_INCLUDE.match(line)
            if mi:
                inc = mi.group(1).strip()
                if inc and inc not in raw_imports:
                    raw_imports.append(inc)
                continue
            if line.startswith((" ", "\t", "#", "//", "/*")):
                continue
            ms = RE_C_SYM.match(line)
            if ms:
                name = ms.group(2) or ms.group(3)
                kind = ms.group(1) or "fn"
                if name and name not in ("if", "for", "while", "switch", "return") and name not in seen_syms:
                    seen_syms.add(name)
                    symbols.append({
                        "name": name, "kind": kind,
                        "signature": line.strip()[:96].rstrip("{").strip(),
                        "lineno": ln, "public": not name.startswith("_"),
                    })
    elif ext in RUST_EXTS:
        for ln, line in enumerate(lines, 1):
            mm = RE_RS_MOD.match(line)
            if mm:
                raw_imports.append(f"mod:{mm.group(1)}")
                continue
            mu = RE_RS_USE.match(line)
            if mu:
                raw_imports.append(f"use:{mu.group(1)}")
                continue
            if line.startswith((" ", "\t", "//")):
                continue
            ms = RE_RS_SYM.match(line)
            if ms and ms.group(3) not in seen_syms:
                seen_syms.add(ms.group(3))
                symbols.append({
                    "name": ms.group(3), "kind": ms.group(2),
                    "signature": line.strip()[:96].rstrip("{").strip(),
                    "lineno": ln, "public": bool(ms.group(1)),
                })

    return {
        "parse_mode": "regex_lang",
        "syntax_error": None,
        "imports": [],
        "from_imports": [],
        "raw_imports": raw_imports,
        "symbols": symbols,
        "base_classes": [],
        "js_defs": js_defs,
        "js_bridges": js_bridges,
        "js_refs": js_refs,
    }


def _is_test_oracle(rel: str) -> bool:
    name = Path(rel).name
    return name not in ("conftest.py", "bb_test.py") and (
        name.startswith("test_") or name.endswith(("_test.py", "_test.rs")) or ".test." in name or ".spec." in name
    )


def _norm_rel(path_str: str, root: Path) -> str:
    """Normalize a user-supplied or discovered path into a POSIX repo-relative string."""
    cleaned = path_str.strip().replace("\\", "/")
    p = Path(cleaned)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/")


def _module_names_for_file(rel_posix: str) -> list[str]:
    """Return candidate dotted Python module names for a relative .py path."""
    if not rel_posix.endswith(".py"):
        return []
    no_ext = rel_posix[:-3]
    parts = no_ext.split("/")
    names: list[str] = []
    if parts[-1] == "__init__":
        if len(parts) > 1:
            names.append(".".join(parts[:-1]))
    else:
        names.append(".".join(parts))
    # Support standard `src/<pkg>/...` layout in addition to root-relative path.
    if len(parts) >= 2 and parts[0] == "src":
        sub = parts[1:]
        if sub[-1] == "__init__":
            if len(sub) > 1:
                names.append(".".join(sub[:-1]))
        else:
            names.append(".".join(sub))
    return names


def _format_args(args: ast.arguments, *, max_len: int | None = 84) -> str:
    """Render concise function parameter signature using stdlib ast.unparse."""
    parts: list[str] = []
    posonly = list(args.posonlyargs)
    regular = list(args.args)
    all_pos = posonly + regular
    defaults = [None] * (len(all_pos) - len(args.defaults)) + list(args.defaults)

    def fmt_arg(a: ast.arg, default: ast.expr | None = None) -> str:
        text = a.arg
        if a.annotation is not None:
            try:
                text += f": {ast.unparse(a.annotation)}"
            except Exception:
                pass
        if default is not None:
            try:
                val = ast.unparse(default)
                if len(val) > 24:
                    val = "..."
                text += f" = {val}"
            except Exception:
                text += " = ..."
        return text

    for idx, arg in enumerate(all_pos):
        parts.append(fmt_arg(arg, defaults[idx]))
        if posonly and idx == len(posonly) - 1:
            parts.append("/")

    if args.vararg is not None:
        parts.append("*" + fmt_arg(args.vararg))
    elif args.kwonlyargs:
        parts.append("*")

    for kwarg, kwdef in zip(args.kwonlyargs, args.kw_defaults):
        parts.append(fmt_arg(kwarg, kwdef))

    if args.kwarg is not None:
        parts.append("**" + fmt_arg(args.kwarg))

    sig = ", ".join(parts)
    if max_len is not None and len(sig) > max_len:
        sig = sig[: max_len - 3] + "..."
    return sig


def _parse_with_ast(source: str, rel_posix: str) -> dict[str, Any]:
    """Extract imports, public/module symbols, base classes, and line numbers via AST."""
    tree = ast.parse(source, filename=rel_posix)
    imports: list[str] = []
    from_imports: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []
    base_classes: list[str] = []
    touches_sys_path = False

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            from_imports.append(
                {"module": node.module or "", "names": [alias.name for alias in node.names], "level": node.level or 0}
            )
        elif (
            isinstance(node, ast.Attribute)
            and node.attr == "path"
            and isinstance(node.value, ast.Name)
            and node.value.id == "sys"
        ):
            touches_sys_path = True

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            ret = ""
            if node.returns is not None:
                try:
                    ret_s = ast.unparse(node.returns)
                    if len(ret_s) <= 28:
                        ret = f" -> {ret_s}"
                except Exception:
                    pass
            sig = f"{prefix} {node.name}({_format_args(node.args)}){ret}"
            symbols.append(
                {"name": node.name, "kind": "def", "signature": sig, "lineno": node.lineno, "public": not node.name.startswith("_")}
            )
        elif isinstance(node, ast.ClassDef):
            bases: list[str] = []
            for base in node.bases:
                try:
                    bname = ast.unparse(base)
                except Exception:
                    bname = ""
                if bname:
                    bases.append(bname)
                    base_classes.append(bname)
            base_s = f"({', '.join(bases)})" if bases else ""
            methods: list[str] = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not item.name.startswith("_") or item.name == "__init__":
                        methods.append(f"{item.name}({_format_args(item.args)})")
            symbols.append(
                {"name": node.name, "kind": "class", "signature": f"class {node.name}{base_s}", "lineno": node.lineno, "public": not node.name.startswith("_"), "methods": methods[:6]}
            )

    return {
        "parse_mode": "ast",
        "syntax_error": None,
        "imports": sorted(set(imports)),
        "from_imports": from_imports,
        "symbols": symbols,
        "base_classes": sorted(set(base_classes)),
        "touches_sys_path": touches_sys_path,
    }


def _parse_with_regex_fallback(
    source: str, syntax_err: str, prior_entry: dict[str, Any] | None
) -> dict[str, Any]:
    """Regex fallback when a half-edited file raises SyntaxError, merged with prior cache."""
    imports: set[str] = set()
    from_imports: list[dict[str, Any]] = []
    symbols: list[dict[str, Any]] = []
    seen_sym_names: set[str] = set()
    base_classes: set[str] = set()

    for lineno, line in enumerate(source.splitlines(), start=1):
        m_imp = RE_IMPORT.match(line)
        if m_imp:
            for chunk in m_imp.group(1).split(","):
                mod = chunk.strip().split(" as ")[0].strip()
                if mod:
                    imports.add(mod)
            continue

        m_from = RE_FROM_IMPORT.match(line)
        if m_from:
            raw_mod = m_from.group(1).strip()
            level = len(raw_mod) - len(raw_mod.lstrip("."))
            mod = raw_mod.lstrip(".")
            raw_names = m_from.group(2).replace("(", "").replace(")", "")
            names = [n.strip().split(" as ")[0].strip() for n in raw_names.split(",") if n.strip()]
            from_imports.append({"module": mod, "names": names, "level": level})
            continue

        m_cls = RE_CLASS.match(line)
        if m_cls and not line.startswith((" ", "\t")):
            cname = m_cls.group(1)
            bases_raw = m_cls.group(2) or ""
            if bases_raw:
                for b in bases_raw.strip("()").split(","):
                    b_clean = b.strip()
                    if b_clean:
                        base_classes.add(b_clean)
            symbols.append(
                {"name": cname, "kind": "class", "signature": f"class {cname}{bases_raw}", "lineno": lineno, "public": not cname.startswith("_"), "methods": []}
            )
            seen_sym_names.add(cname)
            continue

        m_def = RE_DEF.match(line)
        if m_def and m_def.group(1) == "":
            is_async = bool(m_def.group(2))
            fname = m_def.group(3)
            args_s = m_def.group(4).strip()
            if len(args_s) > 84:
                args_s = args_s[:81] + "..."
            prefix = "async def" if is_async else "def"
            symbols.append(
                {"name": fname, "kind": "def", "signature": f"{prefix} {fname}({args_s})", "lineno": lineno, "public": not fname.startswith("_")}
            )
            seen_sym_names.add(fname)

    # Merge any prior cached data that was not recovered by regex on the broken edit.
    if prior_entry:
        imports.update(prior_entry.get("imports", []))
        base_classes.update(prior_entry.get("base_classes", []))
        seen_from = {
            (fi.get("module", ""), tuple(fi.get("names", [])), fi.get("level", 0))
            for fi in from_imports
        }
        for fi in prior_entry.get("from_imports", []):
            key = (fi.get("module", ""), tuple(fi.get("names", [])), fi.get("level", 0))
            if key not in seen_from:
                from_imports.append(fi)
                seen_from.add(key)
        for sym in prior_entry.get("symbols", []):
            if sym.get("name") not in seen_sym_names:
                symbols.append(sym)
                seen_sym_names.add(sym.get("name", ""))

    return {
        "parse_mode": "regex_fallback",
        "syntax_error": syntax_err,
        "imports": sorted(imports),
        "from_imports": from_imports,
        "symbols": symbols,
        "base_classes": sorted(base_classes),
        "touches_sys_path": bool(re.search(r"\bsys\.path\b", source))
        or bool((prior_entry or {}).get("touches_sys_path")),
    }


class RepoGraph:
    """In-memory AST + dark-matter coupling graph for a repository."""

    def __init__(self, root: Path, use_cache: bool = True, ghosts: list[str] | None = None) -> None:
        self.root = root.resolve()
        self.ghosts = ghosts or []  # deleted files kept as nodes so their old callers stay visible
        self.use_cache = use_cache
        self.cache_path = self.root / ".blackbox" / "graph_cache.json"
        self.files: dict[str, dict[str, Any]] = {}
        self.module_to_file: dict[str, str] = {}
        self.imports_map: dict[str, set[str]] = defaultdict(set)
        self.imported_by: dict[str, set[str]] = defaultdict(set)
        self.fixture_deps: dict[str, set[str]] = defaultdict(set)
        self.couplings: list[dict[str, Any]] = []
        self.warnings: list[str] = []
        self.pools: dict[str, dict[str, Any]] = {}  # dir_posix -> {members, canary, count}
        self.file_to_pool: dict[str, str] = {}  # rel_posix -> dir_posix
        self._unique_stems: dict[str, str] = {}

    def build(self) -> None:
        prior_cache = self._load_cache() if self.use_cache else {}
        discovered = self._discover_python_files()
        cache_dirty = False

        for rel_posix, full_path in discovered:
            try:
                st = full_path.stat()
            except OSError:
                continue
            mtime_ns = st.st_mtime_ns
            size = st.st_size
            cached = prior_cache.get(rel_posix)
            if (
                cached is not None
                and cached.get("mtime_ns") == mtime_ns
                and cached.get("size") == size
                and cached.get("parse_mode") in ("ast", "regex_lang")
            ):
                self.files[rel_posix] = cached
                continue

            try:
                source = full_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

            if rel_posix.endswith(".py"):
                try:
                    parsed = _parse_with_ast(source, rel_posix)
                except SyntaxError as exc:
                    err_msg = f"SyntaxError line {exc.lineno or '?'}: {exc.msg}"
                    parsed = _parse_with_regex_fallback(source, err_msg, cached)
                    self.warnings.append(f"{rel_posix}: regex fallback ({err_msg})")
            else:
                parsed = _parse_non_python(source, rel_posix)

            parsed["mtime_ns"] = mtime_ns
            parsed["size"] = size
            self.files[rel_posix] = parsed
            cache_dirty = True

        # Prune deleted files from cache.
        if set(prior_cache.keys()) != set(self.files.keys()):
            cache_dirty = True

        if self.use_cache and cache_dirty:
            self._save_cache()

        for rel in self.ghosts:
            self.files.setdefault(rel, {"parse_mode": "ghost", "syntax_error": None, "symbols": [], "base_classes": []})

        self._build_edges()
        self._load_couplings()
        self._detect_fanout_pools()

    def _discover_git_python_files(self) -> list[tuple[str, Path]] | None:
        """Return git-tracked *.py files when inside a Git repo, else None to trigger fallback."""
        try:
            chk = subprocess.run(
                ["git", "-C", str(self.root), "rev-parse", "--is-inside-work-tree"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                shell=False,
            )
            if chk.returncode != 0 or chk.stdout.strip().lower() != "true":
                return None

            patterns = [f"*{ext}" for ext in sorted(SOURCE_EXTS)]
            proc = subprocess.run(
                [
                    "git", "-C", str(self.root), "ls-files",
                    "--cached", "--others", "--exclude-standard", "-z", "--", *patterns,
                ],
                capture_output=True,
                timeout=10,
                shell=False,
            )
            if proc.returncode != 0:
                return None
        except (OSError, subprocess.SubprocessError):
            return None

        raw_paths = [
            p for p in proc.stdout.decode("utf-8", errors="replace").split("\0") if p
        ]
        results: list[tuple[str, Path]] = []
        for raw_rel in sorted(set(raw_paths)):
            rel = raw_rel.replace("\\", "/")
            if _is_excluded_rel_path(rel):
                continue
            full = self.root / rel
            try:
                if not full.is_file():
                    continue
                if full.stat().st_size > MAX_SOURCE_FILE_BYTES:
                    continue
            except OSError:
                continue
            results.append((rel, full))
        return results

    def _discover_python_files(self) -> list[tuple[str, Path]]:
        git_files = self._discover_git_python_files()
        if git_files is not None:
            return git_files

        results: list[tuple[str, Path]] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if not _is_excluded_dir(d))
            for fname in sorted(filenames):
                if Path(fname).suffix.lower() not in SOURCE_EXTS:
                    continue
                full = Path(dirpath) / fname
                try:
                    if full.stat().st_size > MAX_SOURCE_FILE_BYTES:
                        continue
                except OSError:
                    continue
                rel = full.relative_to(self.root).as_posix()
                results.append((rel, full))
        return results

    def _load_cache(self) -> dict[str, dict[str, Any]]:
        if not self.cache_path.is_file():
            return {}
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("version") == CACHE_VERSION:
                files = raw.get("files", {})
                if isinstance(files, dict):
                    return files
        except Exception:
            return {}
        return {}

    def _save_cache(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"version": CACHE_VERSION, "files": self.files}
            self.cache_path.write_text(
                json.dumps(payload, indent=2, sort_keys=True),
                encoding="utf-8",
                newline="\n",
            )
        except OSError:
            pass

    def _resolve_module(self, mod_name: str) -> str | None:
        if not mod_name:
            return None
        parts = mod_name.split(".")
        for end in range(len(parts), 0, -1):
            candidate = ".".join(parts[:end])
            if candidate in self.module_to_file:
                return self.module_to_file[candidate]
        return None

    def _resolve_relative_base(self, rel_posix: str, level: int) -> list[str]:
        pkg_parts = rel_posix[:-3].split("/")[:-1]
        # level == 1 means current package; level == 2 means parent package, etc.
        up = level - 1
        if up > len(pkg_parts):
            return []
        return pkg_parts[: len(pkg_parts) - up] if up > 0 else list(pkg_parts)

    def _resolve_non_python_import(self, rel_posix: str, spec: str) -> str | None:
        """Resolve JS/TS, C/C++, or Rust local import specifiers against indexed repo files."""
        ext = Path(rel_posix).suffix.lower()
        parent = Path(rel_posix).parent

        def norm(p: Path) -> str:
            return os.path.normpath(p.as_posix()).replace("\\", "/").lstrip("./")

        if ext in JS_TS_EXTS:
            bases: list[str] = []
            if spec.startswith((".", "/")):
                bases.append(norm(parent / spec) if spec.startswith(".") else spec.lstrip("/"))
            elif spec.startswith("@/"):
                bases.append(norm(Path("src") / spec[2:]))
                bases.append(spec[2:])
            else:
                return None
            for base in bases:
                if base in self.files:
                    return base
                for try_ext in JS_TS_TRY_EXTS:
                    if f"{base}{try_ext}" in self.files:
                        return f"{base}{try_ext}"
                    if f"{base}/index{try_ext}" in self.files:
                        return f"{base}/index{try_ext}"
            return None

        if ext in C_CPP_EXTS:
            for base in (norm(parent / spec), norm(Path(spec)), norm(Path("include") / spec), norm(Path("src") / spec)):
                if base in self.files:
                    return base
            bname = Path(spec).name
            hits = [f for f in self.files if Path(f).name == bname]
            return hits[0] if len(hits) == 1 else None

        if ext in RUST_EXTS:
            stem = Path(rel_posix).stem
            mod_dir = parent if stem in ("lib", "main", "mod") else parent / stem
            if spec.startswith("mod:"):
                name = spec[4:]
                for cand in (norm(mod_dir / f"{name}.rs"), norm(mod_dir / name / "mod.rs")):
                    if cand in self.files:
                        return cand
                return None
            if spec.startswith("use:"):
                parts = spec[4:].split("::")
                head, rest = parts[0], parts[1:]
                if not rest:
                    return None
                if head == "crate":
                    # Find nearest crate src/ root containing rel_posix
                    p_parts = Path(rel_posix).parts
                    src_root = Path(*p_parts[: p_parts.index("src") + 1]) if "src" in p_parts else Path(".")
                    base = src_root
                elif head == "super":
                    base = parent.parent if parent != Path(".") else Path(".")
                else:  # self
                    base = mod_dir
                for end in range(len(rest), 0, -1):
                    sub = base.joinpath(*rest[:end])
                    for cand in (norm(sub.with_suffix(".rs")), norm(sub / "mod.rs")):
                        if cand in self.files:
                            return cand
        return None

    def _resolve_python_import(
        self, importer_rel: str, mod_name: str, touches_sys_path: bool
    ) -> str | None:
        hit = self._resolve_module(mod_name)
        if hit:
            return hit
        if mod_name and "." not in mod_name and mod_name not in sys.stdlib_module_names:
            parent = Path(importer_rel).parent.as_posix()
            init_rel = f"{parent}/__init__.py" if parent != "." else "__init__.py"
            if init_rel not in self.files:
                sib = f"{parent}/{mod_name}.py" if parent != "." else f"{mod_name}.py"
                if sib in self.files and sib != importer_rel:
                    return sib
            if touches_sys_path and mod_name in self._unique_stems and self._unique_stems[mod_name] != importer_rel:
                return self._unique_stems[mod_name]
        return None

    def _build_edges(self) -> None:
        stem_map: dict[str, list[str]] = defaultdict(list)
        for rel_posix in self.files:
            for mod in _module_names_for_file(rel_posix):
                self.module_to_file.setdefault(mod, rel_posix)
            if rel_posix.endswith(".py") and Path(rel_posix).name not in ("__init__.py", "conftest.py"):
                stem = Path(rel_posix).stem
                if self.files[rel_posix].get("parse_mode") != "ghost" or stem not in stem_map:
                    stem_map[stem].append(rel_posix)
        self._unique_stems = {s: ps[0] for s, ps in stem_map.items() if len(ps) == 1}

        for rel_posix, entry in self.files.items():
            for raw_spec in entry.get("raw_imports", []):
                target = self._resolve_non_python_import(rel_posix, raw_spec)
                if target and target != rel_posix:
                    self.imports_map[rel_posix].add(target)
                    self.imported_by[target].add(rel_posix)

            touches_sp = bool(entry.get("touches_sys_path"))
            for imp in entry.get("imports", []):
                target = self._resolve_python_import(rel_posix, imp, touches_sp)
                if target and target != rel_posix:
                    self.imports_map[rel_posix].add(target)
                    self.imported_by[target].add(rel_posix)

            for fi in entry.get("from_imports", []):
                level = int(fi.get("level", 0) or 0)
                mod = str(fi.get("module", "") or "")
                names = [str(n) for n in fi.get("names", [])]
                if level > 0:
                    base_parts = self._resolve_relative_base(rel_posix, level)
                    full_mod = ".".join(base_parts + mod.split(".")) if mod else ".".join(base_parts)
                else:
                    full_mod = mod

                matched_any = False
                for name in names:
                    if name == "*":
                        continue
                    sub_mod = f"{full_mod}.{name}" if full_mod else name
                    sub_target = (
                        self._resolve_python_import(rel_posix, sub_mod, touches_sp)
                        if level == 0 and not full_mod
                        else self._resolve_module(sub_mod)
                    )
                    if sub_target and sub_target != rel_posix:
                        self.imports_map[rel_posix].add(sub_target)
                        self.imported_by[sub_target].add(rel_posix)
                        matched_any = True

                if full_mod:
                    base_target = (
                        self._resolve_python_import(rel_posix, full_mod, touches_sp)
                        if level == 0
                        else self._resolve_module(full_mod)
                    )
                    if base_target and base_target != rel_posix:
                        if not matched_any or not base_target.endswith("__init__.py"):
                            self.imports_map[rel_posix].add(base_target)
                            self.imported_by[base_target].add(rel_posix)

        # Classic <script> JS unique-global & Object.assign(globalThis) bridge edges.
        js_owners: dict[str, set[str]] = defaultdict(set)
        for rel_posix, entry in self.files.items():
            if Path(rel_posix).suffix.lower() not in JS_TS_EXTS:
                continue
            for sym in entry.get("js_defs", ()):
                js_owners[sym].add(rel_posix)
            for sym, spec in (entry.get("js_bridges") or {}).items():
                resolved = self._resolve_non_python_import(rel_posix, spec)
                js_owners[sym].add(resolved or rel_posix)
        unique_js_owner = {sym: next(iter(owners)) for sym, owners in js_owners.items() if len(owners) == 1}
        if unique_js_owner:
            for rel_posix, entry in self.files.items():
                if Path(rel_posix).suffix.lower() not in JS_TS_EXTS:
                    continue
                for ref in entry.get("js_refs", ()):
                    owner = unique_js_owner.get(ref)
                    if owner and owner != rel_posix:
                        self.imports_map[rel_posix].add(owner)
                        self.imported_by[owner].add(rel_posix)

        # Implicit pytest conftest.py fixture edges for test modules.
        conftests = {p for p in self.files if Path(p).name == "conftest.py"}
        for rel_posix in self.files:
            p = Path(rel_posix)
            is_test = (
                p.name.startswith("test_")
                or p.name.endswith("_test.py")
                or "tests" in p.parts
            )
            if not is_test or p.name == "conftest.py":
                continue
            cur = p.parent
            while True:
                cand = (cur / "conftest.py").as_posix()
                if cand.startswith("./"):
                    cand = cand[2:]
                if cand in conftests:
                    self.fixture_deps[rel_posix].add(cand)
                    self.imports_map[rel_posix].add(cand)
                    self.imported_by[cand].add(rel_posix)
                if cur == Path(".") or cur == cur.parent:
                    break
                cur = cur.parent

    def _load_couplings(self) -> None:
        cpath = self.root / ".agents" / "couplings.json"
        if not cpath.is_file():
            return
        try:
            raw = json.loads(cpath.read_text(encoding="utf-8"))
        except Exception as exc:
            self.warnings.append(f".agents/couplings.json parse error: {exc}")
            return

        items = raw.get("couplings") if isinstance(raw, dict) else raw
        if items is None and isinstance(raw, dict):
            items = raw.get("edges", [])
        if not isinstance(items, list):
            return

        for item in items:
            if not isinstance(item, dict):
                continue
            src = item.get("source") or item.get("from") or ""
            dst = item.get("target") or item.get("to") or ""
            if not src or not dst:
                continue
            self.couplings.append(
                {
                    "source": _norm_rel(str(src), self.root),
                    "target": _norm_rel(str(dst), self.root),
                    "kind": str(item.get("kind") or item.get("type") or "coupling"),
                    "severity": str(item.get("severity") or "medium").lower(),
                    "contract": str(
                        item.get("contract")
                        or item.get("note")
                        or item.get("description")
                        or ""
                    ),
                    "bidirectional": bool(item.get("bidirectional", True)),
                    "symbols": [str(s) for s in item.get("symbols", [])],
                    "asserts": list(item.get("asserts") or []),
                }
            )

    def _detect_fanout_pools(self) -> None:
        by_dir: dict[str, list[str]] = defaultdict(list)
        for rel_posix in sorted(self.files):
            p = Path(rel_posix)
            if p.name in ("__init__.py", "conftest.py"):
                continue
            dir_posix = p.parent.as_posix()
            if dir_posix == ".":
                continue
            # Leaf module: no importers except possibly its own directory's __init__.py
            dir_init = f"{dir_posix}/__init__.py"
            ext_importers = self.imported_by.get(rel_posix, set()) - {dir_init}
            if not ext_importers:
                by_dir[dir_posix].append(rel_posix)

        for dir_posix, members in sorted(by_dir.items()):
            if len(members) <= FANOUT_COLLAPSE_THRESHOLD:
                continue

            # Group by uniform archetype (shared local imports / base classes / public interface).
            buckets: dict[tuple[Any, ...], list[str]] = defaultdict(list)
            for m in members:
                entry = self.files[m]
                loc_imps = tuple(sorted(self.imports_map.get(m, set())))
                bases = tuple(sorted(entry.get("base_classes", [])))
                pub_defs = tuple(
                    sorted(
                        s["name"]
                        for s in entry.get("symbols", [])
                        if s.get("public") and s.get("kind") == "def"
                    )
                )
                if loc_imps or bases:
                    key: tuple[Any, ...] = ("dep", loc_imps, bases)
                elif pub_defs:
                    key = ("iface", pub_defs)
                else:
                    key = ("leaf",)
                buckets[key].append(m)

            # Collapse any uniform bucket with > 8 modules; if split slightly by extra helper
            # imports, check if > 8 share a common non-empty local import or public function.
            collapsed: list[str] = []
            for group in buckets.values():
                if len(group) > FANOUT_COLLAPSE_THRESHOLD:
                    collapsed.extend(group)

            if not collapsed:
                import_freq: dict[str, list[str]] = defaultdict(list)
                sym_freq: dict[str, list[str]] = defaultdict(list)
                for m in members:
                    for imp in self.imports_map.get(m, set()):
                        import_freq[imp].append(m)
                    for s in self.files[m].get("symbols", []):
                        if s.get("public"):
                            sym_freq[s["name"]].append(m)
                best = max(
                    list(import_freq.values()) + list(sym_freq.values()),
                    key=len,
                    default=[],
                )
                if len(best) > FANOUT_COLLAPSE_THRESHOLD:
                    collapsed = sorted(set(best))

            if len(collapsed) > FANOUT_COLLAPSE_THRESHOLD:
                collapsed = sorted(set(collapsed))
                canary = collapsed[0]
                self.pools[dir_posix] = {
                    "dir": dir_posix,
                    "members": collapsed,
                    "count": len(collapsed),
                    "canary": canary,
                }
                for m in collapsed:
                    self.file_to_pool[m] = dir_posix

    def format_collapsed_list(self, files: set[str] | list[str]) -> list[str]:
        """Replace collapsed pool members with `dir/* (<N> modules -> canary: <mod>)`."""
        pool_hits: dict[str, list[str]] = defaultdict(list)
        singles: list[str] = []
        for f in sorted(set(files)):
            pool_dir = self.file_to_pool.get(f)
            if pool_dir is not None:
                pool_hits[pool_dir].append(f)
            else:
                singles.append(f)

        out: list[str] = []
        for pool_dir in sorted(pool_hits):
            hits = pool_hits[pool_dir]
            if len(hits) > FANOUT_COLLAPSE_THRESHOLD:
                canary = hits[0]
                out.append(f"{pool_dir}/* ({len(hits)} modules -> canary: {canary})")
            else:
                out.extend(hits)
        out.extend(singles)
        return sorted(out)

    def matching_couplings(self, target_files: set[str], symbol: str | None = None) -> list[dict[str, Any]]:
        matches: list[dict[str, Any]] = []
        for edge in self.couplings:
            src, dst = edge["source"], edge["target"]
            hit = src in target_files or dst in target_files
            if not hit and symbol:
                sym_l = symbol.lower()
                hit = (
                    sym_l in src.lower()
                    or sym_l in dst.lower()
                    or sym_l in edge.get("contract", "").lower()
                    or any(sym_l == s.lower() for s in edge.get("symbols", []))
                )
            if hit:
                matches.append(edge)
        return matches

    def resolve_query(self, query: str) -> tuple[list[str], str | None]:
        """Resolve `<symbol_or_file>` (including `file::symbol`) into (matched_files, symbol_filter)."""
        raw = query.strip()
        sym_filter: str | None = None
        if "::" in raw:
            file_part, sym_filter = raw.split("::", 1)
            raw = file_part.strip()
            sym_filter = sym_filter.strip() or None

        norm = _norm_rel(raw, self.root)

        # 1. Exact relative path match (Python file or non-Python coupled file)
        if norm in self.files:
            return [norm], sym_filter

        # 2. Dotted Python module name
        if raw in self.module_to_file:
            return [self.module_to_file[raw]], sym_filter

        # 3. Basename or path suffix match
        suffix_hits = [
            f
            for f in sorted(self.files)
            if f == norm or f.endswith(f"/{norm}") or Path(f).name == norm
        ]
        if suffix_hits:
            return suffix_hits[:3], sym_filter

        # 4. Non-Python file referenced in couplings.json
        coupling_files = {
            f
            for e in self.couplings
            for f in (e["source"], e["target"])
            if f == norm or f.endswith(f"/{norm}") or Path(f).name == norm
        }
        if coupling_files:
            return sorted(coupling_files)[:3], sym_filter

        # 5. Symbol definition lookup across indexed Python files
        sym_hits: list[str] = []
        for f, entry in sorted(self.files.items()):
            for s in entry.get("symbols", []):
                if s.get("name") == raw:
                    sym_hits.append(f)
                    break
                for m in s.get("methods", []):
                    if m.split("(", 1)[0] == raw:
                        sym_hits.append(f)
                        break
        if sym_hits:
            return sorted(set(sym_hits))[:4], raw

        # 6. Substring fallback on symbol names
        sub_hits: list[str] = []
        raw_l = raw.lower()
        for f, entry in sorted(self.files.items()):
            if any(raw_l in s.get("name", "").lower() for s in entry.get("symbols", [])):
                sub_hits.append(f)
        if sub_hits:
            return sub_hits[:3], raw

        return [], sym_filter or raw

    def render_impact(self, query: str, *, compact: bool = False) -> str:
        """Render strictly < 35 lines of impact analysis."""
        matched_files, sym_filter = self.resolve_query(query)
        lines: list[str] = []

        if not matched_files:
            couplings = self.matching_couplings(set(), symbol=query)
            lines.append(f"IMPACT: {query} (no Python AST match)")
            if couplings:
                lines.append("Couplings (.agents/couplings.json):")
                for c in couplings[:6]:
                    arrow = "<->" if c["bidirectional"] else "->"
                    note = f" | {c['contract']}" if c["contract"] else ""
                    lines.append(f"  - {c['source']} {arrow} {c['target']} [{c['kind']}]{note}")
            else:
                lines.append("  No matching file, symbol, or coupling edge found.")
            return "\n".join(lines[:MAX_IMPACT_LINES])

        primary = matched_files[0]
        extra = f" (+{len(matched_files) - 1} other matches)" if len(matched_files) > 1 else ""
        sym_tag = f"::{sym_filter}" if sym_filter else ""
        lines.append(f"IMPACT: {primary}{sym_tag}{extra}")

        for f in matched_files:
            entry = self.files.get(f)
            if entry and entry.get("parse_mode") == "regex_fallback":
                lines.append(f"WARN: {f} parsed via regex fallback ({entry.get('syntax_error')})")

        # Public signatures
        sig_lines: list[str] = []
        for f in matched_files:
            entry = self.files.get(f)
            if not entry:
                continue
            prefix = f"{f}:" if len(matched_files) > 1 else ""
            for s in entry.get("symbols", []):
                if sym_filter and s["name"] != sym_filter and not any(
                    m.startswith(sym_filter + "(") for m in s.get("methods", [])
                ):
                    continue
                if not sym_filter and not s.get("public", True):
                    continue
                sig_lines.append(f"  - L{s['lineno']} {prefix}{s['signature']}")
        if sig_lines:
            lines.append("Public Signatures:")
            lines.extend(sig_lines[:8])
            if len(sig_lines) > 8:
                lines.append(f"  ... (+{len(sig_lines) - 8} more signatures)")

        # 1-hop AST callers (with fan-out collapse)
        all_callers: set[str] = set()
        for f in matched_files:
            all_callers.update(self.imported_by.get(f, set()))
        all_callers -= set(matched_files)
        collapsed_callers = self.format_collapsed_list(all_callers)
        lines.append(f"1-Hop AST Consumers ({len(all_callers)} files):")
        if collapsed_callers:
            for item in collapsed_callers[:10]:
                lines.append(f"  - {item}")
            if len(collapsed_callers) > 10:
                lines.append(f"  ... (+{len(collapsed_callers) - 10} more consumers)")
        else:
            lines.append("  - (none)")

        # 1-hop local dependencies
        all_deps: set[str] = set()
        for f in matched_files:
            all_deps.update(self.imports_map.get(f, set()))
        all_deps -= set(matched_files)
        if all_deps:
            dep_list = sorted(all_deps)
            preview = ", ".join(dep_list[:6])
            if len(dep_list) > 6:
                preview += f", ... (+{len(dep_list) - 6})"
            lines.append(f"1-Hop Local Deps ({len(dep_list)}): {preview}")

        # Relevant collapsed pools in target directory
        target_dirs = {Path(f).parent.as_posix() for f in matched_files}
        rel_pools = [p for d, p in self.pools.items() if d in target_dirs]
        if rel_pools:
            lines.append("Collapsed Leaf Pools:")
            for p in rel_pools[:3]:
                lines.append(f"  - {p['dir']}/* ({p['count']} modules -> canary: {p['canary']})")

        # Dark-matter couplings
        couplings = self.matching_couplings(set(matched_files), symbol=sym_filter)
        if couplings:
            lines.append("Dark-Matter Couplings (.agents/couplings.json):")
            for c in couplings[:5]:
                arrow = "<->" if c["bidirectional"] else "->"
                note = f" | {c['contract']}" if c["contract"] else ""
                lines.append(f"  - {c['source']} {arrow} {c['target']} [{c['kind']}]{note}")

        oracles = {f for f in matched_files if _is_test_oracle(f)}
        frontier, seen = set(matched_files), set(matched_files)
        for _ in range(2):
            nxt = {c for node in frontier for c in self.imported_by.get(node, ())}
            for node in frontier:
                for e in self.couplings:
                    if e["source"] == node or e["target"] == node:
                        nxt.add(e["target"] if e["source"] == node else e["source"])
            nxt -= seen
            seen |= nxt
            oracles.update(c for c in nxt if _is_test_oracle(c))
            frontier = nxt
        conv = {
            n
            for f in matched_files
            if Path(f).stem not in ("__init__", "conftest")
            for n in (f"test_{Path(f).stem}.py", f"{Path(f).stem}_test.py")
        }
        if conv:
            oracles.update(c for c in self.files if Path(c).name in conv)

        n_t, n_c, n_o = len(matched_files), len(all_callers) + len(couplings), len(oracles)
        choke = " (chokepoint)" if n_c >= 3 else ""
        env = (
            "WAVE0_ADD_ORACLE_THEN_EDIT"
            if n_o == 0
            else ("DIRECT_SURGERY" if n_t <= 2 and n_c == 0 else "DIRECT_IF_INTERNAL | LOCK_CONTRACT_THEN_EDIT_SEQUENTIALLY")
        )
        topo_line = f"Topology: {n_t} target(s), {len(all_callers)} caller(s){choke}, {n_o} 2-hop test oracle(s) -> {env}"
        footer = [topo_line, *_active_adr_lines(self.root, matched_files)]
        if compact:
            def show(label, paths):
                values = sorted(paths)
                more = f" (+{len(values)-5})" if len(values) > 5 else ""
                return label + ": " + (", ".join(values[:5]) or "-") + more

            return "\n".join([
                lines[0], topo_line, show("Tests", oracles), show("Callers", all_callers),
                show("Contracts", {e["kind"] for e in couplings}),
                *_active_adr_lines(self.root, matched_files),
            ])
        cap = MAX_IMPACT_LINES - len(footer)
        if len(lines) > cap:
            kept = lines[: cap - 1]
            kept.append(f"... ({len(lines) - len(kept)} lines truncated; cap < 35)")
            lines = kept
        lines.extend(footer)
        return "\n".join(lines)

    def render_impact_json(self, query: str) -> dict[str, Any]:
        """Return structured impact topology metrics for deterministic routing."""
        matched_files, sym_filter = self.resolve_query(query)
        all_callers: set[str] = set()
        all_deps: set[str] = set()
        for f in matched_files:
            all_callers.update(self.imported_by.get(f, set()))
            all_deps.update(self.imports_map.get(f, set()))
        all_callers -= set(matched_files)
        all_deps -= set(matched_files)
        couplings = self.matching_couplings(set(matched_files), symbol=sym_filter)
        oracles = {f for f in matched_files if _is_test_oracle(f)}
        frontier, seen = set(matched_files), set(matched_files)
        for _ in range(2):
            nxt = {c for node in frontier for c in self.imported_by.get(node, ())}
            for node in frontier:
                for e in self.couplings:
                    if e["source"] == node or e["target"] == node:
                        nxt.add(e["target"] if e["source"] == node else e["source"])
            nxt -= seen
            seen |= nxt
            oracles.update(c for c in nxt if _is_test_oracle(c))
            frontier = nxt
        conv = {
            n
            for f in matched_files
            if Path(f).stem not in ("__init__", "conftest")
            for n in (f"test_{Path(f).stem}.py", f"{Path(f).stem}_test.py")
        }
        if conv:
            oracles.update(c for c in self.files if Path(c).name in conv)
        loc_by_file: dict[str, int] = {}
        for f in matched_files:
            fp = self.root / f
            try:
                loc_by_file[f] = len(fp.read_bytes().splitlines()) if fp.is_file() else 0
            except OSError:
                loc_by_file[f] = 0
        n_c = len(all_callers) + len(couplings)
        n_o = len(oracles)
        env = (
            "WAVE0_ADD_ORACLE_THEN_EDIT"
            if n_o == 0
            else ("DIRECT_SURGERY" if len(matched_files) <= 2 and n_c == 0 else "DIRECT_IF_INTERNAL | LOCK_CONTRACT_THEN_EDIT_SEQUENTIALLY")
        )
        return {
            "query": query,
            "symbol_filter": sym_filter,
            "matched_files": matched_files,
            "fan_in": len(all_callers),
            "fan_out": len(all_deps),
            "callers": sorted(all_callers),
            "deps": sorted(all_deps),
            "test_oracles_2hop": sorted(oracles),
            "chokepoint": n_c >= 3,
            "couplings": [
                {
                    "source": c["source"],
                    "target": c["target"],
                    "kind": c["kind"],
                    "severity": c.get("severity", "medium"),
                    "has_asserts": bool(c.get("asserts")),
                    "bidirectional": c["bidirectional"],
                    "symbols": c.get("symbols", []),
                }
                for c in couplings
            ],
            "active_adrs": _active_adr_lines(self.root, matched_files),
            "loc_by_file": loc_by_file,
            "envelope": env,
        }

    def _one_hop_neighbors(self, file_set: set[str]) -> tuple[set[str], set[str]]:
        """Return (dependencies_and_fixtures_and_couplings, consumers_and_couplings) for a set."""
        deps: set[str] = set()
        consumers: set[str] = set()
        for f in file_set:
            deps.update(self.imports_map.get(f, set()))
            consumers.update(self.imported_by.get(f, set()))
            for edge in self.couplings:
                if edge["source"] == f:
                    deps.add(edge["target"])
                    if edge["bidirectional"]:
                        consumers.add(edge["target"])
                elif edge["target"] == f:
                    consumers.add(edge["source"])
                    if edge["bidirectional"]:
                        deps.add(edge["source"])
        return deps - file_set, consumers - file_set

    def render_lock_check(
        self, w1_raw: list[str], w2_raw: list[str], *extra_groups: list[str]
    ) -> str:
        """Check direct overlaps, direct cross-edges, and shared 1-hop chokepoints across N >= 2 workers."""
        wsets = [{_norm_rel(p, self.root) for p in g if p.strip()} for g in (w1_raw, w2_raw, *extra_groups)]
        all_targets = sorted(set().union(*wsets))
        fmt_lock = lambda ids: f"WRITE: W{ids[0]} | READ-ONLY: {', '.join(f'W{k}' for k in ids[1:])}"  # noqa: E731
        overlaps = {
            f: [idx + 1 for idx, w in enumerate(wsets) if f in w]
            for f in all_targets
            if sum(f in w for w in wsets) >= 2
        }

        cross_edges: list[str] = []
        for i in range(len(wsets)):
            for j in range(i + 1, len(wsets)):
                wi, wj = wsets[i], wsets[j]
                for a in sorted(wi):
                    for b in sorted(wj):
                        if b in self.imports_map.get(a, set()):
                            cross_edges.append(f"{a} -> {b} (AST import)")
                        if a in self.imports_map.get(b, set()):
                            cross_edges.append(f"{b} -> {a} (AST import)")
                for edge in self.couplings:
                    s, t = edge["source"], edge["target"]
                    if (s in wi and t in wj) or (s in wj and t in wi):
                        cross_edges.append(f"{s} <-> {t} (couplings.json: {edge['kind']})")

        neighbors = [self._one_hop_neighbors(w) for w in wsets]
        deps_list, cons_list = [nb[0] for nb in neighbors], [nb[1] for nb in neighbors]

        def shared_holders(buckets: list[set[str]], exclude: set[str]) -> dict[str, list[int]]:
            out: dict[str, list[int]] = {}
            for f in sorted(set().union(*buckets) - exclude):
                holders = [idx + 1 for idx, b in enumerate(buckets) if f in b]
                if len(holders) >= 2:
                    owners = [idx + 1 for idx, w in enumerate(wsets) if f in w]
                    out[f] = [owners[0], *[k for k in holders if k != owners[0]]] if owners else holders
            return out

        shared_deps = shared_holders(deps_list, set(overlaps))
        shared_consumers = shared_holders(cons_list, set(overlaps) | set(shared_deps))

        if not (overlaps or cross_edges or shared_deps or shared_consumers):
            lines = ["LOCK-CHECK: CLEAN (disjoint scopes, 0 shared 1-hop chokepoints)"]
            lines.extend(f"  W{idx} ({len(w)}): {', '.join(sorted(w))}" for idx, w in enumerate(wsets, 1))
            return "\n".join(lines)

        lines = ["LOCK-CHECK: CHOKEPOINTS DETECTED"]
        if overlaps:
            lines.append("Direct Path Overlaps:")
            lines.extend(f"  - {f}  => Lock: {fmt_lock(ids)}" for f, ids in overlaps.items())
        if cross_edges:
            lines.append("Direct Cross-Worker Couplings:")
            lines.extend(f"  - {e}" for e in sorted(set(cross_edges)))
        if shared_deps:
            lines.append("Shared 1-Hop Dependency / Fixture Chokepoints:")
            for f, ids in shared_deps.items():
                tag = " (pytest fixture)" if Path(f).name == "conftest.py" else ""
                lines.append(f"  - {f}{tag}  => Lock: {fmt_lock(ids)}")
        if shared_consumers:
            lines.append("Shared 1-Hop Integration Consumers:")
            lines.extend(f"  - {f}  => Lock: {fmt_lock(ids)}" for f, ids in shared_consumers.items())
        return "\n".join(lines)

    def render_module_map(self) -> str:
        """Render `.agents/rules/module-map.md` strictly under 12,000 bytes."""
        header = [
            "---",
            "trigger: model_decision",
            'description: "Auto-generated AST architectural hub map, modular leaf pools, and dark-matter couplings for blast-radius planning."',
            "---",
            "",
            "# Repository Module Map (Auto-Generated by `scripts/repo_graph.py`)",
            "",
            f"- **Indexed Python files:** `{len(self.files)}` | **Collapsed leaf pools:** `{len(self.pools)}` | **Couplings:** `{len(self.couplings)}`",
            "- **Pre-flight commands:** `python scripts/repo_graph.py --impact \"<symbol_or_file>\"` | `python scripts/repo_graph.py --lock-check <W1...> -- <W2...>`",
            "",
        ]

        # Rank architectural hubs (exclude collapsed leaves)
        ranked: list[tuple[int, int, str]] = []
        for f in self.files:
            if f in self.file_to_pool:
                continue
            in_deg = len(self.imported_by.get(f, set()))
            out_deg = len(self.imports_map.get(f, set()))
            ranked.append((in_deg, out_deg, f))
        ranked.sort(key=lambda t: (-t[0], -t[1], t[2]))

        hub_rows: list[str] = [
            "## Top Architectural Hubs",
            "",
            "| Module | Fan-In | Fan-Out | Key Public Symbols |",
            "|---|---:|---:|---|",
        ]
        for in_deg, out_deg, f in ranked[:40]:
            syms = [
                s["name"]
                for s in self.files[f].get("symbols", [])
                if s.get("public", True)
            ][:4]
            sym_str = ", ".join(f"`{s}`" for s in syms) if syms else "—"
            hub_rows.append(f"| `{f}` | {in_deg} | {out_deg} | {sym_str} |")

        pool_rows: list[str] = []
        if self.pools:
            pool_rows.extend(["", "## Collapsed Modular Leaf Pools", ""])
            for p in self.pools.values():
                pool_rows.append(
                    f"- `{p['dir']}/*` ({p['count']} modules -> canary: `{p['canary']}`)"
                )

        coupling_rows: list[str] = []
        if self.couplings:
            coupling_rows.extend(["", "## Dark-Matter Couplings (`.agents/couplings.json`)", ""])
            for c in self.couplings[:25]:
                arrow = "<->" if c["bidirectional"] else "->"
                note = f" — {c['contract']}" if c["contract"] else ""
                coupling_rows.append(f"- `{c['source']}` {arrow} `{c['target']}` (`{c['kind']}`){note}")

        sections = header + hub_rows + pool_rows + coupling_rows
        content = "\n".join(sections).rstrip() + "\n"

        # Enforce strict < 12,000-byte budget cleanly on line boundaries.
        for rows, min_keep in ((hub_rows, 6), (coupling_rows, 3), (pool_rows, 3)):
            while len(content.encode("utf-8")) > MAX_MAP_BYTES and len(rows) > min_keep:
                rows.pop()
                content = "\n".join(header + hub_rows + pool_rows + coupling_rows).rstrip() + "\n"

        return content

    def corpus_source_bytes(self) -> int:
        return sum(int(entry.get("size", 0) or 0) for entry in self.files.values())

    def credited_neighborhood_slices(
        self, file_set: set[str]
    ) -> tuple[int, list[dict[str, Any]]]:
        """Compute slice-capped 1-hop read credits (<= 12 KB/file, 1 canary per pool).

        Returns `(total_capped_bytes, [{"h": sha256_16, "b": capped_bytes}, ...])`.
        """
        credited: list[dict[str, Any]] = []
        total = 0
        seen_pools: set[str] = set()
        seen_files: set[str] = set()

        for f in sorted(file_set):
            if f not in self.files:
                continue
            pool_dir = self.file_to_pool.get(f)
            if pool_dir is not None:
                if pool_dir in seen_pools:
                    continue
                seen_pools.add(pool_dir)
                rep = self.pools[pool_dir]["canary"]
            else:
                rep = f

            if rep in seen_files:
                continue
            seen_files.add(rep)
            raw_sz = int(self.files.get(rep, {}).get("size", 0) or 0)
            capped = min(raw_sz, SLICE_CAP_BYTES)
            path_hash = hashlib.sha256(rep.encode("utf-8")).hexdigest()[:16]
            credited.append({"h": path_hash, "b": capped})
            total += capped
        return (total, credited)

    def impact_telemetry_meta(self, query: str) -> tuple[str, int, dict[str, Any]]:
        """Return `(canonical_target, slice_capped_bytes, meta_dict)` for an `--impact` query."""
        matched_files, sym_filter = self.resolve_query(query)
        if not matched_files:
            return (
                _norm_rel(query, self.root),
                0,
                {"slice_cap_bytes": SLICE_CAP_BYTES, "credited_files": []},
            )
        primary = matched_files[0]
        canonical = f"{primary}::{sym_filter}" if sym_filter else primary
        neighborhood: set[str] = set(matched_files)
        for f in matched_files:
            neighborhood.update(self.imported_by.get(f, set()))
            neighborhood.update(self.imports_map.get(f, set()))
        total_bytes, credited = self.credited_neighborhood_slices(neighborhood)
        return (
            canonical,
            total_bytes,
            {"slice_cap_bytes": SLICE_CAP_BYTES, "credited_files": credited},
        )

    def lock_check_telemetry_meta(
        self, w1_raw: list[str], w2_raw: list[str], *extra_groups: list[str]
    ) -> tuple[str, int, dict[str, Any]]:
        """Return `(canonical_target, slice_capped_bytes, meta_dict)` for a `--lock-check` query."""
        wsets = [{_norm_rel(p, self.root) for p in g if p.strip()} for g in (w1_raw, w2_raw, *extra_groups)]
        canonical = "lock:" + "--".join(",".join(sorted(w)) for w in wsets)
        neighborhood = set().union(*wsets, *(self._one_hop_neighbors(w)[0] for w in wsets))
        total_bytes, credited = self.credited_neighborhood_slices(neighborhood)
        return (
            canonical,
            total_bytes,
            {"slice_cap_bytes": SLICE_CAP_BYTES, "credited_files": credited},
        )

    def write_module_map(self) -> Path:
        out_path = self.root / ".agents" / "rules" / "module-map.md"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        content = self.render_module_map()
        out_path.write_text(content, encoding="utf-8", newline="\n")
        return out_path


def _glob_match(rel: str, pattern: str) -> bool:
    """fnmatch on POSIX relpaths; `**/` also matches zero directories."""
    return fnmatchcase(rel, pattern) or fnmatchcase(rel, pattern.replace("**/", ""))


def _active_adr_lines(root: Path, files: list[str]) -> list[str]:
    """Return <= 2 `ADR:` lines for active docs/adr/*.md whose `touches` glob matches `files`."""
    adr_dir = root / "docs" / "adr"
    if not files or not adr_dir.is_dir():
        return []
    out: list[str] = []
    for p in sorted(adr_dir.glob("*.md")):
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        if not lines or len(lines) > ADR_MAX_LINES or lines[0].strip() != "---":
            continue
        meta: dict[str, str] = {}
        touches: list[str] = []
        key = ""
        for ln in lines[1:]:
            s = ln.strip()
            if s == "---":
                break
            if s.startswith("- ") and key == "touches":
                touches.append(s[2:].strip().strip("'\""))
                continue
            k, sep, v = s.partition(":")
            if not sep:
                continue
            key, v = k.strip().lower(), v.strip()
            if key == "touches" and v.startswith("["):
                touches += [t.strip().strip("'\"") for t in v.strip("[]").split(",") if t.strip()]
            else:
                meta[key] = v.strip("'\"")
        if meta.get("status", "").lower() != "active":
            continue
        if any(_glob_match(f, g) for f in files for g in touches if g):
            out.append(f"ADR: docs/adr/{p.name} — {meta.get('title') or p.stem} (active)")
            if len(out) >= ADR_MAX_SHOWN:
                break
    return out


def _extract_file_symbols_local(rel: str, text: str) -> set[str]:
    """Fast file-local symbol extractor for coupling existence checks (no RepoGraph build)."""
    ext = Path(rel).suffix.lower()
    syms: set[str] = set()
    if ext in (".py", ".pyi"):
        try:
            tree = ast.parse(text, filename=rel)
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    syms.add(node.name)
                elif isinstance(node, ast.ClassDef):
                    syms.add(node.name)
                    for item in node.body:
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            syms.add(item.name)
                elif isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            syms.add(t.id)
                            if t.id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
                                for elt in node.value.elts:
                                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                        syms.add(elt.value)
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    syms.add(node.target.id)
                elif isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        syms.add(alias.asname or alias.name)
            return syms
        except SyntaxError:
            pass
    if ext in JS_TS_EXTS:
        stripped = _strip_js_comments_strings(text)
        for m in re.finditer(
            r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?"
            r"(?:function|class|interface|type|enum|const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)",
            stripped,
            re.MULTILINE,
        ):
            syms.add(m.group(1))
        for m in re.finditer(
            r"^\s+(?:async\s+|static\s+|get\s+|set\s+)?([A-Za-z_$][A-Za-z0-9_$]*)\s*\([^)]*\)\s*\{",
            stripped,
            re.MULTILINE,
        ):
            if m.group(1) not in ("if", "for", "while", "switch", "catch", "function"):
                syms.add(m.group(1))
        for m in RE_JS_WINDOW_DEF.finditer(stripped):
            syms.add(m.group(1))
        for m in RE_JS_OBJ_ASSIGN_GLOBAL.finditer(stripped):
            for entry in m.group(1).split(","):
                k = entry.strip().split(":", 1)[0].strip()
                if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", k):
                    syms.add(k)
        for m in re.finditer(r"export\s*\{([^}]+)\}", stripped):
            for entry in m.group(1).split(","):
                tok = entry.strip().split(" as ")[-1].strip()
                if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", tok):
                    syms.add(tok)
        return syms
    for m in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", text):
        syms.add(m.group(1))
    return syms


def _path_or_glob_exists(root: Path, rel: str) -> bool:
    if any(ch in rel for ch in ("*", "?", "[")):
        return any(root.glob(rel))
    return (root / rel).is_file()


def verify_couplings(
    root: Path,
    *,
    check_refs: bool = False,
    strict: bool = False,
    changed_files: set[str] | None = None,
) -> tuple[str, int]:
    """Execute couplings.json `asserts` (plus optional file/symbol ref checks). Returns (output, exit_code)."""
    t0 = time.perf_counter()
    cpath = root / ".agents" / "couplings.json"
    try:
        raw = json.loads(cpath.read_text(encoding="utf-8")) if cpath.is_file() else {}
    except Exception as exc:
        return f".agents/couplings.json:0: [COUPLING] parse error: {exc}\n1 errors (0 asserts checked)", 1
    items = (raw.get("couplings") or raw.get("edges") or []) if isinstance(raw, dict) else raw
    entries = [it for it in (items if isinstance(items, list) else []) if isinstance(it, dict)]
    asserts = [
        a
        for it in entries
        for a in (it.get("asserts") or [])
        if isinstance(a, dict)
    ]
    texts: dict[str, str | None] = {}
    file_syms: dict[str, set[str]] = {}
    errors: list[str] = []
    passive_critical = 0

    def _read_cached(rel: str) -> str | None:
        if rel not in texts:
            try:
                texts[rel] = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                texts[rel] = None
        return texts[rel]

    def _syms_cached(rel: str) -> set[str]:
        if rel not in file_syms:
            txt = _read_cached(rel)
            file_syms[rel] = _extract_file_symbols_local(rel, txt) if txt is not None else set()
        return file_syms[rel]

    scope_refs = changed_files is not None and ".agents/couplings.json" not in changed_files
    for it in entries:
        sev = str(it.get("severity") or "").lower()
        if sev == "critical" and not (it.get("asserts") or []):
            passive_critical += 1
        if not check_refs:
            continue
        src = _norm_rel(str(it.get("source") or it.get("from") or ""), root)
        dst = _norm_rel(str(it.get("target") or it.get("to") or ""), root)
        if scope_refs and changed_files is not None:
            touched = any(
                (ep and (_glob_match(cf, ep) or cf == ep))
                for cf in changed_files
                for ep in (src, dst)
            )
            if not touched:
                continue
        for endpoint in (src, dst):
            if endpoint and not _path_or_glob_exists(root, endpoint):
                errors.append(f"{endpoint}:0: [COUPLING] missing path in .agents/couplings.json")
        declared = [str(s) for s in (it.get("symbols") or []) if str(s).strip()]
        if declared:
            code_endpoints = [
                ep for ep in (src, dst)
                if ep and not any(ch in ep for ch in ("*", "?", "["))
                and Path(ep).suffix.lower() in SOURCE_EXTS
                and (root / ep).is_file()
            ]
            if code_endpoints:
                union_syms: set[str] = set()
                for ep in code_endpoints:
                    union_syms.update(_syms_cached(ep))
                for sym in declared:
                    if sym not in union_syms:
                        errors.append(
                            f"{code_endpoints[0]}:0: [COUPLING] missing symbol {sym!r} "
                            f"(checked {', '.join(code_endpoints)})"
                        )

    for a in asserts:
        name = str(a.get("name") or "assert")
        mode = str(a.get("mode") or "equal")
        if mode == "exists":
            for src in a.get("sources") or []:
                f = _norm_rel(str(src.get("file", "")), root) if isinstance(src, dict) else "?"
                if not _path_or_glob_exists(root, f):
                    errors.append(f"{f}:0: [COUPLING] {name}: missing file")
                    continue
                req_syms = [str(s) for s in (src.get("symbols") or []) if str(s).strip()] if isinstance(src, dict) else []
                if req_syms and not any(ch in f for ch in ("*", "?", "[")):
                    found_syms = _syms_cached(f)
                    for sym in req_syms:
                        if sym not in found_syms:
                            errors.append(f"{f}:0: [COUPLING] {name}: missing symbol {sym!r}")
            continue
        results: list[tuple[str, list[tuple[str, int]]]] = []  # (file, [(value, line), ...])
        for src in a.get("sources") or []:
            f = _norm_rel(str(src.get("file", "")), root) if isinstance(src, dict) else "?"
            pat = str(src.get("pattern", "")) if isinstance(src, dict) else ""
            text = _read_cached(f)
            try:
                rx = re.compile(pat, re.MULTILINE)
            except re.error as exc:
                errors.append(f"{f}:0: [COUPLING] {name}: invalid regex /{pat}/ ({exc})")
                break
            if text is None:
                errors.append(f"{f}:0: [COUPLING] {name}: missing file")
                break
            found = [
                (((m.group(1) if rx.groups else m.group(0)) or "").strip(), text.count("\n", 0, m.start()) + 1)
                for m in rx.finditer(text)
            ]
            if not found:
                errors.append(f"{f}:0: [COUPLING] {name}: no match for /{pat}/")
                break
            results.append((f, found if mode == "same_set" else found[:1]))
        else:
            if mode not in ("equal", "same_set"):
                errors.append(f".agents/couplings.json:0: [COUPLING] {name}: unknown mode {mode!r}")
                continue
            if not results:
                continue
            fa, ma = results[0]
            set_a = {v for v, _ in ma}
            for fb, mb in results[1:]:
                set_b = {v for v, _ in mb}
                if set_a == set_b:
                    continue
                if mode == "equal":
                    va, vb, line = ma[0][0], mb[0][0], mb[0][1]
                else:
                    va = "+{" + ",".join(sorted(set_a - set_b)) + "}"
                    vb = "+{" + ",".join(sorted(set_b - set_a)) + "}"
                    line = next((ln for v, ln in mb if v not in set_a), mb[0][1])
                errors.append(f"{fb}:{line}: [COUPLING] {name}: {fa}={va} != {fb}={vb}")

    if strict and passive_critical:
        errors.append(f".agents/couplings.json:0: [COUPLING] {passive_critical} critical coupling(s) have 0 asserts")

    ms = int(round((time.perf_counter() - t0) * 1000))
    if errors:
        shown = errors[:MAX_COUPLING_ERRORS]
        shown.append(f"{len(errors)} errors ({len(asserts)} asserts checked)")
        return "\n".join(shown), 1
    warn_tag = f" | WARN: {passive_critical} passive critical" if (passive_critical and check_refs) else ""
    if not asserts:
        return f"PASS [couplings | 0 asserts (passive only){warn_tag} | {ms}ms]", 0
    return f"PASS [couplings | {len(asserts)} asserts{warn_tag} | {ms}ms]", 0


_BRACE_STRIP = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`[^`]*`|//.*$')
_BRACE_DECL = re.compile(
    r"^(?:export\s+|default\s+|pub(?:\([\w:]+\))?\s+|public\s+|private\s+|protected\s+|static\s+|"
    r"async\s+|abstract\s+|final\s+|unsafe\s+)*"
    r"(?:function\b|class\b|interface\b|type\b|enum\b|struct\b|impl\b|trait\b|fn\b|func\b|"
    r"const\b|let\b|var\b|namespace\b|mod\b|module\.exports\b)"
)
_CONTROL = re.compile(r"^(?:\}\s*)?(?:if|else|for|while|switch|try|catch|finally|do|return|case)\b")


def _outline_python(source: str) -> list[str]:
    tree = ast.parse(source)
    out: list[str] = []

    def doc(node: ast.AsyncFunctionDef | ast.FunctionDef | ast.ClassDef | ast.Module) -> str:
        d = (ast.get_docstring(node) or "").strip()
        first = d.splitlines()[0] if d else ""
        return f"  # {first[:57] + '...' if len(first) > 60 else first}" if first else ""

    def walk(body: list[ast.stmt], depth: int) -> None:
        pad = "  " * depth
        for node in body:
            if depth == 0 and isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = [t.id for t in targets if isinstance(t, ast.Name) and t.id.isupper()]
                if names:
                    val = ast.unparse(node.value) if node.value is not None else ""
                    out.append(f"L{node.lineno} {', '.join(names)} = {val if len(val) <= 40 else '...'}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kw = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
                out.append(f"{pad}L{node.lineno}-{node.end_lineno} {kw} {node.name}({_format_args(node.args)}){ret}{doc(node)}")
            elif isinstance(node, ast.ClassDef):
                bases = ", ".join(ast.unparse(b) for b in node.bases)
                out.append(f"{pad}L{node.lineno}-{node.end_lineno} class {node.name}{f'({bases})' if bases else ''}{doc(node)}")
                walk(node.body, depth + 1)

    walk(tree.body, 0)
    return out


def _outline_braces(lines: list[str]) -> list[str]:
    out: list[str] = []
    depth = 0
    for i, line in enumerate(lines, start=1):
        code = _BRACE_STRIP.sub("", line).strip()
        if depth <= 1 and code and code not in ("{", "}") and not code.startswith(("/*", "*", "#")):
            opens = "{" in code
            if (opens and not _CONTROL.match(code)) or (depth == 0 and _BRACE_DECL.match(code)):
                text = line.strip()
                if opens and "{" in text:
                    text = text[: text.index("{") + 1]
                out.append(f"L{i} {'  ' * depth}{text[:110]}")
        depth = max(0, depth + code.count("{") - code.count("}"))
    return out


RE_JS_SHAPE_LINE = re.compile(
    r"\b(?:DataView|Float32Array|Float64Array|Int32Array|Uint32Array|Uint16Array|Uint8Array|STRIDE|BYTES|MAX_[A-Z_]+|0x[0-9a-fA-F]{4,})\b"
)


def _skeleton_python(source: str) -> list[str]:
    """Body-blind, data-shape-aware Python skeleton (fields, schema constants, untruncated defs)."""
    tree = ast.parse(source)
    out: list[str] = []

    def doc(node: ast.AsyncFunctionDef | ast.FunctionDef | ast.ClassDef | ast.Module) -> str:
        d = (ast.get_docstring(node) or "").strip()
        first = d.splitlines()[0] if d else ""
        return f"  # {first[:77] + '...' if len(first) > 80 else first}" if first else ""

    def walk(body: list[ast.stmt], depth: int, emit_fields: bool = False) -> None:
        pad = "  " * depth
        for node in body:
            if depth == 0 and isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = [t.id for t in targets if isinstance(t, ast.Name) and re.fullmatch(r"_?[A-Z][A-Z0-9_]{2,}", t.id)]
                if names:
                    ann = f": {ast.unparse(node.annotation)}" if isinstance(node, ast.AnnAssign) and node.annotation is not None else ""
                    val = ast.unparse(node.value) if node.value is not None else ""
                    val_s = f" = {val if len(val) <= 180 else val[:177] + '...'}" if val else ""
                    out.append(f"L{node.lineno} {', '.join(names)}{ann}{val_s}")
            elif emit_fields and isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                ann = ast.unparse(node.annotation) if node.annotation is not None else ""
                val = f" = {ast.unparse(node.value)[:60]}" if node.value is not None else ""
                out.append(f"{pad}L{node.lineno} {node.target.id}: {ann}{val}")
            elif emit_fields and isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and not t.id.startswith("__"):
                        val = ast.unparse(node.value)[:60] if node.value is not None else ""
                        out.append(f"{pad}L{node.lineno} {t.id} = {val}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kw = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
                ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
                out.append(f"{pad}L{node.lineno}-{node.end_lineno} {kw} {node.name}({_format_args(node.args, max_len=None)}){ret}{doc(node)}")
            elif isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases]
                decs = [ast.unparse(d) for d in node.decorator_list]
                is_shape = any("dataclass" in d for d in decs) or any(
                    k in b for b in bases for k in ("TypedDict", "NamedTuple", "Enum", "IntEnum", "Protocol")
                )
                base_s = f"({', '.join(bases)})" if bases else ""
                tag = " [shape]" if is_shape else ""
                out.append(f"{pad}L{node.lineno}-{node.end_lineno} class {node.name}{base_s}{tag}{doc(node)}")
                walk(node.body, depth + 1, emit_fields=is_shape)

    walk(tree.body, 0, emit_fields=False)
    return out


def _skeleton_js(lines: list[str]) -> list[str]:
    """Body-blind JS/TS skeleton with exports, window/globalThis bindings, methods, and binary shape hints."""
    out = _outline_braces(lines)
    seen = set(out)
    shape_hits = 0
    for i, line in enumerate(lines, start=1):
        s = line.strip()
        if not s or s.startswith(("//", "/*", "*")):
            continue
        is_global = bool(RE_JS_WINDOW_DEF.search(s) or "Object.assign(globalThis" in s or "Object.assign(window" in s)
        is_shape = bool(RE_JS_SHAPE_LINE.search(s)) and shape_hits < 24
        if is_global or is_shape:
            entry = f"L{i} [shape] {s[:140]}"
            if entry not in seen:
                out.append(entry)
                seen.add(entry)
                if is_shape:
                    shape_hits += 1
    out.sort(key=lambda ln: int(ln.split()[0][1:].split("-")[0]) if ln.startswith("L") else 0)
    return out


def render_skeleton(root: Path, file_args: list[str], *, max_bytes: int = 4800) -> tuple[str, int]:
    """Render body-blind, data-shape-aware skeletons for 1+ files under a fair byte budget."""
    if not file_args:
        return "SKELETON ERROR: pass at least one file path", 2
    per_file_cap = max(512, max_bytes // max(1, len(file_args)))
    chunks: list[str] = []
    for raw in file_args:
        rel = _norm_rel(raw, root)
        path = Path(rel) if Path(rel).is_absolute() else root / rel
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            chunks.append(f"# SKELETON ERROR {rel}: {exc.strerror or exc}")
            continue
        lines = source.splitlines()
        if rel.endswith((".py", ".pyi")):
            try:
                entries = _skeleton_python(source)
            except (SyntaxError, ValueError):
                entries = [f"L{i} {ln.rstrip()[:120]}" for i, ln in enumerate(lines, 1) if RE_CLASS.match(ln) or RE_DEF.match(ln)]
        elif Path(rel).suffix.lower() in JS_TS_EXTS:
            entries = _skeleton_js(lines)
        else:
            entries = _outline_braces(lines)
        block = "\n".join([f"# SKELETON {rel} ({len(lines)} lines)", *entries[:OUTLINE_MAX_ENTRIES]])
        chunks.append(_bounded(block, per_file_cap))
    return _bounded("\n\n".join(chunks), max_bytes), 0


def render_outline(root: Path, file_arg: str) -> tuple[str, int]:
    """Read-only signature outline for a > 400-line neighbor file. Returns (output, exit_code)."""
    rel = _norm_rel(file_arg, root)
    path = Path(rel) if Path(rel).is_absolute() else root / rel
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return f"OUTLINE ERROR: cannot read {rel} ({exc.strerror or exc})", 2
    lines = source.splitlines()
    n = len(lines)
    if n <= OUTLINE_MIN_LINES:
        return f"OUTLINE SKIPPED: {rel} has {n} lines (<= {OUTLINE_MIN_LINES}) — view_file it directly.", 0
    entries: list[str] = []
    if rel.endswith((".py", ".pyi")):
        try:
            entries = _outline_python(source)
        except (SyntaxError, ValueError):
            entries = [
                f"L{i} {ln.rstrip()[:110]}"
                for i, ln in enumerate(lines, start=1)
                if RE_CLASS.match(ln) or RE_DEF.match(ln)
            ]
    else:
        entries = _outline_braces(lines)
    if len(entries) > OUTLINE_MAX_ENTRIES:
        extra = len(entries) - OUTLINE_MAX_ENTRIES
        entries = entries[:OUTLINE_MAX_ENTRIES] + [f"... (+{extra} entries truncated; view_file a range)"]
    header = (
        f"# OUTLINE {rel} ({n} lines) — READ-ONLY neighbor scouting. Do NOT --outline a file you "
        "will edit; view_file its exact range instead (avoids double-read)."
    )
    return "\n".join([header, *entries]), 0


def _git_dirty_files(root: Path) -> list[str]:
    """Return sorted repo-relative dirty/staged/untracked files from git status, or []."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5, shell=False,
        )
        if proc.returncode != 0:
            return []
    except (OSError, subprocess.SubprocessError):
        return []
    out: list[str] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        raw = line[3:].strip()
        if " -> " in raw:
            raw = raw.split(" -> ", 1)[1].strip()
        raw = raw.strip('"').replace("\\", "/")
        if raw and not raw.startswith("docs/adr/"):
            out.append(raw)
    return sorted(set(out))


def graduate_adr(
    root: Path,
    title: str,
    *,
    why: str = "",
    rule: str = "",
    touches: list[str] | None = None,
) -> tuple[str, int]:
    """Create a <= 15-line active gated ADR in docs/adr/NNNN-slug.md (auto-detects touches from git)."""
    clean_title = " ".join(title.strip().split())
    if not clean_title:
        return "ADR ERROR: --graduate-adr requires a non-empty title", 2
    adr_dir = root / "docs" / "adr"
    adr_dir.mkdir(parents=True, exist_ok=True)
    nums = [
        int(m.group(1))
        for p in adr_dir.glob("*.md")
        for m in [re.match(r"^(\d+)-", p.name)]
        if m
    ]
    seq = max(nums, default=0) + 1
    slug = re.sub(r"[^a-z0-9]+", "-", clean_title.lower()).strip("-")[:48] or "decision"
    globs = [g.strip().replace("\\", "/") for g in (touches or []) if g.strip()]
    if not globs:
        globs = _git_dirty_files(root)[:8] or ["**"]
    why_line = " ".join(why.strip().split()) or "Graduated from BATON GRAVEYARD."
    rule_line = " ".join(rule.strip().split()) or clean_title
    lines = [
        "---",
        "status: active",
        f"touches: [{', '.join(globs)}]",
        f"title: {clean_title}",
        "---",
        f"Why: {why_line}",
        f"Rule: {rule_line}",
    ]
    dest = adr_dir / f"{seq:04d}-{slug}.md"
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    rel = dest.relative_to(root).as_posix()
    return f"CREATED {rel} ({len(lines)} lines | touches: {', '.join(globs)})", 0


def _bounded(text: str, budget: int) -> str:
    """Include the final newline in the UTF-8 output budget."""
    data = text.encode("utf-8")
    if len(data) < budget:
        return text
    note = "\n... [truncated, narrow the range or increase --max-bytes]"
    return data[:budget - len(note) - 1].decode("utf-8", "ignore") + note


def _symbol_range(rel: str, source: str, name: str) -> tuple[int, int]:
    lines = source.splitlines()
    if match := re.fullmatch(r"(\d+)-(\d+)", name):
        start, end = map(int, match.groups())
        if not 1 <= start <= end <= len(lines):
            raise ValueError(f"invalid line range (file has {len(lines)} lines)")
        return start, end
    hits = []
    if rel.endswith((".py", ".pyi")):
        def visit(node, prefix=""):
            for sub in ast.iter_child_nodes(node):
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    qualified = prefix + sub.name
                    if name in (qualified, sub.name):
                        first = min([sub.lineno, *(d.lineno for d in sub.decorator_list)])
                        hits.append((first, sub.end_lineno))
                    visit(sub, qualified + ".")
                else:
                    visit(sub)

        visit(ast.parse(source))
    elif Path(rel).suffix.lower() in JS_TS_EXTS and re.fullmatch(r"[\w$]+", name):
        # Best effort for JS/TS. Only accept declarations with a recognizable
        # closing brace or a single-line assignment. Use a range for other syntax.
        decl = re.compile(
            r"^(\s*)(?:export\s+)?(?:default\s+)?(?:static\s+)?(?:async\s+)?"
            rf"(?:(?:function|class)\s+{re.escape(name)}\b|(?:let|const|var)\s+{re.escape(name)}\s*=|"
            rf"{re.escape(name)}\s*\([^;]*\)\s*\{{)"
        )
        for i, line in enumerate(lines):
            m = decl.match(line)
            if not m:
                continue
            if line.rstrip().endswith(";") or re.search(r"\{.*\}\s*,?\s*$", line):
                hits.append((i + 1, i + 1))
            elif line.rstrip().endswith("{"):
                close = re.compile(re.escape(m[1]) + r"\}\s*[,;]?\s*(?://.*)?$")
                for j in range(i + 1, len(lines)):
                    if close.fullmatch(lines[j]):
                        hits.append((i + 1, j + 1))
                        break
    if len(hits) != 1:
        starts = ", ".join(str(a) for a, _ in hits[:6])
        raise ValueError(f"{len(hits)} matches for {name} {starts}. Use file::start-end")
    return hits[0]


def render_packet(root: Path, query: str, context: bool, budget: int, *, use_cache: bool = True) -> tuple[str, int]:
    """Return one bounded packet. Never put source text in telemetry."""
    path, _, name = query.partition("::")
    try:
        file = (root / path).resolve(strict=True)
        rel = file.relative_to(root).as_posix()
        if _is_excluded_rel_path(rel) or not file.is_file():
            raise ValueError("expected a project source file")
        if file.suffix.lower() in {".stl", ".step", ".stp", ".gcode", ".bgcode"}:
            raise ValueError("use bb_3d.py --summary for large print artifacts")
        source = file.read_text(encoding="utf-8-sig")
        if "\0" in source:
            raise ValueError("binary file")
        if name:
            start, end = _symbol_range(rel, source, name)
            body = "\n".join(f"{i} {line}" for i, line in
                             enumerate(source.splitlines()[start - 1:end], start))
            body = f"# {rel} L{start}-{end}\n{body}"
        elif context:
            entries = (_outline_python(source) if rel.endswith((".py", ".pyi"))
                       else _outline_braces(source.splitlines()))
            body = "\n".join(entries)
        else:
            raise ValueError("expected file::symbol or file::start-end")
        if context:
            graph = RepoGraph(root=root, use_cache=use_cache)
            graph.build()
            impact = graph.render_impact(rel, compact=True)
            body = _bounded(impact, min(1400, budget // 2)) + "\n" + body
        return _bounded(body, budget), 0
    except (OSError, ValueError, SyntaxError, RecursionError) as exc:
        return _bounded(f"Context error: {exc}", budget), 2


def _parse_cli(argv: list[str]) -> dict[str, Any]:
    """Parse CLI arguments including `--lock-check <A...> -- <B...>` reliably."""
    opts: dict[str, Any] = {
        "root": Path.cwd(),
        "no_cache": False,
        "impact": None,
        "lock_check": None,
        "write_map": False,
        "verify_couplings": False,
        "check_refs": False,
        "strict_couplings": False,
        "json": False,
        "outline": None,
        "skeleton": None,
        "slice": None,
        "context": None,
        "max_bytes": None,
        "graduate_adr": None,
        "why": "",
        "rule": "",
        "touches": None,
        "help": False,
    }
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in ("-h", "--help"):
            opts["help"] = True
            return opts
        if tok == "--root":
            if i + 1 >= len(argv):
                raise ValueError("--root requires a directory path")
            opts["root"] = Path(argv[i + 1])
            i += 2
            continue
        if tok == "--no-cache":
            opts["no_cache"] = True
            i += 1
            continue
        if tok == "--write-map":
            opts["write_map"] = True
            i += 1
            continue
        if tok == "--verify-couplings":
            opts["verify_couplings"] = True
            i += 1
            continue
        if tok == "--check-refs":
            opts["check_refs"] = True
            i += 1
            continue
        if tok == "--strict-couplings":
            opts["strict_couplings"] = True
            i += 1
            continue
        if tok == "--json":
            opts["json"] = True
            i += 1
            continue
        if tok in ("--slice", "--context", "--max-bytes"):
            if i + 1 >= len(argv):
                raise ValueError(f"{tok} requires a value")
            if tok == "--max-bytes":
                opts["max_bytes"] = int(argv[i + 1])
                if not 512 <= opts["max_bytes"] <= 65536:
                    raise ValueError("--max-bytes must be between 512 and 65536")
            else:
                opts[tok[2:]] = argv[i + 1]
            i += 2
            continue
        if tok == "--outline":
            if i + 1 >= len(argv):
                raise ValueError("--outline requires a file path")
            opts["outline"] = argv[i + 1]
            i += 2
            continue
        if tok == "--skeleton":
            sfiles: list[str] = []
            j = i + 1
            while j < len(argv) and not argv[j].startswith("-"):
                sfiles.append(argv[j])
                j += 1
            if not sfiles:
                raise ValueError("--skeleton requires at least one file path")
            opts["skeleton"] = sfiles
            i = j
            continue
        if tok == "--graduate-adr":
            if i + 1 >= len(argv):
                raise ValueError("--graduate-adr requires a title")
            opts["graduate_adr"] = argv[i + 1]
            i += 2
            continue
        if tok in ("--why", "--rule", "--touches"):
            if i + 1 >= len(argv):
                raise ValueError(f"{tok} requires a value")
            val = argv[i + 1]
            opts[tok[2:]] = [g.strip() for g in val.split(",") if g.strip()] if tok == "--touches" else val
            i += 2
            continue
        if tok == "--impact":
            if i + 1 >= len(argv):
                raise ValueError("--impact requires a symbol or file path")
            opts["impact"] = argv[i + 1]
            i += 2
            continue
        if tok == "--lock-check":
            groups: list[list[str]] = [[]]
            for item in argv[i + 1 :]:
                if item == "--":
                    groups.append([])
                else:
                    groups[-1].append(item)
            if len(groups) < 2:
                raise ValueError("--lock-check requires `--` separator: --lock-check <W1...> -- <W2...>")
            tail, last_clean, j = groups[-1], [], 0
            while j < len(tail):
                if tail[j] == "--root":
                    if j + 1 >= len(tail):
                        raise ValueError("--root requires a directory path")
                    opts["root"] = Path(tail[j + 1])
                    j += 2
                elif tail[j] == "--no-cache":
                    opts["no_cache"] = True
                    j += 1
                else:
                    last_clean.append(tail[j])
                    j += 1
            groups[-1] = last_clean
            if any(not g for g in groups):
                raise ValueError("--lock-check requires at least one file in each `--`-separated group")
            opts["lock_check"] = tuple(groups)
            return opts
        raise ValueError(f"Unknown argument: {tok}")
    return opts


def _usage() -> str:
    return (
        "Usage:\n"
        "  python scripts/repo_graph.py [--root <dir>] --context file[::symbol] [--max-bytes 4800]\n"
        "  python scripts/repo_graph.py [--root <dir>] --slice file::symbol|file::start-end [--max-bytes 3200]\n"
        "  python scripts/repo_graph.py [--root <dir>] --impact <symbol_or_file>\n"
        "  python scripts/repo_graph.py [--root <dir>] --lock-check <W1_files...> -- <W2_files...> [-- <W3_files...> ...]\n"
        "  python scripts/repo_graph.py [--root <dir>] --write-map\n"
        "  python scripts/repo_graph.py [--root <dir>] --verify-couplings   # run couplings.json asserts\n"
        "  python scripts/repo_graph.py [--root <dir>] --outline <file>     # read-only outline (> 400 lines)\n"
        "  python scripts/repo_graph.py [--root <dir>] --graduate-adr <title> [--why ...] [--rule ...] [--touches a,b]\n"
    )


def _log_metric(root: Path, **kwargs: Any) -> None:
    """Silently append telemetry to .blackbox/prism_metrics.db (zero stdout/stderr)."""
    try:
        script_dir = str(Path(__file__).resolve().parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import prism_gain  # type: ignore[import-not-found]

        prism_gain.log_event(root, **kwargs)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    try:
        opts = _parse_cli(sys.argv[1:] if argv is None else argv)
    except ValueError as exc:
        print(f"Error: {exc}\n{_usage()}", file=sys.stderr)
        return 2

    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if opts["context"] or opts["slice"]:
        if sum(bool(opts[k]) for k in ("context", "slice", "impact", "lock_check", "write_map",
                                        "outline", "verify_couplings", "graduate_adr")) != 1:
            print("Use one context or slice query at a time.", file=sys.stderr)
            return 2
        mode = "context" if opts["context"] else "slice"
        budget = opts["max_bytes"] or (4800 if mode == "context" else 3200)
        root = opts["root"].resolve()
        t0 = time.monotonic()
        output, rc = render_packet(root, opts[mode], mode == "context", budget, use_cache=not opts["no_cache"])
        print(output)
        if not rc:
            data = (output + "\n").encode()
            _log_metric(root, tool="context", mode=mode, emitted_bytes=len(data),
                        target=hashlib.sha256(data).hexdigest()[:24],
                        elapsed_ms=round((time.monotonic() - t0) * 1000))
        return rc

    aux = opts["verify_couplings"] or opts["outline"] or opts["skeleton"] or opts["graduate_adr"]
    if opts["help"] or not (opts["impact"] or opts["lock_check"] or opts["write_map"] or aux):
        print(_usage().rstrip())
        return 0 if opts["help"] else 2

    # Aux modes never build the AST graph and are not logged as tool="repo_graph".
    aux_rc = 0
    aux_root = Path(opts["root"]).resolve()
    aux_results: list[tuple[str, int]] = []
    if opts["outline"]:
        aux_results.append(render_outline(aux_root, opts["outline"]))
    if opts["skeleton"]:
        aux_results.append(
            render_skeleton(aux_root, opts["skeleton"], max_bytes=opts["max_bytes"] or 4800)
        )
    if opts["verify_couplings"]:
        aux_results.append(
            verify_couplings(
                aux_root,
                check_refs=bool(opts["check_refs"]),
                strict=bool(opts["strict_couplings"]),
            )
        )
    if opts["graduate_adr"]:
        aux_results.append(
            graduate_adr(
                aux_root,
                opts["graduate_adr"],
                why=opts["why"],
                rule=opts["rule"],
                touches=opts["touches"],
            )
        )
    for out, code in aux_results:
        print(_bounded(out, opts["max_bytes"]) if opts["max_bytes"] else out)
        aux_rc = max(aux_rc, code)
    if not (opts["impact"] or opts["lock_check"] or opts["write_map"]):
        return aux_rc

    t0 = time.monotonic()
    graph = RepoGraph(root=opts["root"], use_cache=not opts["no_cache"])
    graph.build()
    files_scanned = len(graph.files)
    corpus_bytes = graph.corpus_source_bytes()

    if opts["impact"]:
        if opts["json"]:
            out = json.dumps(graph.render_impact_json(opts["impact"]), indent=2)
        else:
            out = graph.render_impact(opts["impact"], compact=bool(opts["max_bytes"]))
            if opts["max_bytes"]:
                out = _bounded(out, opts["max_bytes"])
        print(out)
        elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        target_key, nb_bytes, meta = graph.impact_telemetry_meta(opts["impact"])
        _log_metric(
            graph.root,
            tool="repo_graph",
            mode="impact",
            target=target_key,
            emitted_bytes=len((out + "\n").encode("utf-8")),
            elapsed_ms=elapsed_ms,
            files_scanned=files_scanned,
            corpus_bytes=corpus_bytes,
            neighborhood_bytes=nb_bytes,
            meta_json=meta,
        )
    if opts["lock_check"]:
        groups = opts["lock_check"]
        out = graph.render_lock_check(*groups)
        print(out)
        elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        target_key, nb_bytes, meta = graph.lock_check_telemetry_meta(*groups)
        _log_metric(
            graph.root,
            tool="repo_graph",
            mode="lock-check",
            target=target_key,
            emitted_bytes=len((out + "\n").encode("utf-8")),
            elapsed_ms=elapsed_ms,
            files_scanned=files_scanned,
            corpus_bytes=corpus_bytes,
            neighborhood_bytes=nb_bytes,
            meta_json=meta,
        )
    if opts["write_map"]:
        out_path = graph.write_module_map()
        size = out_path.stat().st_size
        msg = f"WROTE {out_path.relative_to(graph.root).as_posix()} ({size} bytes)"
        print(msg)
        elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        _log_metric(
            graph.root,
            tool="repo_graph",
            mode="write-map",
            target=out_path.relative_to(graph.root).as_posix(),
            emitted_bytes=len((msg + "\n").encode("utf-8")),
            elapsed_ms=elapsed_ms,
            files_scanned=files_scanned,
            corpus_bytes=corpus_bytes,
            neighborhood_bytes=0,
            meta_json={"slice_cap_bytes": SLICE_CAP_BYTES, "credited_files": []},
        )
    return aux_rc


if __name__ == "__main__":
    raise SystemExit(main())
