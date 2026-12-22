"""Self-tests for scripts/bb_3d.py (G-code/STL/STEP oracle) against tests/fixtures_3d.py truth."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
BB_3D = REPO_ROOT / "scripts" / "bb_3d.py"
for _p in (str(REPO_ROOT / "scripts"), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bb_3d  # noqa: E402
import bb_test  # noqa: E402  (read-only: wire-format regexes)
import fixtures_3d as fx  # noqa: E402


def _run(root: Path, *args: str, metrics: bool = False) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if metrics:
        env.pop("PRISM_METRICS", None)
    else:
        env["PRISM_METRICS"] = "0"
    return subprocess.run([sys.executable, str(BB_3D), "--root", str(root), *args],
                          capture_output=True, text=True, encoding="utf-8", env=env)


def _state(text: str, tag: str) -> dict:
    line = next(ln for ln in text.splitlines() if ln.startswith(tag + " "))
    return json.loads(line[len(tag) + 1:])


def _codes(diags: list[dict]) -> list[str]:
    return [d["code"] for d in diags]


def _all_fixtures(d: Path) -> list[Path]:
    return [fx.make_gcode_trap(d)[0], fx.make_gcode_clean(d)[0], fx.make_stl_floating_open(d)[0],
            fx.make_stl_ascii_cube(d)[0], fx.make_step_bores(d)[0]]


def test_summary_byte_cap_all_formats(tmp_path: Path) -> None:
    for p in _all_fixtures(tmp_path):
        text = bb_3d.render_summary(p)
        assert 0 < len(text.encode("utf-8")) <= 1000, (p.name, len(text))
        cli = _run(tmp_path, "--summary", str(p))
        assert cli.returncode == 0, cli.stderr
        assert len(cli.stdout.rstrip("\n").encode("utf-8")) <= 1000
        assert "Next: python scripts/bb_3d.py" in text


def test_gcode_summary_landmarks(tmp_path: Path) -> None:
    p, truth = fx.make_gcode_trap(tmp_path)
    d = bb_3d.summarize(p)
    assert d["generator"].startswith("PrusaSlicer 2.7.1")
    assert d["modes"] == ["G90", "M83"] and d["lines"] == truth["total_lines"] >= 3000
    assert d["layers"] == truth["layers"] and not d["planar"]
    assert d["overhang"] == [[truth["overhang_layer_z"], 2.0]]
    assert d["nonplanar_first_line"] == truth["cone_line"]
    assert d["end_span"][0] == truth["end_gcode_line"]
    assert d["temps"]["hotend"]["first"] == 215 and d["temps"]["bed"]["first"] == 60
    assert abs(d["types"]["Solid infill"]["flow"] - fx.FLOW) < 1e-3
    text = bb_3d.render_summary(p)
    for needle in ("[MACRO_SPAN: direct splice safe]", "[BULK_GEOMETRY: use stream script / generator]",
                   "NON-PLANAR", "--at-z 14.6"):
        assert needle in text
    assert bb_3d.summarize(fx.make_gcode_clean(tmp_path)[0])["planar"]


def test_slice_state_in_matches_truth_at_z_14_2(tmp_path: Path) -> None:
    p, truth = fx.make_gcode_trap(tmp_path)
    out = bb_3d.slice_gcode(p, at_z=14.2, max_lines=500)
    got, want = _state(out, "STATE_IN"), truth["expected_state_z14_2"]
    for k, v in want.items():
        assert (abs(got[k] - v) < 1e-6) if isinstance(v, float) else got[k] == v, (k, got[k], v)
    first = next(ln for ln in out.splitlines() if ln[:1].isdigit())
    assert first == f"{truth['overhang_layer_first_line']}| ;LAYER_CHANGE"
    assert "truncated" not in out and _state(out, "STATE_OUT")["Z"] == 14.2
    assert bb_3d.slice_gcode(p, layer=71, max_lines=500) == out
    assert bb_3d.slice_gcode(p, at_z=14.21, max_lines=500) == out  # nearest layer


def test_slice_lines_raw_and_truncation(tmp_path: Path) -> None:
    p, truth = fx.make_gcode_trap(tmp_path)
    raw = p.read_text().splitlines()
    b = truth["blob_line"]
    out = bb_3d.slice_gcode(p, lines=f"{b - 2}:{b + 2}")
    body = [ln for ln in out.splitlines() if ln[:1].isdigit()]
    assert body == [f"{i}| {raw[i - 1]}" for i in range(b - 2, b + 3)]
    assert _state(out, "STATE_OUT")["E"] - _state(out, "STATE_IN")["E"] > 0.6
    cut = _run(tmp_path, "--slice", str(p), "--lines", "1:400", "--max-lines", "10")
    assert cut.returncode == 0 and "truncated 390 lines" in cut.stdout
    assert len(cut.stdout.splitlines()) == 14


def test_step_summary_and_entity_subtree(tmp_path: Path) -> None:
    p, truth = fx.make_step_bores(tmp_path)
    d = bb_3d.summarize(p)
    assert (d["schema"], d["units"], d["products"]) == (truth["schema"], truth["units"], [truth["product"]])
    bores = d["cylinders"]["3.0"]
    assert [c["id"] for c in bores] == truth["bore_ids"]
    assert [c["center"] for c in bores] == truth["bore_centers"]
    assert [c["id"] for c in d["cylinders"]["6.5"]] == [truth["boss_id"]]
    assert d["plane_z"] == truth["plane_z"] and d["cones"] == 1 and d["breps"] == 1
    sub = bb_3d.slice_step_entity(p, f"#{truth['bore_ids'][0]}")
    assert len(sub.splitlines()) <= 40 and "3.)" in sub and "CARTESIAN_POINT('',(10.0,10.0,0.0))" in sub
    big = _run(tmp_path, "--slice", str(p), "--entity", str(truth["shell_id"]))
    assert big.returncode == 0 and len(big.stdout.splitlines()) <= 40
    assert "CLOSED_SHELL" in big.stdout.splitlines()[0]  # multi-line entity collapsed
    assert _run(tmp_path, "--slice", str(p), "--entity", "#9999").returncode == 2


def test_check_trap_blob_cone_and_no_false_positives(tmp_path: Path) -> None:
    p, truth = fx.make_gcode_trap(tmp_path)
    plain = bb_3d.check_file(p)
    assert [(d["code"], d["line"]) for d in plain] == [("BLOB", truth["blob_line"])]
    coned = bb_3d.check_file(p, cone_deg=40)
    assert ("CONE", truth["cone_line"]) in [(d["code"], d["line"]) for d in coned]
    assert _codes(coned).count("CONE") == 1
    quiet = set(truth["prime_lines"]) | set(truth["retract_lines"]) | set(truth["g92_lines"])
    assert not quiet & {d["line"] for d in coned}


def test_check_clean_gcode_exit_zero_exact_last_line(tmp_path: Path) -> None:
    p, _ = fx.make_gcode_clean(tmp_path)
    res = _run(tmp_path, "--check", str(p), "--cone-deg", "40")
    assert res.returncode == 0, res.stdout
    assert res.stdout.splitlines()[-1] == "0 errors (1 files checked)"


def test_stl_floating_open_and_clean_cube(tmp_path: Path) -> None:
    p, truth = fx.make_stl_floating_open(tmp_path)
    d = bb_3d.summarize(p)
    assert d["triangles"] == truth["triangles"] and d["bbox"] == truth["bbox"]
    assert d["boundary_edges"] == truth["boundary_edges"] and d["hole_loops"] == truth["hole_loops"]
    assert d["seating"] == "FLOATING" and d["shells"] == 1
    diags = bb_3d.check_file(p)
    assert _codes(diags) == ["FLOATING", "OPEN_MESH"]
    assert all(x["line"] == 0 and "facet=" in x["msg"] for x in diags)
    assert "boundary_edges=3" in diags[1]["msg"]
    cube, ct = fx.make_stl_ascii_cube(tmp_path)
    c = bb_3d.summarize(cube)
    assert c["watertight"] and c["seating"] == "SEATED" and c["triangles"] == ct["triangles"]
    assert abs(c["volume"] - ct["volume"]) < 1e-6 and abs(c["area"] - ct["area"]) < 1e-6
    assert bb_3d.check_file(cube) == []
    sunk = fx.write_binary_stl(tmp_path / "sunk.stl", fx._box_tris(0, 0, -1, 5, 5, 4))
    assert _codes(bb_3d.check_file(sunk)) == ["SUNKEN"]


def test_nan_injection_all_formats(tmp_path: Path) -> None:
    g = tmp_path / "nan.gcode"
    g.write_text("G90\nM83\n;LAYER_CHANGE\n;Z:0.2\nG1 Z0.2\nG1 X10 Y10 E0.4\nG1 Xnan Y20 E0.3\n")
    assert [(d["code"], d["line"]) for d in bb_3d.check_file(g)] == [("NAN", 7)]
    b = tmp_path / "nan.stl"
    tris = fx._box_tris(0, 0, 0, 1, 1, 1)
    fx.write_binary_stl(b, tris)
    data = bytearray(b.read_bytes())
    struct.pack_into("<f", data, 84 + 50 * 4 + 12, math.nan)
    b.write_bytes(bytes(data))
    nan = [d for d in bb_3d.check_file(b) if d["code"] == "NAN"]
    assert len(nan) == 1 and nan[0]["line"] == 0 and "facet=4" in nan[0]["msg"]
    a, _ = fx.make_stl_ascii_cube(tmp_path)
    lines = a.read_text().splitlines()
    lines[3] = "      vertex nan 0 0"
    a.write_text("\n".join(lines) + "\n")
    assert ("NAN", 2) in [(d["code"], d["line"]) for d in bb_3d.check_file(a)]
    s, _ = fx.make_step_bores(tmp_path)
    s.write_text(s.read_text().replace("(10.0,10.0,0.0)", "(NAN,10.0,0.0)", 1))
    assert _codes(bb_3d.check_file(s)) == ["NAN"]


def test_crlf_parity(tmp_path: Path) -> None:
    p, truth = fx.make_gcode_trap(tmp_path)
    q = tmp_path / "trap_crlf.gcode"
    q.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    strip = lambda ds: [(d["code"], d["line"], d["msg"]) for d in ds]  # noqa: E731
    assert strip(bb_3d.check_file(q, cone_deg=40)) == strip(bb_3d.check_file(p, cone_deg=40))
    sp, sq = bb_3d.slice_gcode(p, at_z=14.2), bb_3d.slice_gcode(q, at_z=14.2)
    assert sp == sq and "\r" not in sq


def test_plunge_and_modal_normalization(tmp_path: Path) -> None:
    g = tmp_path / "modal.gcode"
    g.write_text(
        "G21\nG90\nM82\nT1\nM106 S128\n;TYPE:Skirt\nG92 E0\nG1 X10 Y10 Z0.2 E1 F1200 (inline)\n"
        "G91\nG1 X5 E1.5\nG90\nG10\nG11\nG20\nG1 X1 Y1 F60\nG21\nG1 Z-0.1 E1.4\nG92 E0\n")
    st = bb_3d.GState()
    src = g.read_text().splitlines()
    for raw in src[:10]:
        st.feed(raw)
    snap = st.snapshot()
    assert (snap["X"], snap["Y"], snap["E"], snap["tool"], snap["fan"], snap["type"]) == (15, 10, 1.5, 1, 128, "Skirt")
    for raw in src[10:15]:
        st.feed(raw)
    assert abs(st.X - 25.4) < 1e-9 and abs(st.F - 1524) < 1e-9 and st.inch
    diags = bb_3d.check_file(g)
    assert [(d["code"], d["line"]) for d in diags] == [("PLUNGE", 17)]


def test_diag_wire_matches_bb_test_parser(tmp_path: Path) -> None:
    p, truth = fx.make_gcode_trap(tmp_path)
    stl, _ = fx.make_stl_floating_open(tmp_path)
    sub = tmp_path / "dir with space"
    sub.mkdir()
    spaced = sub / "t.gcode"
    spaced.write_bytes(p.read_bytes())
    res = subprocess.run([sys.executable, str(BB_3D), "--check", "t.gcode", "../floating_open.stl",
                          "--cone-deg", "40"], cwd=sub, capture_output=True, text=True,
                         env={**os.environ, "PRISM_METRICS": "0"})
    assert res.returncode == 1
    rows = res.stdout.splitlines()
    assert rows[-1] == "4 errors (2 files checked)"
    for row in rows[:-1]:
        m = bb_test.RE_DIAG_COLON.match(row)
        assert m and bb_test._looks_like_path(m.group("file")), row
        assert not m.group("msg").lower().startswith("note:")
    parsed = bb_test.parse_generic_diagnostics(res.stdout, 1)
    assert parsed["failed_count"] == 4
    assert {(f["file"], f["line"]) for f in parsed["failures"]} >= {("t.gcode", truth["blob_line"]),
                                                                    ("t.gcode", truth["cone_line"])}
    rel_space = subprocess.run([sys.executable, str(BB_3D), "--check", "dir with space/t.gcode"],
                               cwd=tmp_path, capture_output=True, text=True,
                               env={**os.environ, "PRISM_METRICS": "0"})
    assert rel_space.stdout.startswith(f"./dir with space/t.gcode:{truth['blob_line']}: [BLOB]")


def test_cli_exit_codes_and_telemetry(tmp_path: Path) -> None:
    p, _ = fx.make_gcode_trap(tmp_path)
    assert _run(tmp_path, "--check", str(p)).returncode == 1
    assert _run(tmp_path, "--slice", str(p)).returncode == 2  # no selector
    assert _run(tmp_path, "--summary", str(tmp_path / "missing.gcode")).returncode == 2
    assert _run(tmp_path, "--bogus").returncode == 2
    (tmp_path / "x.txt").write_text("hello")
    assert _run(tmp_path, "--summary", str(tmp_path / "x.txt")).returncode == 2
    js = _run(tmp_path, "--check", str(p), "--json")
    assert js.returncode == 1 and json.loads(js.stdout)["errors"] == 1
    assert not (tmp_path / ".blackbox").exists()
    res = _run(tmp_path, "--summary", str(p), metrics=True)
    conn = sqlite3.connect(str(tmp_path / ".blackbox" / "prism_metrics.db"))
    try:
        rows = conn.execute("SELECT tool, kind, emitted_bytes, exit_code FROM events").fetchall()
    finally:
        conn.close()
    assert rows == [("bb_3d", "3d", len(res.stdout.encode("utf-8")), 0)]


def test_latency_recorded(tmp_path: Path) -> None:
    trap, _ = fx.make_gcode_trap(tmp_path)
    timings = {}
    jobs = {
        "summary_gcode": lambda: bb_3d.render_summary(trap),
        "slice_z14.2": lambda: bb_3d.slice_gcode(trap, at_z=14.2),
        "check_cone40": lambda: bb_3d.check_file(trap, cone_deg=40),
        "summary_stl": lambda: bb_3d.render_summary(fx.make_stl_floating_open(tmp_path)[0]),
        "summary_step": lambda: bb_3d.render_summary(fx.make_step_bores(tmp_path)[0]),
    }
    for name, fn in jobs.items():
        t0 = time.perf_counter()
        fn()
        timings[name] = round((time.perf_counter() - t0) * 1000, 1)
    print("bb_3d latency ms:", timings)
    assert all(v < 1000 for v in timings.values()), timings


def test_cura_m82_toolchange_purge_not_flagged_but_real_blob_caught(tmp_path: Path) -> None:
    """Red-team regression: a mid-print toolchange purge (T1/G92 E0/G1 E12) was a BLOB FP."""
    p, truth = fx.make_gcode_cura_m82(tmp_path)
    diags = bb_3d.check_file(p, cone_deg=40)
    lines = {d["line"] for d in diags}
    assert [d["code"] for d in diags] == ["BLOB"], diags
    assert lines == {truth["blob_line"]}
    assert not lines & set(truth["purge_lines"] + truth["restart_lines"])


def test_open_mesh_audit_scales_linearly(tmp_path: Path) -> None:
    """Red-team regression: hole-loop union-find lacked path compression -> O(n^2) (>60 s @100k)."""
    tris = [((i * 0.5, 0.0, 0.0), ((i + 1) * 0.5, 0.0, 0.0), (i * 0.5, 0.5, 0.0)) for i in range(20_000)]
    p = fx.write_binary_stl(tmp_path / "strip.stl", tris)
    t0 = time.perf_counter()
    codes = _codes(bb_3d.check_file(p))
    elapsed = time.perf_counter() - t0
    assert "OPEN_MESH" in codes
    assert elapsed < 2.0, f"open-mesh audit took {elapsed:.2f}s for 20k facets"


def test_g2_g3_arcs_length_state_and_no_false_blobs(tmp_path: Path) -> None:
    """OrcaSlicer/Bambu/PrusaSlicer G2/G3 arcs (full-circle, 270-deg major, R-form, helical)."""
    r = 10.0
    flow = 0.04
    lines = [
        "; generated by OrcaSlicer 2.1.0",
        "G90", "M83", "G21",
        ";LAYER_CHANGE", ";Z:0.2", ";TYPE:Outer wall",
        "G0 X20 Y10 Z0.2 F6000",
        # Full-circle CW arc returning to exact start XY (chord = 0, arc = 2*pi*10 = 62.83 mm)
        f"G2 X20 Y10 I-10 J0 E{2 * math.pi * r * flow:.5f} F1800",
        # Full-circle CCW arc with omitted X/Y (modal position unchanged)
        f"G3 I-10 J0 E{2 * math.pi * r * flow:.5f}",
        # 270-degree CW major arc from (20,10) to (10,20) around (10,10): chord=14.14, arc=47.12
        f"G2 X10 Y20 I-10 J0 E{1.5 * math.pi * r * flow:.5f}",
        # R-form semicircle from (10,20) to (10,0) (radius 10, arc = 31.42)
        f"G3 X10 Y0 R10 E{math.pi * r * flow:.5f}",
        # Helical Z ramp arc
        f"G3 X20 Y10 Z0.4 I0 J10 E{math.hypot(0.5 * math.pi * r, 0.2) * flow:.5f}",
        # Planted real flow spike on an arc (15x median flow) -> MUST be caught as BLOB
        f"G2 X10 Y0 I-10 J0 E{0.5 * math.pi * r * flow * 15:.5f}",
        "; END_GCODE",
    ]
    p = tmp_path / "arcs.gcode"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    diags = bb_3d.check_file(p)
    assert [(d["code"], d["line"]) for d in diags] == [("BLOB", len(lines) - 1)], diags

    # Verify STATE_IN / STATE_OUT latches exact X, Y, Z, E across G2/G3
    sl = bb_3d.slice_gcode(p, lines="11:13")
    sin, sout = _state(sl, "STATE_IN"), _state(sl, "STATE_OUT")
    assert (sin["X"], sin["Y"], sin["Z"]) == (20.0, 10.0, 0.2)
    assert (sout["X"], sout["Y"], sout["Z"]) == (20.0, 10.0, 0.4)
    assert sout["E"] > sin["E"] + 2.0


def test_pre_layer0_prime_strip_and_bed_edge_wipes_exempt(tmp_path: Path) -> None:
    """Stock OrcaSlicer/PrusaSlicer/Bambu start macros with ;TYPE:Custom & negative X/Y wipes (no T0)."""
    lines = [
        "; generated by BambuStudio 1.9.0",
        "G90", "M83",
        ";TYPE:Custom",
        "G0 X-3.0 Y-2.0 Z0.28 F6000",
        "G1 E8.0 F200",               # pure-E start purge without T0/T1
        "G1 X60.0 Y-2.0 E14.0 F800",  # thick prime strip at negative Y
        "G1 X60.0 Y-1.5 E1.0 F800",
        ";LAYER_CHANGE", ";Z:0.2", ";TYPE:Outer wall",
        "G0 X20 Y20 Z0.2 F6000",
        "G1 X40 Y20 E0.8 F1800",
        "G1 X40 Y40 E0.8",
        "G1 X20 Y40 E0.8",
        "G1 X20 Y20 E0.8",
        "G1 E0.9 F300",               # real planted BLOB inside print body
        "G1 X30 Y20 E0.4",
        "; END_GCODE",
    ]
    p = tmp_path / "bambu_prime.gcode"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    diags = bb_3d.check_file(p)
    blob_ln = lines.index("G1 E0.9 F300") + 1
    assert [(d["code"], d["line"]) for d in diags] == [("BLOB", blob_ln)], diags

    # Comment-free Cartesian with leading negative-bed-edge prime strip -> also exempt
    cf = tmp_path / "comment_free_prime.gcode"
    cf_lines = [
        "G90", "M83",
        "G0 X-3.0 Y-2.0 Z0.3 F6000",
        "G1 E6.0 F200",
        "G1 X50.0 Y-2.0 E12.0 F800",
        "G0 X20 Y20 Z0.2 F6000",
        *[f"G1 X{20 + (i % 2) * 20} Y{20 + i} E0.8 F1800" for i in range(1, 25)],
    ]
    cf.write_text("\n".join(cf_lines) + "\n", encoding="utf-8")
    assert bb_3d.check_file(cf) == []


def test_comment_free_parametric_fullcontrol_zbands_and_percentiles(tmp_path: Path) -> None:
    """FullControl / custom non-planar comment-free G-code: kinematic Z-bands + raw dE/dL percentiles."""
    lines = ["G90", "M83", "G21", "G0 X10 Y0 Z0.2 F6000"]
    # Origin-centered continuous non-planar helix (X, Y in -10..10, Z rising smoothly 0.2..10.2)
    steps = 400
    for i in range(1, steps + 1):
        ang = i * 0.25
        x = 10.0 * math.cos(ang)
        y = 10.0 * math.sin(ang)
        z = 0.2 + 10.0 * (i / steps)
        # Variable extrusion width: flow oscillates cleanly between 0.025 and 0.055
        flow = 0.04 + 0.015 * math.sin(i * 0.2)
        seg = math.hypot(2.5, 10.0 / steps)
        lines.append(f"G1 X{x:.3f} Y{y:.3f} Z{z:.3f} E{seg * flow:.5f} F1500")
    p = tmp_path / "fullcontrol_helix.gcode"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")

    d = bb_3d.summarize(p)
    assert not d["planar"]
    assert not d["has_types"]
    assert d["z_index"] == "z-bands"
    assert 5 <= d["layers"] <= 26  # coalesced into kinematic Z-bands, not 400 fake layers
    fp = d["flow_percentiles"]
    assert fp is not None and fp["p10"] < fp["p50"] < fp["p90"]
    # Origin-centered part must NOT have negative X/Y trimmed as bed-edge prime
    assert d["bbox"][0][0] < -9.0 and d["bbox"][0][1] > 9.0

    summary = bb_3d.render_summary(p)
    assert len(summary.encode("utf-8")) <= 1000
    assert "z-bands" in summary and "flow(no ;TYPE:)" in summary and "p10/p50/p90=" in summary

    # --slice --at-z returns multi-line kinematic Z-band around Z=5.2 with exact STATE_IN/OUT
    sl = bb_3d.slice_gcode(p, at_z=5.2)
    body = [ln for ln in sl.splitlines() if ln[:1].isdigit()]
    assert len(body) >= 10
    sin, sout = _state(sl, "STATE_IN"), _state(sl, "STATE_OUT")
    assert 4.4 <= sin["Z"] <= 5.6 and sout["Z"] > sin["Z"]
    assert bb_3d.check_file(p) == []
