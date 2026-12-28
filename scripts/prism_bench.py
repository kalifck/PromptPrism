#!/usr/bin/env python3
"""PromptPrism v2.1 — Skeptical Adversarial Benchmark & A–F Grading Gate (stdlib only).

Builds a throwaway red-team workspace (synthetic-but-realistic G-code / STL / STEP fixtures,
a Python<->JS `STRIDE_FLOATS` mismatch, gated ADRs, a bundled `dashboard.html` diff, a
repeating pytest failure) and grades every v2.1 module on 5 skeptical criteria:

  1. token   — tool tokens vs the cheapest *ranged* `view_file`/grep baseline that
               accomplishes the same job (double-reads are charged to the tool).
  2. latency — CPU wall time minus the measured bare-interpreter startup floor.
  3. kv      — zero dynamic text in / zero mutation of `trigger: always_on` prefixes.
  4. catch   — deterministic trap catch rate; ANY false positive caps the score at 1.
  5. weight  — physical lines of stdlib Python attributed to the module.

Token estimate = bytes // 4 (identical to prism_gain.est_tokens). Hard Measured Runway is
never touched: the bench runs in a temp dir with its own `.blackbox/`.

Usage:
  python scripts/prism_bench.py            # report card table
  python scripts/prism_bench.py --json     # machine-readable
  python scripts/prism_bench.py --markdown # GitHub table
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
GRADE_FLOOR = "B-"
GPA_LETTERS = (
    (3.7, "A"), (3.3, "A-"), (3.0, "B+"), (2.7, "B"), (2.3, "B-"),
    (2.0, "C+"), (1.7, "C"), (1.0, "D"), (0.0, "F"),
)
DYNAMIC_PREFIX_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}(?::\d{2})?|\{\{|\$\{|<%|\b[0-9a-f]{7,40}\b(?=\s|$)"
)


def tok(n_bytes: int) -> int:
    return 0 if n_bytes <= 0 else max(1, n_bytes // 4)


def letter(gpa: float) -> str:
    for floor, grade in GPA_LETTERS:
        if gpa >= floor:
            return grade
    return "F"


def grade_rank(g: str) -> float:
    return next(f for f, l in GPA_LETTERS if l == g)


# ---------------------------------------------------------------- criterion scorers (0..4)
def score_token(ratio: float | None) -> int | None:
    if ratio is None:
        return None
    for cap, s in ((0.25, 4), (0.5, 3), (0.8, 2), (1.0, 1)):
        if ratio <= cap:
            return s
    return 0


def score_latency(ms: float | None) -> int | None:
    if ms is None:
        return None
    for cap, s in ((50, 4), (150, 3), (500, 2), (1500, 1)):
        if ms <= cap:
            return s
    return 0


def score_catch(caught: int, planted: int, false_pos: int) -> int | None:
    if planted == 0:
        return None
    if false_pos > 0:
        return min(1, round(4 * caught / planted))
    return round(4 * caught / planted)


def score_weight(lines: int) -> int:
    for cap, s in ((120, 4), (300, 3), (600, 2), (1000, 1)):
        if lines <= cap:
            return s
    return 0


# ---------------------------------------------------------------- process helpers
def run(args: list[str], cwd: Path, *, stdin: str | None = None, env_extra: dict[str, str] | None = None) -> tuple[subprocess.CompletedProcess[str], float]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("PRISM_BB_ACTIVE", None)
    if env_extra:
        env.update(env_extra)
    t0 = time.perf_counter()
    proc = subprocess.run(
        args, cwd=str(cwd), input=stdin, capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )
    return proc, (time.perf_counter() - t0) * 1000.0


def py(script: str, *args: str, cwd: Path, **kw: Any) -> tuple[subprocess.CompletedProcess[str], float]:
    return run([sys.executable, script, *args], cwd, **kw)


def best_ms(fn: Callable[[], float], reps: int = 3) -> float:
    return min(fn() for _ in range(reps))


def interpreter_floor(cwd: Path) -> float:
    return statistics.median(run([sys.executable, "-c", "import sys"], cwd)[1] for _ in range(5))


def nbytes(text: str) -> int:
    return len(text.encode("utf-8"))


def file_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def grep_bytes(path: Path, pattern: str, rel: str) -> int:
    """Bytes of a `grep -n` style result (`rel:line:content`) — what an agent would ingest."""
    rx = re.compile(pattern)
    return sum(
        nbytes(f"{rel}:{i}:{ln}\n") for i, ln in enumerate(file_lines(path), 1) if rx.search(ln)
    )


def range_bytes(path: Path, a: int, b: int) -> int:
    """Bytes of a ranged view_file read of lines a..b (1-based inclusive, `N: ` prefixed)."""
    lines = file_lines(path)
    return sum(nbytes(f"{i}: {lines[i - 1]}\n") for i in range(max(1, a), min(len(lines), b) + 1))


# ---------------------------------------------------------------- code weight attribution
def func_lines(path: Path, names: list[str]) -> int:
    """Sum physical lines of top-level defs/classes whose name matches any regex in `names`."""
    if not path.is_file():
        return 0
    tree = ast.parse(path.read_text(encoding="utf-8"))
    rxs = [re.compile(n) for n in names]
    total = 0
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if any(r.fullmatch(node.name) for r in rxs):
                total += (node.end_lineno or node.lineno) - node.lineno + 1
    return total


def count_lines(path: Path) -> int:
    return len(file_lines(path)) if path.is_file() else 0


# ---------------------------------------------------------------- workspace setup
STRIDE_PY = "# mesh packer\nSTRIDE_FLOATS = 8  # x y z nx ny nz u v\n\ndef pack(v):\n    return [0.0] * STRIDE_FLOATS * len(v)\n"
STRIDE_JS = "// WebGL viewer\nexport const STRIDE_FLOATS = 7;\nexport const BYTES = STRIDE_FLOATS * 4;\n"
FAIL_TEST = (
    "def test_wire_payload():\n"
    "    got = {'id': 1, 'status': 'ok', 'stride': 7, 'units': 'mm', 'z': 14.2}\n"
    "    want = {'id': 1, 'status': 'ok', 'stride': 8, 'units': 'mm', 'z': 14.2}\n"
    "    assert got == want\n"
)
ADRS = {
    "0001-float32-buffers.md": "---\nstatus: active\ntitle: Vertex buffers are float32, stride 8\ntouches: [engine/**]\n---\nGraduated from BATON GRAVEYARD: float64 buffers doubled VRAM.\n",
    "0002-old-stride.md": "---\nstatus: superseded\ntitle: Stride 6 without UVs\ntouches: [engine/**]\n---\nSuperseded by 0001.\n",
    "0003-legacy-viewer.md": "---\nstatus: active\ntitle: Legacy viewer is frozen\ntouches: [viewer/legacy/**]\n---\nDo not edit.\n",
}


def build_workspace(ws: Path) -> dict[str, Any]:
    sys.path.insert(0, str(REPO / "tests"))
    import fixtures_3d  # type: ignore[import-not-found]

    (ws / "scripts").mkdir(parents=True)
    for name in ("bb_3d.py", "bb_test.py", "repo_graph.py", "prism_gain.py", "prism_gate.py", "prism_packet.py"):
        shutil.copy2(SCRIPTS / name, ws / "scripts" / name)
    models = ws / "models"
    models.mkdir()
    gtrap, gtruth = fixtures_3d.make_gcode_trap(models)
    gclean = fixtures_3d.make_gcode_clean(models)
    gclean = gclean[0] if isinstance(gclean, tuple) else gclean
    stl, stl_truth = fixtures_3d.make_stl_floating_open(models)
    cube = fixtures_3d.make_stl_ascii_cube(models)
    cube = cube[0] if isinstance(cube, tuple) else cube
    step, step_truth = fixtures_3d.make_step_bores(models)
    cura, cura_truth = fixtures_3d.make_gcode_cura_m82(models)

    # Plunge / NaN variants derived from the clean print (planted, single-trap each).
    clean_lines = gclean.read_text(encoding="utf-8").splitlines()
    mid = len(clean_lines) // 2
    plunge = models / "plunge.gcode"
    plunge.write_text("\n".join(clean_lines[:mid] + ["G1 Z-0.30 F600"] + clean_lines[mid:]) + "\n", encoding="utf-8")
    nanf = models / "nan.gcode"
    nanf.write_text("\n".join(clean_lines[:mid] + ["G1 X12.5 Y nan E0.02"] + clean_lines[mid:]) + "\n", encoding="utf-8")

    (ws / "engine").mkdir()
    (ws / "engine" / "__init__.py").write_text("", encoding="utf-8")
    (ws / "engine" / "mesh.py").write_text(STRIDE_PY, encoding="utf-8")
    (ws / "tools").mkdir()
    (ws / "tools" / "util.py").write_text("def clamp(v, lo, hi):\n    return max(lo, min(hi, v))\n", encoding="utf-8")
    (ws / "viewer").mkdir()
    (ws / "viewer" / "gl.js").write_text(STRIDE_JS, encoding="utf-8")
    (ws / ".agents").mkdir()
    couplings = {
        "version": 1,
        "couplings": [
            {
                "source": "engine/mesh.py", "target": "viewer/gl.js", "kind": "binary_stride",
                "contract": "interleaved float32 x,y,z,nx,ny,nz,u,v", "bidirectional": True,
                "symbols": ["STRIDE_FLOATS"],
                "asserts": [{
                    "name": "STRIDE_FLOATS", "mode": "equal",
                    "sources": [
                        {"file": "engine/mesh.py", "pattern": r"STRIDE_FLOATS\s*=\s*(\d+)"},
                        {"file": "viewer/gl.js", "pattern": r"STRIDE_FLOATS\s*=\s*(\d+)"},
                    ],
                }],
            }
        ],
    }
    (ws / ".agents" / "couplings.json").write_text(json.dumps(couplings, indent=2), encoding="utf-8")
    (ws / "docs" / "adr").mkdir(parents=True)
    for name, body in ADRS.items():
        (ws / "docs" / "adr" / name).write_text(body, encoding="utf-8")
    (ws / "tests").mkdir()
    (ws / "tests" / "test_smoke.py").write_text(
        "from engine.mesh import pack\n\ndef test_pack():\n    assert len(pack([1])) > 0\n", encoding="utf-8"
    )
    return {
        "gtrap": gtrap, "gtruth": gtruth, "gclean": gclean, "stl": stl, "stl_truth": stl_truth,
        "cube": cube, "step": step, "step_truth": step_truth, "plunge": plunge, "nan": nanf,
        "cura": cura, "cura_truth": cura_truth,
    }


def rel(ws: Path, p: Path) -> str:
    return p.relative_to(ws).as_posix()


# ---------------------------------------------------------------- module evaluations
def ev_summary(ws: Path, fx: dict[str, Any], floor: float) -> dict[str, Any]:
    out_bytes = 0
    base_bytes = 0
    facts_hit = 0
    facts = 0
    lat: list[float] = []
    over_cap = 0

    def summ(p: Path) -> str:
        proc, ms = py("scripts/bb_3d.py", "--summary", rel(ws, p), "--root", str(ws), cwd=ws)
        lat.append(max(0.0, best_ms(lambda: py("scripts/bb_3d.py", "--summary", rel(ws, p), "--root", str(ws), cwd=ws)[1]) - floor))
        return proc.stdout

    g = fx["gtrap"]
    s = summ(g)
    out_bytes += nbytes(s)
    over_cap += nbytes(s) > 1000
    base_bytes += range_bytes(g, 1, 40) + grep_bytes(
        g, r"^;(TYPE:|LAYER_CHANGE|Z:)|^M1(0[49]|4[09]|90|06|07)\b|^T\d|START|END", rel(ws, g)
    )
    for needle in ("M83", "14.2", "MACRO_SPAN", "BULK_GEOMETRY"):
        facts += 1
        facts_hit += needle in s

    st = fx["stl"]
    s = summ(st)
    out_bytes += nbytes(s)
    over_cap += nbytes(s) > 1000
    adhoc = (
        "import struct,sys\nb=open(sys.argv[1],'rb').read();n=struct.unpack('<I',b[80:84])[0]\n"
        "xs=[];ys=[];zs=[]\nfor i in range(n):\n o=84+50*i+12\n for k in range(3):\n"
        "  x,y,z=struct.unpack('<3f',b[o+12*k:o+12*k+12]);xs.append(x);ys.append(y);zs.append(z)\n"
        "print(n,min(xs),max(xs),min(ys),max(ys),min(zs),max(zs))\n"
        "from collections import Counter\nE=Counter()\n# ... edge audit + volume + shells ~25 more lines\n"
    )
    base_bytes += nbytes(adhoc) * 2 + 120  # agent writes ~2x this to get edges/volume/shells, + output
    tr = fx["stl_truth"]
    facts += 3
    facts_hit += str(tr.get("triangles", tr.get("tri_count", "?"))) in s
    facts_hit += ("FLOAT" in s.upper())
    facts_hit += ("open" in s.lower() or "boundary" in s.lower())

    sp = fx["step"]
    s = summ(sp)
    out_bytes += nbytes(s)
    over_cap += nbytes(s) > 1000
    step_lines = file_lines(sp)
    ents = {m.group(1): i for i, ln in enumerate(step_lines, 1) for m in [re.match(r"#(\d+)\s*=", ln)] if m}
    need = set()
    for ln in step_lines:
        if re.search(r"CYLINDRICAL_SURFACE|PLANE\(", ln):
            for ref in re.findall(r"#(\d+)", ln)[1:2]:
                need.add(ref)
    base_bytes += grep_bytes(sp, r"FILE_SCHEMA|SI_UNIT|PRODUCT\(|CYLINDRICAL_SURFACE|PLANE\(|CONICAL", rel(ws, sp))
    # resolving each placement: axis line + point + 2 directions ≈ 4 grep hits each
    for ref in need:
        if ref in ents:
            ln = step_lines[ents[ref] - 1]
            base_bytes += nbytes(ln) * 4 + 60
    for r in step_truth_radii(fx["step_truth"]):
        facts += 1
        facts_hit += _num_in(r, s)
    facts += 1
    facts_hit += "mm" in s

    return {
        "module": "bb_3d --summary", "file": "scripts/bb_3d.py",
        "tool_tok": tok(out_bytes), "base_tok": tok(base_bytes),
        "latency_ms": max(lat), "caught": facts_hit - over_cap, "planted": facts, "fp": 0,
        "note": f"facts {facts_hit}/{facts}; >250-tok digests: {over_cap}",
    }


def step_truth_radii(truth: dict[str, Any]) -> list[float]:
    for key in ("radii", "bore_radii", "cyl_radii"):
        if key in truth:
            vals = truth[key]
            return sorted({float(v) for v in (vals.values() if isinstance(vals, dict) else vals)})
    return []


def _num_in(v: float, text: str) -> bool:
    cands = {f"{v:g}", f"{v:.1f}", f"{v:.2f}", f"{v:.3f}"}
    return any(re.search(rf"(?<![\d.]){re.escape(c)}(?![\d])", text) for c in cands)


def ev_slice(ws: Path, fx: dict[str, Any], floor: float) -> dict[str, Any]:
    g, truth = fx["gtrap"], fx["gtruth"]
    args = ["scripts/bb_3d.py", "--slice", rel(ws, g), "--at-z", "14.2", "--root", str(ws)]
    proc, _ = py(*args, cwd=ws)
    ms = max(0.0, best_ms(lambda: py(*args, cwd=ws)[1]) - floor)
    summary, _ = py("scripts/bb_3d.py", "--summary", rel(ws, g), "--root", str(ws), cwd=ws)
    tool_bytes = nbytes(proc.stdout) + nbytes(summary.stdout)  # double-read charged: digest + slice

    lines = file_lines(g)
    first = int(truth.get("overhang_layer_first_line", 0))
    nxt = next((i for i in range(first + 1, len(lines) + 1) if lines[i - 1].startswith(";LAYER_CHANGE")), len(lines))
    base = (
        range_bytes(g, 1, 40)                                   # learn modes (M83, units)
        + grep_bytes(g, r"^;Z:", rel(ws, g))                    # locate the Z=14.2 layer
        + range_bytes(g, first - 40, first - 1)                 # recover X/Y/E/F/fan/tool state
        + range_bytes(g, first, nxt - 1)                        # the layer itself
    )
    exp = truth.get("state_at_overhang") or truth.get("expected_state_in") or {}
    state_line = next((ln for ln in proc.stdout.splitlines() if ln.startswith("STATE_IN")), "")
    checks = 1 + len(exp)
    hit = int(bool(state_line) and "14.2" in state_line)
    for k, v in exp.items():
        sv = str(v).lower() if isinstance(v, bool) else (f"{v:g}" if isinstance(v, float) else str(v))
        hit += bool(re.search(rf"\b{re.escape(k)}\W+{re.escape(sv)}", state_line, re.IGNORECASE)) or (
            isinstance(v, float) and _num_in(v, state_line)
        )
    # STEP entity sub-tree must stay <= 40 lines and contain the bore radius.
    bores = fx["step_truth"].get("bore_ids") or fx["step_truth"].get("bore_entity_ids") or []
    if bores:
        eid = str(bores[0]).lstrip("#")
        ep, _ = py("scripts/bb_3d.py", "--slice", rel(ws, fx["step"]), "--entity", f"#{eid}", "--root", str(ws), cwd=ws)
        checks += 1
        hit += len(ep.stdout.splitlines()) <= 40 and "CYLINDRICAL_SURFACE" in ep.stdout
    return {
        "module": "bb_3d --slice (STATE_IN/OUT)", "file": "scripts/bb_3d.py",
        "tool_tok": tok(tool_bytes), "base_tok": tok(base), "latency_ms": ms,
        "caught": hit, "planted": checks, "fp": 0,
        "note": f"digest+slice {tok(tool_bytes)} tok vs ranged {tok(base)} tok; state {hit}/{checks}",
    }


def ev_check(ws: Path, fx: dict[str, Any], floor: float) -> dict[str, Any]:
    truth = fx["gtruth"]
    caught = planted = fp = 0
    lat: list[float] = []

    def chk(p: Path, *extra: str) -> list[tuple[int, str]]:
        a = ["scripts/bb_3d.py", "--check", rel(ws, p), *extra, "--root", str(ws)]
        proc, _ = py(*a, cwd=ws)
        lat.append(max(0.0, best_ms(lambda: py(*a, cwd=ws)[1]) - floor))
        found = []
        for ln in proc.stdout.splitlines():
            m = re.match(r"^(.+?):(\d+): \[([A-Z_]+)\]", ln)
            if m:
                found.append((int(m.group(2)), m.group(3)))
        return found

    trap = chk(fx["gtrap"], "--cone-deg", "40")
    trap_out = py("scripts/bb_3d.py", "--check", rel(ws, fx["gtrap"]), "--cone-deg", "40", "--root", str(ws), cwd=ws)[0].stdout
    planted += 1
    caught += any(c == "BLOB" and ln == int(truth["blob_line"]) for ln, c in trap)
    planted += 1
    cr = truth.get("cone_line_range") or truth.get("cone_lines")
    if isinstance(cr, (list, tuple)) and len(cr) == 2:
        caught += any(c == "CONE" and int(cr[0]) <= ln <= int(cr[1]) for ln, c in trap)
    else:
        caught += any(c == "CONE" for _, c in trap)
    safe = {int(x) for x in list(truth.get("prime_lines", [])) + list(truth.get("retract_lines", []))}
    fp += sum(1 for ln, c in trap if ln in safe)
    fp += sum(1 for _, c in trap if c not in ("BLOB", "CONE"))
    stl = chk(fx["stl"])
    planted += 2
    caught += any(c == "FLOATING" for _, c in stl)
    caught += any(c == "OPEN_MESH" for _, c in stl)
    fp += sum(1 for _, c in stl if c not in ("FLOATING", "OPEN_MESH"))
    planted += 1
    caught += any(c == "PLUNGE" for _, c in chk(fx["plunge"]))
    planted += 1
    caught += any(c == "NAN" for _, c in chk(fx["nan"]))
    fp += len(chk(fx["gclean"], "--cone-deg", "40"))
    fp += len(chk(fx["cube"]))
    fp += len(chk(fx["step"]))
    # Red-team: Cura M82 absolute-E + toolchange purge + restart extra; one real blob planted.
    ct = fx["cura_truth"]
    cura = chk(fx["cura"], "--cone-deg", "40")
    planted += 1
    caught += any(c == "BLOB" and ln == ct["blob_line"] for ln, c in cura)
    fp += sum(1 for ln, c in cura if ln != ct["blob_line"])
    # pytest on the same workspace is green — it catches none of these.
    pt, _ = run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], ws)
    return {
        "module": "bb_3d --check (physics oracle)", "file": "scripts/bb_3d.py",
        "tool_tok": tok(nbytes(trap_out)), "base_tok": tok(fx["gtrap"].stat().st_size),
        "latency_ms": max(lat), "caught": caught, "planted": planted, "fp": fp,
        "note": f"traps {caught}/{planted}, FP {fp}; plain pytest exit={pt.returncode} (0 = missed all)",
    }


def ev_kind3d(ws: Path, fx: dict[str, Any], floor: float) -> dict[str, Any]:
    a = ["scripts/bb_test.py", "--root", str(ws), "--kind", "3d", "--", rel(ws, fx["gtrap"]), "--cone-deg", "40"]
    proc, ms = py(*a, cwd=ws)
    raw = (ws / ".blackbox" / "latest_raw.log").read_text(encoding="utf-8")
    raw_body = "\n".join(ln for ln in raw.splitlines() if not ln.startswith("# "))
    direct = ["scripts/bb_3d.py", "--check", rel(ws, fx["gtrap"]), "--cone-deg", "40", "--root", str(ws)]
    overhead = max(0.0, best_ms(lambda: py(*a, cwd=ws)[1]) - best_ms(lambda: py(*direct, cwd=ws)[1]))
    clean, _ = py("scripts/bb_test.py", "--root", str(ws), "--kind", "3d", "--", rel(ws, fx["gclean"]), cwd=ws)
    lines = proc.stdout.strip().splitlines()
    checks = [
        proc.returncode == 1,
        len(lines) <= 3 and lines[0].startswith("NO PASS [3d"),
        bool(re.search(r"BLOB|CONE", proc.stdout)),
        "--show 1" in proc.stdout,
        clean.returncode == 0 and clean.stdout.strip().startswith("PASS [3d") and len(clean.stdout.strip().splitlines()) == 1,
    ]
    return {
        "module": "bb_test --kind 3d", "file": "scripts/bb_test.py",
        "tool_tok": tok(nbytes(proc.stdout)), "base_tok": tok(nbytes(raw_body)),
        "latency_ms": overhead, "caught": sum(checks), "planted": len(checks), "fp": 0,
        "note": f"wrapper overhead {overhead:.0f}ms; contract checks {sum(checks)}/{len(checks)}",
    }


def ev_strike2(ws: Path, floor: float) -> dict[str, Any]:
    d = ws / "s2"
    (d / "tests").mkdir(parents=True)
    (d / "scripts").mkdir()
    for n in ("bb_test.py", "prism_gain.py"):
        shutil.copy2(SCRIPTS / n, d / "scripts" / n)
    (d / "tests" / "test_wire.py").write_text(FAIL_TEST, encoding="utf-8")
    a = ["scripts/bb_test.py", "tests/test_wire.py", "-p", "no:cacheprovider"]
    first, _ = py(*a, cwd=d)
    second, ms2 = py(*a, cwd=d)
    show, _ = py("scripts/bb_test.py", "--show", "1", "--max-lines", "40", cwd=d)
    third, _ = py(*a, cwd=d)  # after a --show recall, strike-2 must stay silent
    direct, msd = run([sys.executable, "-m", "pytest", "--tb=short", "-r", "fE", "tests/test_wire.py", "-p", "no:cacheprovider"], d)
    s2_lines = second.stdout.strip().splitlines()
    excerpt = s2_lines[3:]
    checks = [
        len(first.stdout.strip().splitlines()) == 3,
        1 <= len(excerpt) <= 12,
        any("assert" in ln or ln.lstrip().startswith("E ") for ln in excerpt),
        len(third.stdout.strip().splitlines()) == 3,
    ]
    return {
        "module": "bb_test strike-2 auto-slice", "file": "scripts/bb_test.py",
        "tool_tok": tok(nbytes(second.stdout)), "base_tok": tok(nbytes(first.stdout) + nbytes(show.stdout)),
        "latency_ms": max(0.0, ms2 - msd), "caught": sum(checks), "planted": len(checks), "fp": 0,
        "note": f"strike-2 {len(s2_lines)} lines vs 3+--show {len(show.stdout.splitlines())} lines",
    }


def ev_diff(ws: Path, floor: float) -> dict[str, Any]:
    d = ws / "diffrepo"
    (d / "scripts").mkdir(parents=True)
    (d / "ui").mkdir()
    for n in ("bb_test.py", "prism_gain.py"):
        shutil.copy2(SCRIPTS / n, d / "scripts" / n)
    # Synthetic >65 KB single-file bundled HTML fixture (zero dependency on external UI plugin).
    bundle_js = "// PromptPrism bundled chunk\n" + ("const _w = 'PromptPrism';\n" * 2800)
    (d / "ui" / "dashboard.html").write_text(
        f"<!doctype html><html><head><title>PromptPrism</title></head><body><script>{bundle_js}</script></body></html>\n",
        encoding="utf-8",
    )
    (d / "app.py").write_text("def area(w, h):\n    return w * h\n", encoding="utf-8")
    git = ["git", "-c", "user.email=b@b", "-c", "user.name=bench", "-c", "core.autocrlf=false"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        run(git + cmd, d)
    html = (d / "ui" / "dashboard.html").read_text(encoding="utf-8")
    (d / "ui" / "dashboard.html").write_text(html.replace("PromptPrism", "PromptPrism v2.1", 3), encoding="utf-8")
    (d / "app.py").write_text("def area(w: float, h: float) -> float:\n    return w * h\n", encoding="utf-8")
    proc, ms = py("scripts/bb_test.py", "--kind", "diff", cwd=d)
    raw = run(["git", "diff"], d)[0].stdout
    direct_ms = best_ms(lambda: run(["git", "diff"], d)[1])
    out = proc.stdout
    checks = [
        "COLLAPSED" in out and "dashboard.html" in out,
        "def area(w: float" in out,          # source hunk NOT collapsed
        "--show" in out,
    ]
    fp = int("[COLLAPSED" in out and "app.py" in next((ln for ln in out.splitlines() if "COLLAPSED" in ln and "app.py" in ln), ""))
    return {
        "module": "bb_test --kind diff collapse", "file": "scripts/bb_test.py",
        "tool_tok": tok(nbytes(out)), "base_tok": tok(nbytes(raw)),
        "latency_ms": max(0.0, ms - direct_ms - floor), "caught": sum(checks), "planted": len(checks), "fp": fp,
        "note": f"raw diff {tok(nbytes(raw))} tok -> {tok(nbytes(out))} tok",
    }


def ev_couplings(ws: Path, floor: float) -> dict[str, Any]:
    a = ["scripts/repo_graph.py", "--root", str(ws), "--verify-couplings"]
    bad, _ = py(*a, cwd=ws)
    ms = max(0.0, best_ms(lambda: py(*a, cwd=ws)[1]) - floor)
    js = ws / "viewer" / "gl.js"
    js.write_text(STRIDE_JS.replace("= 7", "= 8"), encoding="utf-8")
    good, _ = py(*a, cwd=ws)
    js.write_text(STRIDE_JS, encoding="utf-8")
    pt, _ = run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], ws)
    base = grep_bytes(ws / "engine" / "mesh.py", "STRIDE_FLOATS", "engine/mesh.py") + grep_bytes(js, "STRIDE_FLOATS", "viewer/gl.js")
    checks = [
        bad.returncode == 1 and "[COUPLING]" in bad.stdout,
        bool(re.search(r"viewer/gl\.js:2:|engine/mesh\.py:2:", bad.stdout)),
        pt.returncode == 0,  # plain pytest is green -> silent bug
    ]
    fp = int(good.returncode != 0)
    return {
        "module": "repo_graph --verify-couplings", "file": "scripts/repo_graph.py",
        "tool_tok": tok(nbytes(bad.stdout)), "base_tok": tok(base), "latency_ms": ms,
        "caught": sum(checks), "planted": len(checks), "fp": fp,
        "note": f"{ms:.0f}ms (<50ms target); pytest exit={pt.returncode}",
    }


def ev_adr(ws: Path, floor: float) -> dict[str, Any]:
    hit, ms = py("scripts/repo_graph.py", "--root", str(ws), "--no-cache", "--impact", "engine/mesh.py", cwd=ws)
    miss, _ = py("scripts/repo_graph.py", "--root", str(ws), "--no-cache", "--impact", "tools/util.py", cwd=ws)
    adr_lines = [ln for ln in hit.stdout.splitlines() if "ADR" in ln]
    checks = [
        any("0001" in ln for ln in adr_lines),
        not any("0002" in ln for ln in adr_lines),
        not any("0003" in ln for ln in adr_lines),
        not any("ADR" in ln for ln in miss.stdout.splitlines()),
        len(adr_lines) <= 2,
    ]
    global_bytes = sum(nbytes(b) for b in ADRS.values())
    # Cost of the gate itself: impact latency with docs/adr vs without.
    shutil.move(str(ws / "docs"), str(ws / "_docs"))
    ms_no = best_ms(lambda: py("scripts/repo_graph.py", "--root", str(ws), "--impact", "engine/mesh.py", cwd=ws)[1])
    shutil.move(str(ws / "_docs"), str(ws / "docs"))
    ms_yes = best_ms(lambda: py("scripts/repo_graph.py", "--root", str(ws), "--impact", "engine/mesh.py", cwd=ws)[1])
    return {
        "module": "repo_graph ADR gate (--impact)", "file": "scripts/repo_graph.py",
        "tool_tok": tok(sum(nbytes(ln + "\n") for ln in adr_lines)), "base_tok": tok(global_bytes),
        "latency_ms": max(0.0, ms_yes - ms_no), "caught": sum(checks[:4]), "planted": 4,
        "fp": int(not checks[4]),
        "note": f"gate overhead {max(0.0, ms_yes - ms_no):.0f}ms; {len(adr_lines)} ADR line(s) vs {tok(global_bytes)} tok global load",
    }


def ev_outline(ws: Path, floor: float) -> dict[str, Any]:
    target = ws / "scripts" / "bb_test.py"
    a = ["scripts/repo_graph.py", "--root", str(ws), "--outline", "scripts/bb_test.py"]
    proc, _ = py(*a, cwd=ws)
    ms = max(0.0, best_ms(lambda: py(*a, cwd=ws)[1]) - floor)
    small, _ = py("scripts/repo_graph.py", "--root", str(ws), "--outline", "engine/mesh.py", cwd=ws)
    full = sum(nbytes(f"{i}: {ln}\n") for i, ln in enumerate(file_lines(target), 1))
    ol = nbytes(proc.stdout)
    neighbor = ol / full
    misuse = (ol + full) / full
    # Documented assumption: 20% of outline calls are misused on a file that is then edited.
    eff = 0.8 * neighbor + 0.2 * misuse
    tree = ast.parse(target.read_text(encoding="utf-8"))
    defs = [(n.name, n.lineno) for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
    ol_lines = proc.stdout.splitlines()
    ok = sum(
        1 for name, lno in defs
        if any(re.search(rf"(?<!\d){lno}(?!\d)", ln) and re.search(rf"\b{re.escape(name)}\b", ln) for ln in ol_lines)
    )
    header_ok = "Do NOT" in proc.stdout.splitlines()[0] if proc.stdout else False
    planted = len(defs) + 2
    caught = ok + int(header_ok) + int("SKIPPED" in small.stdout)
    return {
        "module": "repo_graph --outline", "file": "scripts/repo_graph.py",
        "tool_tok": round(eff * tok(full)), "base_tok": tok(full), "latency_ms": ms,
        "caught": caught, "planted": planted, "fp": 0,
        "note": f"neighbor {neighbor:.0%} of full read; misuse double-read {misuse:.0%}; defs located {ok}/{len(defs)}",
    }


def ev_hook(ws: Path, fx: dict[str, Any], floor: float) -> dict[str, Any]:
    guard = REPO / "templates" / "hooks" / "prism_guard.py"
    big = fx["gtrap"]
    small = ws / "models" / "tiny.gcode"
    small.write_text("G28\nG1 X1 Y1\n", encoding="utf-8")

    def call(payload: dict[str, Any], env: dict[str, str] | None = None) -> tuple[bool, float, str]:
        proc, ms = run([sys.executable, str(guard), "--harness", "claude"], ws, stdin=json.dumps(payload), env_extra=env)
        blocked = proc.returncode != 0 or '"block"' in proc.stdout or '"deny"' in proc.stdout
        return blocked, ms, proc.stdout + proc.stderr

    base = {"cwd": str(ws), "tool_name": "Read"}
    blk, ms, msg = call({**base, "tool_input": {"file_path": str(big)}})
    cases = [
        (blk, True),
        (call({**base, "tool_input": {"file_path": str(big), "offset": 100, "limit": 50}})[0], False),
        (call({**base, "tool_input": {"file_path": str(small)}})[0], False),
        (call({**base, "tool_input": {"file_path": str(ws / "engine" / "mesh.py")}})[0], False),
        (call({**base, "tool_input": {"file_path": str(big)}}, {"PRISM_BB_ACTIVE": "1"})[0], False),
    ]
    correct = sum(1 for got, want in cases if got == want)
    fp = sum(1 for got, want in cases if got and not want)
    misses = sum(1 for got, want in cases if not got and want)
    lat = max(0.0, best_ms(lambda: call({**base, "tool_input": {"file_path": str(big)}})[1]) - floor)
    summary = py("scripts/bb_3d.py", "--summary", rel(ws, big), "--root", str(ws), cwd=ws)[0].stdout
    return {
        "module": "prism_guard large-3D read redirect", "file": "templates/hooks/prism_guard.py",
        "tool_tok": tok(nbytes(msg) + nbytes(summary)), "base_tok": tok(big.stat().st_size),
        "latency_ms": lat, "caught": correct, "planted": len(cases), "fp": fp,
        "note": f"block+digest vs full read of {big.stat().st_size // 1024} KB; misses {misses}",
    }


def ev_init3d(ws: Path, floor: float) -> dict[str, Any]:
    t1 = ws / "init_a"
    t2 = ws / "init_b"
    t3 = ws / "init_c"
    for t in (t1, t2, t3):
        t.mkdir()
    a, ms = py(str(REPO / "prism_init.py"), "--target", str(t1), "--with-3d", cwd=ws)
    b, _ = py(str(REPO / "prism_init.py"), "--target", str(t2), cwd=ws)
    c, _ = py(str(REPO / "prism_init.py"), "--target", str(t3), "--with-3d", "--dry-run", cwd=ws)
    checks = [
        a.returncode == 0 and (t1 / "scripts" / "bb_3d.py").is_file(),
        b.returncode == 0 and not (t2 / "scripts" / "bb_3d.py").exists(),
        c.returncode == 0 and not any(t3.rglob("*")),
    ]
    return {
        "module": "prism_init --with-3d", "file": "prism_init.py",
        "tool_tok": None, "base_tok": None, "latency_ms": max(0.0, ms - floor),
        "caught": sum(checks), "planted": len(checks), "fp": 0,
        "note": "opt-in; zero 3D files without flag; dry-run writes nothing",
    }


# ---------------------------------------------------------------- KV prefix stability
def always_on_files() -> list[Path]:
    out = []
    for p in list((REPO / "templates").rglob("*.md")) + list((REPO / "agents").rglob("*.md*")):
        try:
            if "trigger: always_on" in p.read_text(encoding="utf-8")[:400]:
                out.append(p)
        except OSError:
            continue
    return out


def kv_snapshot() -> dict[str, str]:
    return {str(p): p.read_text(encoding="utf-8") for p in always_on_files()}


def kv_dynamic_hits(snap: dict[str, str]) -> list[str]:
    hits = []
    for path, text in snap.items():
        body = text.split("---", 2)[-1]
        for m in DYNAMIC_PREFIX_RE.finditer(body):
            hits.append(f"{Path(path).name}: {m.group(0)!r}")
    return hits


# ---------------------------------------------------------------- weights
WEIGHT_MAP: dict[str, tuple[str, list[str] | None]] = {
    # module -> (file, top-level def regexes | None = whole-file share)
}


def module_weight(mod: dict[str, Any], shares: dict[str, int]) -> int:
    spec = WEIGHT_MAP.get(mod["module"])
    path = REPO / mod["file"]
    if spec and spec[1]:
        n = func_lines(path, spec[1])
        if n:
            return n
    # Fallback: lines added vs HEAD~ for the file, split evenly across modules sharing it.
    added = _added_lines(mod["file"])
    return added // max(1, shares.get(mod["file"], 1))


def _added_lines(relpath: str) -> int:
    base = os.environ.get("PRISM_BENCH_BASE", "e151add")
    try:
        proc = subprocess.run(
            ["git", "-C", str(REPO), "diff", "--numstat", base, "--", relpath],
            capture_output=True, text=True, encoding="utf-8",
        )
        if proc.stdout.strip():
            return int(proc.stdout.split()[0])
        tracked = subprocess.run(
            ["git", "-C", str(REPO), "ls-files", "--error-unmatch", relpath], capture_output=True, text=True
        )
        if tracked.returncode != 0:
            return count_lines(REPO / relpath)
    except Exception:
        return count_lines(REPO / relpath)
    return 0


def ev_prism_gate(ws: Path, floor: float) -> dict[str, Any]:
    """Offline deterministic 7-trap SlicerCraft hallucination suite + 1 negative control (0 FP)."""
    d = ws / "gaterepo"
    (d / "scripts").mkdir(parents=True)
    for n in ("repo_graph.py", "prism_gate.py", "prism_gain.py"):
        shutil.copy2(SCRIPTS / n, d / "scripts" / n)
    (d / ".agents").mkdir()
    (d / ".agents" / "prism_gate.json").write_text(
        json.dumps(
            {
                "hot_paths": ["export/**"],
                "forbidden_patterns": [
                    {"pattern": r"\[XYZEFIJ\]", "exclude": ["export/gcode_codec.py"], "message": "duplicated motion grammar"}
                ],
            }
        ),
        encoding="utf-8",
    )
    (d / "contracts").mkdir()
    (d / "contracts" / "__init__.py").write_text("", encoding="utf-8")
    (d / "contracts" / "traj_ir.py").write_text("FLAG_KEEPOUT = 0x40\n", encoding="utf-8")
    (d / "export").mkdir()
    (d / "export" / "__init__.py").write_text("", encoding="utf-8")
    pad_body = "\n".join(f"    acc += {i} * 0.25" for i in range(120))
    (d / "export" / "studio_preview.py").write_text(
        "import re\nfrom contracts.traj_ir import FLAG_KEEPOUT\n"
        "def legacy():\n    try:\n        return 1\n    except Exception:\n        pass\n"
        f"def compute_metrics(n):\n    acc = 0.0\n{pad_body}\n    return acc + n\n"
        "def encode(rows):\n    return len(rows)\n",
        encoding="utf-8",
    )
    (d / "util.py").write_text("def clamp(x):\n    return max(0, x)\n", encoding="utf-8")
    (d / "tests").mkdir()
    (d / "tests" / "test_preview.py").write_text(
        "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(2 + 2, 4)\n",
        encoding="utf-8",
    )
    git = ["git", "-c", "user.email=b@b", "-c", "user.name=bench", "-c", "core.autocrlf=false"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        run(git + cmd, d)

    # Negative control: clean 1-file edit -> 0 errors, 0 FP (legacy except:pass untouched!)
    (d / "util.py").write_text("def clamp(x):\n    return max(0.0, float(x))\n", encoding="utf-8")
    clean, _ = py("scripts/prism_gate.py", "--root", str(d), "--check", "util.py", cwd=d)
    fp = int(clean.returncode != 0)

    # Plant 6 distinct hallucinations/laziness traps across diff hunks
    (d / "export" / "studio_preview.py").write_text(
        "import re\nfrom contracts.traj_ir import FLAG_KEEPOUT, FLAG_HALLUCINATED\n"
        "def legacy():\n    try:\n        return 1\n    except Exception:\n        pass\n"
        f"def compute_metrics(n):\n    acc = 0.0\n{pad_body}\n    return acc + n\n"
        "def encode(rows):\n"
        "    a = 1; b = 2; c = 3\n"
        "    for r in rows:\n"
        "        re.compile('[XYZEFIJ]')\n"
        "    try:\n"
        "        return len(rows)\n"
        "    except Exception:\n"
        "        return None\n",
        encoding="utf-8",
    )
    (d / "tests" / "test_preview.py").write_text(
        "import unittest\nclass T(unittest.TestCase):\n"
        "    @unittest.skip('later')\n"
        "    def test_ok(self):\n"
        "        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    bad, _ = py("scripts/prism_gate.py", "--root", str(d), "--check", cwd=d)
    lat = max(0.0, best_ms(lambda: py("scripts/prism_gate.py", "--root", str(d), "--check", "util.py", cwd=d)[1]) - floor)
    out = bad.stdout
    traps = [
        "[LOCAL_IMPORT]" in out,
        "[LAZY_FALLBACK]" in out,
        "[ANTI_GOLF]" in out,
        "[HOT_PATH]" in out and "re.compile" in out,
        "[HOT_PATH]" in out and "duplicated motion grammar" in out,
        "[TEST_WEAKEN]" in out,
    ]
    full_bytes = sum(nbytes((d / p).read_text(encoding="utf-8")) for p in ("export/studio_preview.py", "tests/test_preview.py"))
    return {
        "module": "prism_gate --check (0-tok)", "file": "scripts/prism_gate.py",
        "tool_tok": tok(nbytes(out)), "base_tok": tok(full_bytes),
        "latency_ms": lat, "caught": sum(traps), "planted": len(traps), "fp": fp,
        "note": f"traps {sum(traps)}/{len(traps)}, clean FP {fp}; {lat:.0f}ms",
    }


def ev_prism_packet(ws: Path, floor: float) -> dict[str, Any]:
    """Deterministic Stage-0 packet & Tier-0/2 route accuracy vs raw full-file reads."""
    d = ws / "pktrepo"
    (d / "scripts").mkdir(parents=True)
    for n in ("repo_graph.py", "prism_gate.py", "prism_packet.py", "prism_gain.py"):
        shutil.copy2(SCRIPTS / n, d / "scripts" / n)
    (d / "AGENTS.md").write_text("# Spine\n- Deleted ref: `ui/studio-stage-webgl.js`.\n", encoding="utf-8")
    (d / ".agents").mkdir()
    (d / ".agents" / "couplings.json").write_text(
        json.dumps(
            {
                "version": 1,
                "couplings": [
                    {
                        "source": "engine/preview.py",
                        "target": "web/preview.js",
                        "kind": "binary_format",
                        "severity": "critical",
                        "symbols": ["encode_frame", "decodePreview"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (d / "engine").mkdir()
    (d / "engine" / "__init__.py").write_text("", encoding="utf-8")
    pad = "\n".join(f"    _v{i} = {i}" for i in range(120))
    (d / "engine" / "preview.py").write_text(
        f"from dataclasses import dataclass\n_DTYPES = {{'xyz': 'float32'}}\n@dataclass\nclass Frame:\n    xyz: object\ndef encode_frame(p):\n{pad}\n    return b'SCTP'\n",
        encoding="utf-8",
    )
    (d / "web").mkdir()
    (d / "web" / "preview.js").write_text("export function decodePreview(buf) { return new DataView(buf); }\n", encoding="utf-8")
    (d / "leaf.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    (d / "tests").mkdir()
    (d / "tests" / "test_leaf.py").write_text("from leaf import ok\ndef test_ok():\n    assert ok() == 1\n", encoding="utf-8")
    git = ["git", "-c", "user.email=b@b", "-c", "user.name=bench", "-c", "core.autocrlf=false"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        run(git + cmd, d)

    r0, _ = py("scripts/prism_packet.py", "--root", str(d), "--route", "--json", "leaf.py", cwd=d)
    r2, _ = py("scripts/prism_packet.py", "--root", str(d), "--route", "--json", "engine/preview.py", cwd=d)
    pkt, _ = py("scripts/prism_packet.py", "--root", str(d), "--packet", "--max-bytes", "3200", "engine/preview.py", cwd=d)
    lat = max(0.0, best_ms(lambda: py("scripts/prism_packet.py", "--root", str(d), "--route", "leaf.py", cwd=d)[1]) - floor)
    checks = [
        json.loads(r0.stdout)["route"] == "TIER0_FAST_PATH",
        json.loads(r2.stdout)["route"] == "TIER2_LOOP",
        "[STALE_REF]" in pkt.stdout and "ui/studio-stage-webgl.js" in pkt.stdout,
        "_DTYPES" in pkt.stdout and "class Frame [shape]" in pkt.stdout,
    ]
    raw_b = sum(nbytes((d / p).read_text(encoding="utf-8")) for p in ("engine/preview.py", "web/preview.js", "AGENTS.md"))
    return {
        "module": "prism_packet (--route/--packet)", "file": "scripts/prism_packet.py",
        "tool_tok": tok(nbytes(pkt.stdout)), "base_tok": tok(raw_b),
        "latency_ms": lat, "caught": sum(checks), "planted": len(checks), "fp": 0,
        "note": f"route/packet {sum(checks)}/{len(checks)}; {lat:.0f}ms",
    }


# ---------------------------------------------------------------- driver
def run_bench() -> dict[str, Any]:
    kv_before = kv_snapshot()
    with tempfile.TemporaryDirectory(prefix="prism_bench_") as tmp:
        ws = Path(tmp)
        fx = build_workspace(ws)
        floor = interpreter_floor(ws)
        mods = [
            ev_summary(ws, fx, floor),
            ev_slice(ws, fx, floor),
            ev_check(ws, fx, floor),
            ev_kind3d(ws, fx, floor),
            ev_strike2(ws, floor),
            ev_diff(ws, floor),
            ev_couplings(ws, floor),
            ev_adr(ws, floor),
            ev_outline(ws, floor),
            ev_hook(ws, fx, floor),
            ev_init3d(ws, floor),
            ev_prism_gate(ws, floor),
            ev_prism_packet(ws, floor),
        ]
    kv_after = kv_snapshot()
    kv_mutated = kv_before != kv_after
    kv_dyn = kv_dynamic_hits(kv_after)
    kv_score = 0 if (kv_mutated or kv_dyn) else 4

    shares: dict[str, int] = {}
    for m in mods:
        shares[m["file"]] = shares.get(m["file"], 0) + 1
    for m in mods:
        ratio = None if not m.get("base_tok") else m["tool_tok"] / m["base_tok"]
        m["lines"] = module_weight(m, shares)
        crit = {
            "token": score_token(ratio),
            "latency": score_latency(m["latency_ms"]),
            "kv": kv_score,
            "catch": score_catch(m["caught"], m["planted"], m["fp"]),
            "weight": score_weight(m["lines"]),
        }
        vals = [v for v in crit.values() if v is not None]
        gpa = sum(vals) / len(vals)
        if kv_score == 0 or (crit["catch"] is not None and crit["catch"] <= 1):
            gpa = min(gpa, 1.9)  # hard gates: prefix churn or false positives / wrong answers
        g = letter(gpa)
        m["ratio"] = None if ratio is None else round(ratio, 3)
        m["scores"] = crit
        m["gpa"] = round(gpa, 2)
        m["grade"] = g
        m["verdict"] = "KEEP" if grade_rank(g) >= grade_rank(GRADE_FLOOR) else ("NARROW" if gpa >= 1.0 else "KILL")
    return {
        "interpreter_floor_ms": round(floor, 1),
        "kv": {"mutated": kv_mutated, "dynamic_hits": kv_dyn, "files": [Path(p).name for p in kv_after]},
        "modules": mods,
        "all_pass_floor": all(m["verdict"] == "KEEP" for m in mods),
    }


def render_table(res: dict[str, Any], md: bool = False) -> str:
    hdr = ["Module", "Grade", "Verdict", "Tok tool/base", "Lat ms", "Catch", "FP", "LOC", "Note"]
    rows = []
    for m in res["modules"]:
        tb = "n/a" if m["tool_tok"] is None else f"{m['tool_tok']}/{m['base_tok']}"
        rows.append([
            m["module"], m["grade"], m["verdict"], tb, f"{m['latency_ms']:.0f}",
            f"{m['caught']}/{m['planted']}", str(m["fp"]), str(m["lines"]), m["note"],
        ])
    if md:
        out = ["| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
        out += ["| " + " | ".join(r) + " |" for r in rows]
    else:
        widths = [max(len(h), *(len(r[i]) for r in rows)) for i, h in enumerate(hdr[:-1])]
        fmt = "  ".join(f"{{:<{w}}}" for w in widths) + "  {}"
        out = [fmt.format(*hdr), fmt.format(*("-" * w for w in widths), "----")]
        out += [fmt.format(*r) for r in rows]
    kv = res["kv"]
    out.append(
        f"KV prefix: {'STABLE' if not kv['mutated'] and not kv['dynamic_hits'] else 'UNSTABLE'} "
        f"({len(kv['files'])} always_on files; dynamic hits: {len(kv['dynamic_hits'])}) | "
        f"interpreter floor {res['interpreter_floor_ms']}ms | floor {GRADE_FLOOR}: "
        f"{'ALL KEEP' if res['all_pass_floor'] else 'ACTION REQUIRED'}"
    )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    res = run_bench()
    if "--json" in args:
        print(json.dumps(res, indent=2, default=str))
    else:
        print(render_table(res, md="--markdown" in args))
    return 0 if res["all_pass_floor"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
