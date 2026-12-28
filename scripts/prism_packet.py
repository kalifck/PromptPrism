#!/usr/bin/env python3
"""PromptPrism v3 — Deterministic Router, Stage-0 Packet Compiler & Callsite Extractor (stdlib only).

Modes:
  --route [files...] [--phase pre|post] [--json]      Deterministic Tier 0 / 1 / 2 Trigger Matrix.
  --packet <targets...> [--max-bytes 12000]           Body-blind, data-shape-aware Stage-0 packet.
  --callsites <targets...> [--max-lines 20]           Bounded caller:line call-site grep lines.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
from typing import Any

SCRIPT_DIR = str(Path(__file__).resolve().parent)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
import prism_gate  # type: ignore[import-not-found]
import repo_graph  # type: ignore[import-not-found]

SAFETY_RE = re.compile(r"(?:^|/)(?:safety[^/]*|ai_sandbox|verify_export_safety)\.(?:py|js|mjs|ts)$", re.IGNORECASE)
LAW_RE = re.compile(r"\b(?:DO NOT|MUST|NEVER)\b")
BACKTICK_PATH_RE = re.compile(r"`([A-Za-z0-9_./{},-]+\.(?:py|js|mjs|cjs|ts|tsx|json|html|rs|c|cpp|h))`")
HITL_BLOCK_RE = re.compile(r"<!--\s*@HITL_OVERRIDE:START\s*-->(.*?)<!--\s*@HITL_OVERRIDE:END\s*-->", re.DOTALL)


def _is_prod_source(rel: str) -> bool:
    return Path(rel).suffix.lower() in repo_graph.SOURCE_EXTS and not prism_gate._is_test_file(rel)


def compute_route(
    root: Path,
    *,
    files: list[str] | None = None,
    phase: str = "pre",
) -> dict[str, Any]:
    """Evaluate the deterministic Fast-Path vs. Watchdog Trigger Matrix."""
    root = root.resolve()
    cfg = prism_gate.load_gate_config(root)
    policy = str(cfg.get("loop_policy") or "solo_opt_in")
    hot_globs = [str(g) for g in (cfg.get("hot_paths") or [])]
    crit_globs = [str(g) for g in (cfg.get("critical_files") or [])]

    changes: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    if files:
        targets = [repo_graph._norm_rel(f, root) for f in files if f.strip()]
        if phase == "post":
            changes, warnings = prism_gate.collect_changes(root, files=targets)
    else:
        changes, warnings = prism_gate.collect_changes(root)
        targets = sorted(changes.keys())

    prod_targets = [t for t in targets if _is_prod_source(t)]
    exts = {Path(t).suffix.lower() for t in prod_targets}
    has_py = any(e in (".py", ".pyi") for e in exts)
    has_other = any(e not in (".py", ".pyi") for e in exts)

    graph = repo_graph.RepoGraph(root=root, use_cache=True)
    graph.build()

    tier = 0
    reasons: list[str] = []
    gravity: list[dict[str, Any]] = []

    if len(prod_targets) >= 6:
        tier = max(tier, 2)
        reasons.append(f"{len(prod_targets)} prod files (>=6)")
    elif len(prod_targets) >= 3:
        tier = max(tier, 1)
        reasons.append(f"{len(prod_targets)} prod files (3-5)")
    if has_py and has_other:
        tier = max(tier, 2)
        reasons.append("cross-language change")

    for rel in prod_targets:
        imp = graph.render_impact_json(rel)
        loc = imp["loc_by_file"].get(rel, 0)
        is_py = rel.endswith((".py", ".pyi"))
        soft = int(cfg["soft_py_loc"] if is_py else cfg["soft_js_loc"])
        hard = int(cfg["hard_py_loc"] if is_py else cfg["hard_js_loc"])
        delta = 0
        if rel in changes:
            head_src = prism_gate._head_text(root, changes[rel].get("old_path"), changes[rel].get("base_ref"))
            delta = loc - len((head_src or "").encode().splitlines())
            if changes[rel].get("untracked"):
                tier = max(tier, 1)
                reasons.append(f"new prod module {rel}")
        gravity.append({"file": rel, "loc": loc, "soft": soft, "hard": hard, "delta": delta, "fan_in": imp["fan_in"]})

        if SAFETY_RE.search(rel) or any(repo_graph._glob_match(rel, g) for g in crit_globs):
            tier = max(tier, 2)
            reasons.append(f"critical/safety file {rel}")
        elif any(repo_graph._glob_match(rel, g) for g in hot_globs):
            tier = max(tier, 1)
            reasons.append(f"hot-path file {rel}")

        if imp["fan_in"] >= 5:
            tier = max(tier, 2)
            reasons.append(f"high chokepoint {rel} (fan_in={imp['fan_in']})")
        elif imp["fan_in"] >= 3:
            tier = max(tier, 1)
            reasons.append(f"chokepoint {rel} (fan_in={imp['fan_in']})")

        for c in imp["couplings"]:
            sev = c.get("severity", "medium")
            if sev == "critical":
                tier = max(tier, 2)
                reasons.append(f"critical coupling {c['source']}<->{c['target']} [{c['kind']}]")
            else:
                tier = max(tier, 1)
                reasons.append(f"{sev} coupling {c['source']}<->{c['target']} [{c['kind']}]")

        if is_py and len(imp["test_oracles_2hop"]) == 0 and imp["fan_in"] > 0:
            tier = max(tier, 1)
            reasons.append(f"0 test oracles for {rel}")

        if phase == "post":
            if loc > hard and delta > int(cfg["monolith_hard_delta"]):
                tier = max(tier, 2)
                reasons.append(f"monolith {rel} grew +{delta} LOC")
            elif (loc > soft and delta > int(cfg["monolith_warn_delta"])) or delta > 80:
                tier = max(tier, 1)
                reasons.append(f"gravity delta {rel} +{delta} LOC (loc={loc})")

    route_name = ("TIER0_FAST_PATH", "TIER1_WATCHDOG", "TIER2_LOOP")[tier]
    subagents = (0, 1, 2)[tier]
    dedup_reasons = list(dict.fromkeys(reasons))[:8]
    return {
        "route": route_name,
        "tier": tier,
        "subagents_cap": subagents,
        "loop_policy": policy,
        "phase": phase,
        "targets": prod_targets,
        "reasons": dedup_reasons,
        "gravity": gravity,
        "warnings": warnings,
    }


def _expand_brace_paths(spec: str) -> list[str]:
    m = re.search(r"\{([^{}]+)\}", spec)
    if not m:
        return [spec]
    pre, post = spec[: m.start()], spec[m.end() :]
    return [f"{pre}{part.strip()}{post}" for part in m.group(1).split(",") if part.strip()]


def _stale_doc_refs(root: Path, agents_text: str) -> list[str]:
    stale: list[str] = []
    seen: set[str] = set()
    for m in BACKTICK_PATH_RE.finditer(agents_text):
        raw = m.group(1).strip()
        for cand in _expand_brace_paths(raw):
            cand = cand.removeprefix("./")
            if cand in seen or "/" not in cand:
                continue
            seen.add(cand)
            if not (root / cand).exists() and not any(ch in cand for ch in ("*", "<", ">")):
                stale.append(cand)
    return stale[:8]


def _agents_digest(text: str) -> str:
    """Put every hard law first, so cutting the file for size can never drop one silently."""
    laws = [ln.strip() for ln in text.splitlines() if LAW_RE.search(ln)]
    rest = "\n".join(ln for ln in text.splitlines() if ln.strip() and not LAW_RE.search(ln))
    return repo_graph._bounded("\n".join(laws), 3600) + "\n\n" + repo_graph._bounded(rest, 900)


def render_packet(root: Path, targets: list[str], *, max_bytes: int = 12_000) -> tuple[str, int]:
    """Compile a deterministic, body-blind, data-shape-aware Stage-0 Watchdog packet."""
    root = root.resolve()
    if not targets:
        return "PACKET ERROR: pass at least one target file or symbol", 2
    graph = repo_graph.RepoGraph(root=root, use_cache=True)
    graph.build()
    resolved_files: list[str] = []
    for t in targets:
        matched, _ = graph.resolve_query(t)
        for m in matched:
            if m not in resolved_files:
                resolved_files.append(m)
    if not resolved_files:
        return f"PACKET ERROR: no matching source files for {targets}", 2

    route = compute_route(root, files=resolved_files, phase="pre")
    cfg = prism_gate.load_gate_config(root)
    sections: list[str] = [
        f"# STAGE-0 PACKET ({route['route']} | policy={route['loop_policy']} | subagents<={route['subagents_cap']})",
        f"Reasons: {', '.join(route['reasons']) or 'fast-path'}",
        "Gravity:",
        *[f"  - {g['file']}: {g['loc']} LOC (soft={g['soft']}, hard={g['hard']}, fan_in={g['fan_in']})" for g in route["gravity"]],
    ]

    # Active @HITL_OVERRIDE directives from BATON.md
    baton = root / ".blackbox" / "BATON.md"
    if baton.is_file():
        btxt = baton.read_text(encoding="utf-8", errors="replace")
        overrides = [m.group(1).strip() for m in HITL_BLOCK_RE.finditer(btxt) if m.group(1).strip()]
        if overrides:
            sections.append("## @HITL_OVERRIDE\n" + "\n".join(overrides[:2])[:600])

    # Founder DNA + AGENTS invariants + stale-ref detection
    dna = root / ".agents" / "founder_dna.md"
    if dna.is_file():
        sections.append("## Founder DNA\n" + repo_graph._bounded(dna.read_text(encoding="utf-8", errors="replace").strip(), 900))
    agents = root / "AGENTS.md"
    if agents.is_file():
        atxt = agents.read_text(encoding="utf-8", errors="replace")
        stale = _stale_doc_refs(root, atxt)
        if stale:
            sections.append("## [STALE_REF] Missing paths cited in AGENTS.md\n" + "\n".join(f"  - {s}" for s in stale))
        sections.append("## AGENTS.md (laws first)\n" + _agents_digest(atxt))

    # Couplings + ADRs + 1-hop neighborhood
    couplings = graph.matching_couplings(set(resolved_files))
    if couplings:
        c_lines = [f"  - {c['source']} <-> {c['target']} [{c['kind']}|{c.get('severity','medium')}] {c.get('contract','')}" for c in couplings[:8]]
        sections.append("## Matching Couplings\n" + "\n".join(c_lines))
    if (root / ".agents" / "couplings.json").is_file():
        c_out, c_rc = repo_graph.verify_couplings(root, check_refs=True)
        sections.append(f"## Couplings Check (rc={c_rc})\n" + repo_graph._bounded(c_out, 600))
    adrs = repo_graph._active_adr_lines(root, resolved_files)
    if adrs:
        sections.append("## Active ADRs\n" + "\n".join(adrs))

    callers = sorted({c for f in resolved_files for c in graph.imported_by.get(f, set())} - set(resolved_files))
    deps = sorted({d for f in resolved_files for d in graph.imports_map.get(f, set())} - set(resolved_files))
    sections.append(f"## 1-Hop Neighborhood\nCallers ({len(callers)}): {', '.join(callers[:12]) or '-'}\nDeps ({len(deps)}): {', '.join(deps[:12]) or '-'}")

    # Data-Shape Skeleton (use repo-configured skeleton_cmd if present, else repo_graph.render_skeleton)
    used = sum(len(s.encode("utf-8")) for s in sections) + 256
    skel_budget = max(1200, max_bytes - used)
    skel_cmd = str(cfg.get("skeleton_cmd") or "").strip()
    if skel_cmd:
        proc = subprocess.run(shlex.split(skel_cmd, posix=(sys.platform != "win32")), cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", shell=False)
        if proc.returncode == 0 and proc.stdout.strip():
            sections.append("## Repo Contract Stubs\n" + repo_graph._bounded(proc.stdout.strip(), skel_budget // 2))
            skel_budget = max(1000, skel_budget // 2)
    skel_out, _ = repo_graph.render_skeleton(root, resolved_files, max_bytes=skel_budget)
    sections.append("## Target Data-Shape Skeletons\n" + skel_out)

    return repo_graph._bounded("\n\n".join(sections), max_bytes), 0


def render_callsites(root: Path, targets: list[str], *, max_lines: int = 20) -> tuple[str, int]:
    """Emit bounded `caller:line: <expr>` call-site lines for Tier-2 diff-falsifier grounding."""
    root = root.resolve()
    graph = repo_graph.RepoGraph(root=root, use_cache=True)
    graph.build()
    target_files: list[str] = []
    sym_names: set[str] = set()
    for t in targets:
        matched, sym_f = graph.resolve_query(t)
        for f in matched:
            if f not in target_files:
                target_files.append(f)
            if sym_f:
                sym_names.add(sym_f)
            else:
                for s in graph.files.get(f, {}).get("symbols", []):
                    if s.get("public", True) and len(s.get("name", "")) >= 3:
                        sym_names.add(s["name"])
    if not target_files or not sym_names:
        return "CALLSITES: (none)", 0

    callers = sorted({c for f in target_files for c in graph.imported_by.get(f, set())} - set(target_files))
    if not callers:
        return f"CALLSITES ({', '.join(target_files)}): 0 1-hop callers", 0

    pat = re.compile(r"\b(" + "|".join(re.escape(s) for s in sorted(sym_names)[:40]) + r")\s*\(")
    hits: list[str] = [f"# CALLSITES for {', '.join(target_files)} (1-hop callers: {len(callers)})"]
    for c_rel in callers:
        fp = root / c_rel
        if not fp.is_file():
            continue
        for i, line in enumerate(fp.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            s = line.strip()
            if not s or s.startswith(("#", "//", "/*", "*")):
                continue
            if pat.search(s):
                hits.append(f"{c_rel}:{i}: {s[:140]}")
                if len(hits) - 1 >= max_lines:
                    return "\n".join(hits), 0
    if len(hits) == 1:
        hits.append("(no direct call expressions matched in 1-hop callers)")
    return "\n".join(hits), 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="prism_packet.py", description="PromptPrism v3 router, Stage-0 packet & callsites.")
    p.add_argument("--root", default=".", help="Repository root directory.")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--route", action="store_true", help="Compute deterministic Tier 0 / 1 / 2 route.")
    mode.add_argument("--packet", action="store_true", help="Compile deterministic Stage-0 Watchdog packet.")
    mode.add_argument("--callsites", action="store_true", help="Extract bounded caller:line call-site lines.")
    p.add_argument("--phase", choices=("pre", "post"), default="pre", help="Routing phase (default: pre).")
    p.add_argument("--max-bytes", type=int, default=12_000, help="UTF-8 byte cap for --packet (default: 12000).")
    p.add_argument("--max-lines", type=int, default=20, help="Max callsite lines for --callsites (default: 20).")
    p.add_argument("--json", action="store_true", help="Emit JSON output (for --route).")
    p.add_argument("targets", nargs="*", help="Target files or symbols.")
    return p


def main(argv: list[str] | None = None) -> int:
    reconf = getattr(sys.stdout, "reconfigure", None)
    if callable(reconf):
        reconf(encoding="utf-8", newline="\n")
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    if args.route:
        res = compute_route(root, files=args.targets or None, phase=args.phase)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            line = f"ROUTE: {res['route']} | subagents<={res['subagents_cap']} | policy={res['loop_policy']} | reasons={res['reasons']}"
            print("\n".join([line, *res["warnings"]]))
        return 0
    if args.packet:
        out, rc = render_packet(root, args.targets, max_bytes=max(1024, min(65536, args.max_bytes)))
        print(out)
        return rc
    out, rc = render_callsites(root, args.targets, max_lines=max(1, args.max_lines))
    print(out)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
