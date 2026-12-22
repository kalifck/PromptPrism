#!/usr/bin/env python3
"""bb_3d: token-lean physics/geometry oracle for G-code, STL and STEP (stdlib only).

Modes (all accept --root <telemetry dir> and --json):
  --summary FILE                      Tier-1 digest, text output <= 1000 bytes.
  --slice FILE --at-z Z|--layer N|--lines A:B   G-code span framed by STATE_IN/STATE_OUT
                                      modal state (layer N is 1-based).
  --slice FILE --entity '#ID'         STEP reference sub-tree (<= 40 lines).
  --check FILE... [--cone-deg D] [--nozzle-r R]   diagnostics (bb_test --kind 3d wire):
      <relpath>:<line>: [<CODE>] <msg>
  CODES: BLOB, PLUNGE, CONE, SUNKEN (STL z_min < -0.01), FLOATING (STL z_min > 0.01),
         OPEN_MESH, NAN.  Binary STL reports line 0 with `facet=<n>` in msg.
  Last line `<K> errors (<N> files checked)`; exit 0 clean, 1 findings, 2 usage error.
BLOB exemptions: prime region (before first ;LAYER_CHANGE/;LAYER:/non-Custom ;TYPE:, plus
leading Cartesian bed-edge X<0/Y<0 primes), END_GCODE region, unretracts restoring a pending
retract (<= retract*1.1 + 0.01) or G11, and toolchange/filament purges (pure-E after
T<n>|M600|M701|M702, until the next XY extrusion). G2/G3 arcs use true helical arc length.
Comment-free parametric G-code degrades to kinematic Z-bands and raw dE/dL p10/p50/p90.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import struct
import sys
import time
from bisect import bisect_right
from pathlib import Path
from statistics import median
from typing import Any

MAX_SUMMARY_BYTES = 1000
MAX_DIAGS = 50
STEP_SLICE_LINES = 40
RE_WORD = re.compile(r"([A-Z])\s*([-+]?(?:NAN|INF(?:INITY)?|\d+\.?\d*|\.\d+))")
RE_PAREN = re.compile(r"\([^)]*\)")
RE_END = re.compile(r"end[_ ]?g-?code", re.I)
RE_SIG = re.compile(
    r"(PrusaSlicer|OrcaSlicer|SuperSlicer|BambuStudio|Cura(?:_SteamEngine)?|Simplify3D|"
    r"Slic3r|ideaMaker|KISSlicer)[ \t]*(?:version[ \t]*)?([\w.+-]*)", re.I)
RE_ENT = re.compile(r"#(\d+)\s*=\s*([A-Z0-9_]*)\s*(\(.*?\))\s*;", re.S)
RE_REF = re.compile(r"#(\d+)")
RE_NUM = re.compile(r"(?<![#\w.])[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:E[-+]?\d+)?")
RE_STR = re.compile(r"'[^']*'")
STEP_SCHEMAS = (("AP242", "AP242"), ("AUTOMOTIVE_DESIGN", "AP214"),
                ("CONFIG_CONTROL_DESIGN", "AP203"), ("AP203", "AP203"))


def _f(v: float, nd: int = 3) -> str:
    s = f"{v:.{nd}f}"
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return "0" if s in ("-0", "") else s


def _rel(path: str | Path) -> str:
    p = Path(path).resolve()
    try:
        s = p.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return p.as_posix()
    return "./" + s if " " in s else s


def _read_lines(path: str | Path) -> list[str]:
    text = Path(path).read_bytes().decode("utf-8", "replace")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def detect(path: str | Path) -> str:
    """Return 'gcode' | 'stl_bin' | 'stl_ascii' | 'step' by content sniff, then suffix."""
    p = Path(path)
    size = p.stat().st_size
    with p.open("rb") as fh:
        head = fh.read(4096)
    if head.lstrip().startswith(b"ISO-10303-21"):
        return "step"
    if size >= 84 and 84 + 50 * struct.unpack_from("<I", head, 80)[0] == size:
        return "stl_bin"
    if head.lstrip()[:5].lower() == b"solid" and b"facet" in head:
        return "stl_ascii"
    suf = p.suffix.lower()
    if suf in (".gcode", ".gco", ".g"):
        return "gcode"
    if suf in (".step", ".stp"):
        return "step"
    raise ValueError(f"unrecognized or malformed 3D file: {p.name}")


# ----------------------------------------------------------------------------- G-code
def _arc_length(motion: str, x0: float, y0: float, z0: float,
                x1: float, y1: float, z1: float,
                p: dict[str, float], s: float) -> float:
    """True path length (mm): helical arc length for G2/G3 (I/J or R), Euclidean for G0/G1."""
    dz = z1 - z0
    if motion in ("G2", "G3"):
        if "I" in p or "J" in p:
            iv, jv = p.get("I", 0.0) * s, p.get("J", 0.0) * s
            r = math.hypot(iv, jv)
            if r > 1e-9:
                cx, cy = x0 + iv, y0 + jv
                if math.hypot(x1 - x0, y1 - y0) < 1e-6:
                    da = 2.0 * math.pi  # full-circle arc returning to start XY
                else:
                    a0 = math.atan2(y0 - cy, x0 - cx)
                    a1 = math.atan2(y1 - cy, x1 - cx)
                    da = ((a0 - a1) if motion == "G2" else (a1 - a0)) % (2.0 * math.pi)
                    if da < 1e-9:
                        da = 2.0 * math.pi
                return math.hypot(r * da, dz)
        if "R" in p:
            r_raw = p["R"] * s
            r, chord = abs(r_raw), math.hypot(x1 - x0, y1 - y0)
            if r > 1e-9 and chord > 1e-9:
                da = 2.0 * math.asin(min(1.0, chord / (2.0 * r)))
                if r_raw < 0:
                    da = 2.0 * math.pi - da
                return math.hypot(r * da, dz)
    return math.dist((x0, y0, z0), (x1, y1, z1))


def _percentile(vals: list[float], q: float) -> float:
    """Linearly interpolated percentile (q in 0..1) on a pre-sorted non-empty list."""
    if len(vals) == 1:
        return vals[0]
    pos = q * (len(vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


class GState:
    """Modal G-code state machine; coordinates normalized to mm, E = E_abs since G92."""

    def __init__(self) -> None:
        self.X = self.Y = self.Z = self.E = self.F = 0.0
        self.abs_xyz = self.abs_e = True
        self.inch = False
        self.tool = self.fan = 0
        self.type = ""
        self.motion = "G1"
        self.last_len = 0.0
        self.codes: list[str] = []
        self.p: dict[str, float] = {}
        self.nan = False
        self.comment = ""

    def snapshot(self) -> dict[str, Any]:
        return {"X": round(self.X, 5), "Y": round(self.Y, 5), "Z": round(self.Z, 5),
                "E": round(self.E, 5), "F": round(self.F, 5), "abs_xyz": self.abs_xyz,
                "abs_e": self.abs_e, "units": "in" if self.inch else "mm",
                "tool": self.tool, "fan": self.fan, "type": self.type}

    def feed(self, raw: str) -> tuple[float, float, float, float] | None:
        """Advance one line; return (x0, y0, z0, dE) for motion lines else None."""
        code, _, cm = raw.partition(";")
        self.comment = cm = cm.strip()
        if cm.startswith("TYPE:"):
            self.type = cm[5:].strip()
        if "(" in code:
            code = RE_PAREN.sub(" ", code)
        code = code.strip().upper()
        self.codes, self.p, self.nan, self.last_len = [], {}, False, 0.0
        if not code:
            return None
        if code.startswith(("M117", "M118")):
            self.codes = [code[:4]]
            return None
        p = self.p
        for k, v in RE_WORD.findall(code):
            if k in "GM" or (k == "T" and code.startswith("T")):
                try:
                    self.codes.append(k + str(int(float(v))))
                except (ValueError, OverflowError):
                    pass
            elif k not in p:
                val = float(v)
                if not math.isfinite(val):
                    self.nan = self.nan or k in "XYZEFIJR"
                    continue
                p[k] = val
        s = 25.4 if self.inch else 1.0
        motion = None
        for c in self.codes:
            if c in ("G0", "G1", "G2", "G3"):
                motion = self.motion = c
            elif c == "G90":
                self.abs_xyz = True
            elif c == "G91":
                self.abs_xyz = False
            elif c == "G20":
                self.inch, s = True, 25.4
            elif c == "G21":
                self.inch, s = False, 1.0
            elif c == "M82":
                self.abs_e = True
            elif c == "M83":
                self.abs_e = False
            elif c == "M106":
                self.fan = int(p.get("S", 255))
            elif c == "M107":
                self.fan = 0
            elif c[0] == "T":
                self.tool = int(c[1:])
            elif c == "G92":
                hit = [k for k in "XYZE" if k in p]
                for k in hit or "XYZE":
                    setattr(self, k, p.get(k, 0.0) * s)
                return None
        if motion is None:
            if self.codes or not any(k in p for k in "XYZEIJ"):
                return None
            motion = self.motion
        x0, y0, z0 = self.X, self.Y, self.Z
        if "X" in p:
            self.X = p["X"] * s + (0.0 if self.abs_xyz else x0)
        if "Y" in p:
            self.Y = p["Y"] * s + (0.0 if self.abs_xyz else y0)
        if "Z" in p:
            self.Z = p["Z"] * s + (0.0 if self.abs_xyz else z0)
        de = 0.0
        if "E" in p:
            v = p["E"] * s
            if self.abs_e:
                de, self.E = v - self.E, v
            else:
                de, self.E = v, self.E + v
        if "F" in p:
            self.F = p["F"] * s
        self.last_len = _arc_length(motion, x0, y0, z0, self.X, self.Y, self.Z, p, s)
        return (x0, y0, z0, de)


def _kinematic_z_bands(ext_moves: list[tuple]) -> list[list]:
    """Coalesce continuous/non-planar comment-free moves into contiguous kinematic Z-bands."""
    z_lo = min(min(m[3], m[6]) for m in ext_moves)
    z_hi = max(max(m[3], m[6]) for m in ext_moves)
    span = z_hi - z_lo
    if span <= 1e-6:
        return [[ext_moves[0][0], round(z_lo, 3)]]
    bw = next((w for w in (0.2, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0) if span / w <= 25.0),
              round(span / 25.0, 2))
    out: list[list] = []
    cur_bin = None
    for m in ext_moves:
        zm = 0.5 * (m[3] + m[6])
        b = max(0, int(math.floor((zm - z_lo) / bw)))
        if b != cur_bin:
            cur_bin = b
            out.append([m[0], round(z_lo + (b + 0.5) * bw, 3)])
    return out


def _scan_gcode(src: list[str]) -> dict[str, Any]:
    """Single pass: moves, layers, landmarks, temps/fans/tools, NaN lines."""
    st = GState()
    moves: list[tuple] = []  # (ln, x0,y0,z0, x1,y1,z1, dE, type, kind 0=move 1=G10 2=G11, F, dl)
    layers: list[list] = []
    marker = False
    layer_geom = type_geom = last_mark = last_ext = 0
    end_marks: list[int] = []
    temps: dict[str, list] = {"hotend": [], "bed": []}
    fans: list[tuple] = []
    tools: list[tuple] = []
    modes: dict[str, int] = {}
    nan_lines: list[int] = []
    purges: list[int] = []  # filament-change lines that open a purge window
    sig = ""
    zline = 1
    for ln, raw in enumerate(src, 1):
        mv = st.feed(raw)
        cm = st.comment
        if cm:
            if not sig and ln <= 80:
                m = RE_SIG.search(cm)
                if m:
                    sig = (m.group(1).replace("_SteamEngine", "") + " " + m.group(2)).strip()
            if cm == "LAYER_CHANGE" or cm.startswith("LAYER:"):
                if not marker:
                    layers.clear()  # markers win over Z-inferred layers (e.g. purge lines)
                layers.append([ln, None])
                marker, last_mark = True, ln
                layer_geom = layer_geom or ln
            elif cm.startswith("Z:") and marker and layers[-1][1] is None:
                try:
                    layers[-1][1] = float(cm[2:])
                except ValueError:
                    pass
            elif cm.startswith("TYPE:") and not cm[5:].strip().lower().startswith("custom"):
                type_geom = type_geom or ln
            elif "=" not in cm and RE_END.search(cm):
                end_marks.append(ln)
        for c in st.codes:
            if c in ("G90", "G91", "M82", "M83"):
                modes.setdefault(c, ln)
            elif c in ("M104", "M109", "M140", "M190") and "S" in st.p:
                temps["hotend" if c in ("M104", "M109") else "bed"].append((ln, st.p["S"]))
            elif c in ("M106", "M107"):
                fans.append((ln, st.fan))
            elif c in ("G10", "G11") and "P" not in st.p and "L" not in st.p:
                moves.append((ln, st.X, st.Y, st.Z, st.X, st.Y, st.Z, 0.0, st.type,
                              1 if c == "G10" else 2, st.F, 0.0))
            elif c[0] == "T":
                tools.append((ln, st.tool))
            elif c in ("M600", "M701", "M702"):
                purges.append(ln)
        if st.nan:
            nan_lines.append(ln)
        if mv is None:
            continue
        x0, y0, z0, de = mv
        dl = st.last_len
        if st.Z != z0:
            zline = ln
        moves.append((ln, x0, y0, z0, st.X, st.Y, st.Z, de, st.type, 0, st.F, dl))
        if de > 0 and dl >= 1e-4:
            last_ext = ln
            if marker:
                if layers and layers[-1][1] is None:
                    layers[-1][1] = st.Z
            elif not layers or abs(st.Z - layers[-1][1]) > 1e-6:
                layers.append([zline, st.Z])
    layers = [lay for lay in layers if lay[1] is not None]
    n = len(src)
    # Prefer layer markers over `;TYPE:` (so start-macro `;TYPE:Custom` primes before layer 0 stay exempt).
    geom = layer_geom or type_geom
    z_index = "layers"
    if not marker and not type_geom:
        # Comment-free G-code: detect leading negative-bed-edge prime strips (e.g. X=-3 / Y=-2)
        # on Cartesian builds while leaving origin-centered delta/FullControl parts intact.
        ext_all = [m for m in moves if m[9] == 0 and m[7] > 0 and m[11] >= 1e-4]
        if ext_all:
            pos = [m for m in ext_all if m[1] >= 0 and m[2] >= 0 and m[4] >= 0 and m[5] >= 0]
            if len(pos) > 0.9 * len(ext_all) and pos[0][0] > ext_all[0][0]:
                geom = pos[0][0]
                layers = [lay for lay in layers if lay[0] >= geom]
    if not geom:
        geom = layers[0][0] if layers else 1
    ends = [e for e in end_marks if e > last_mark]
    end = ends[0] if ends else (last_ext + 1 if last_ext else n + 1)
    if not marker:
        ext_body = [m for m in moves if m[9] == 0 and m[7] > 0 and geom <= m[0] < end and m[11] >= 1e-4]
        if ext_body:
            nonpl_cnt = sum(1 for m in ext_body if abs(m[6] - m[3]) > 1e-6)
            if nonpl_cnt >= 0.2 * len(ext_body) or len(layers) > max(2, len(ext_body) // 3):
                layers = _kinematic_z_bands(ext_body)
                z_index = "z-bands"
    return {"moves": moves, "layers": layers, "z_index": z_index, "geom": geom, "end": end,
            "temps": temps, "fans": fans, "tools": tools, "modes": modes, "nan": nan_lines,
            "purges": sorted(purges + [ln for ln, _ in tools]),
            "sig": sig or "custom", "n": n}


def _dl(m: tuple) -> float:
    return m[11]


def _sum_gcode(path: Path) -> dict[str, Any]:
    s = _scan_gcode(_read_lines(path))
    geom, end, layers = s["geom"], s["end"], s["layers"]
    ext = [m for m in s["moves"] if m[9] == 0 and m[7] > 0 and geom <= m[0] < end and _dl(m) >= 1e-4]
    bbox = None
    if ext:
        cols = [[m[i] for m in ext] + [m[i + 3] for m in ext] for i in (1, 2, 3)]
        bbox = [[min(c), max(c)] for c in cols]
    nonpl = [m[0] for m in ext if abs(m[6] - m[3]) > 1e-6]
    has_types = any(m[8] for m in ext)
    per: dict[str, list] = {}
    for m in ext:
        per.setdefault(m[8] or "?", []).append(m)
    types = {t: {"n": len(v), "flow": round(median(m[7] / _dl(m) for m in v), 5),
                 "F": round(median(m[10] for m in v), 1)}
             for t, v in sorted(per.items(), key=lambda kv: -len(kv[1]))}
    flow_pct = None
    if ext:
        flows = sorted(m[7] / _dl(m) for m in ext)
        flow_pct = {
            "n": len(ext),
            "p10": round(_percentile(flows, 0.10), 5),
            "p50": round(_percentile(flows, 0.50), 5),
            "p90": round(_percentile(flows, 0.90), 5),
            "F_p50": round(median(m[10] for m in ext), 1),
        }
    temps = {}
    for k, ev in s["temps"].items():
        vals = [v for _, v in ev]
        temps[k] = {"first": vals[0] if vals else None, "sets": len(vals),
                    "changes": sum(1 for a, b in zip(vals, vals[1:]) if a != b)}
    zs = [lay[1] for lay in layers]
    bands: list[list[float]] = []
    for a, b in zip(zs, zs[1:]):
        dz = round(b - a, 3)
        if bands and bands[-1][2] == dz:
            bands[-1][1] = b
        else:
            bands.append([a, b, dz])
    prev_tool = None
    tc = []
    for ln, t in s["tools"]:
        if prev_tool is not None and t != prev_tool and ln >= geom:
            tc.append(ln)
        prev_tool = t
    starts = [lay[0] for lay in layers]
    lb: dict[int, list[float]] = {}
    for m in ext:
        b = lb.setdefault(bisect_right(starts, m[0]) - 1, [math.inf, math.inf, -math.inf, -math.inf])
        b[:] = [min(b[0], m[1], m[4]), min(b[1], m[2], m[5]), max(b[2], m[1], m[4]), max(b[3], m[2], m[5])]
    overhang = []  # layers whose XY extent grows > 0.5 mm past the layer below
    for i in range(1, len(layers)):
        if i in lb and i - 1 in lb:
            a, b = lb[i - 1], lb[i]
            grow = max(a[0] - b[0], a[1] - b[1], b[2] - a[2], b[3] - a[3])
            if grow > 0.5:
                overhang.append([layers[i][1], round(grow, 3)])
    next_z = zs[max(0, bisect_right(starts, nonpl[0]) - 1)] if nonpl and zs else (zs[0] if zs else 0.0)
    return {"format": "gcode", "file": _rel(path), "lines": s["n"], "generator": s["sig"],
            "modes": sorted(s["modes"], key=s["modes"].get), "temps": temps,
            "fan": [list(e) for e in s["fans"]], "bbox": bbox, "planar": not nonpl,
            "nonplanar_moves": len(nonpl), "nonplanar_first_line": nonpl[0] if nonpl else None,
            "overhang": overhang, "has_types": has_types, "flow_percentiles": flow_pct,
            "types": types, "layers": len(layers), "z_index": s["z_index"],
            "layer_starts": starts[:3], "layer_z": [zs[0], zs[-1]] if zs else None, "bands": bands,
            "start_span": [1, geom - 1], "end_span": [end, s["n"]], "toolchanges": tc,
            "geometry_span": [geom, end - 1], "next_z": next_z,
            "tools": sorted({t for _, t in s["tools"]})}


def _render_gcode(d: dict[str, Any]) -> list[str]:
    def temp(k: str) -> str:
        t = d["temps"][k]
        return f"{k} {_f(t['first'] or 0)} ({t['sets']} sets, {t['changes']} chg)" if t["sets"] else f"{k} -"
    fans = d["fan"]
    fan = (f"fan: {len(fans)} cmds " + " ".join(f"L{a}={b}" for a, b in fans[:4])) if fans else "fan: none"
    bb = d["bbox"]
    box = (" ".join(f"{a}{_f(lo, 2)}..{_f(hi, 2)}" for a, (lo, hi) in zip("XYZ", bb))) if bb else "none"
    plan = "planar" if d["planar"] else f"NON-PLANAR {d['nonplanar_moves']} moves first L{d['nonplanar_first_line']}"
    if d["overhang"]:
        plan += " | overhang " + ",".join(f"Z{_f(z)}(+{_f(g, 2)})" for z, g in d["overhang"][:4])
    bands = ",".join(f"Z{_f(a)}..{_f(b)}@{_f(dz)}" for a, b, dz in d["bands"][:3])
    if len(d["bands"]) > 3:
        bands += f",+{len(d['bands']) - 3}"
    first = f"L{d['layer_starts'][0]} Z{_f(d['layer_z'][0])}" if d["layers"] else "-"
    gs, ge = d["geometry_span"]
    es, en = d["end_span"]
    tc = d["toolchanges"]
    tcs = (", toolchange " + ",".join(f"L{x}" for x in tc[:5])) if tc else ""
    if d.get("has_types", True) or not d.get("flow_percentiles"):
        types = "types: " + "; ".join(f"{t} n={v['n']} flow={_f(v['flow'], 4)} F={_f(v['F'], 0)}"
                                      for t, v in d["types"].items())
    else:
        fp = d["flow_percentiles"]
        types = (f"flow(no ;TYPE:): n={fp['n']} dE/dL p10/p50/p90="
                 f"{_f(fp['p10'], 4)}/{_f(fp['p50'], 4)}/{_f(fp['p90'], 4)} F={_f(fp['F_p50'], 0)}")
    unit_lbl = d.get("z_index", "layers")
    return [
        f"GCODE {d['file']} | {d['lines']} lines | {d['generator']} | {' '.join(d['modes']) or 'no modes'}"
        f" | tools {','.join(map(str, d['tools'])) or '-'}",
        f"temps: {temp('hotend')}; {temp('bed')} | {fan}",
        f"bbox(extrude): {box} | {plan}",
        types,
        f"landmarks: start L1-{gs - 1} | layer1 {first} | {d['layers']} {unit_lbl} {bands or '-'}"
        f" | toolchanges {len(tc)} | end_gcode L{es}",
        f"[MACRO_SPAN: direct splice safe] start L1-{gs - 1}, end L{es}-{en}{tcs}",
        f"[BULK_GEOMETRY: use stream script / generator] L{gs}-{ge}",
        f"Next: python scripts/bb_3d.py --slice {d['file']} --at-z {_f(d['next_z'])}",
    ]


def _layer_span(s: dict[str, Any], idx: int) -> tuple[int, int]:
    layers = s["layers"]
    a = layers[idx][0]
    if idx + 1 < len(layers):
        return a, layers[idx + 1][0] - 1
    return a, (s["end"] - 1 if s["end"] > a else s["n"])


def slice_gcode(path: str | Path, *, at_z: float | None = None, layer: int | None = None,
                lines: str | tuple[int, int] | None = None, max_lines: int = 120) -> str:
    """Return STATE_IN + raw numbered span + STATE_OUT for a layer or line range."""
    src = _read_lines(path)
    if lines is not None:
        a, b = (int(x) for x in (lines.split(":") if isinstance(lines, str) else lines))
        a, b = max(1, a), min(len(src), b)
        if a > b:
            raise ValueError(f"empty line range {a}:{b} (file has {len(src)} lines)")
        head = f"# lines {a}-{b} of {len(src)}"
        tag = {}
    else:
        s = _scan_gcode(src)
        if not s["layers"]:
            raise ValueError("no layers detected; use --lines A:B")
        nl = len(s["layers"])
        if layer is not None:
            if not 1 <= layer <= nl:
                raise ValueError(f"--layer must be 1..{nl}")
            idx = layer - 1
        elif at_z is not None:
            idx = min(range(nl), key=lambda i: abs(s["layers"][i][1] - at_z))
        else:
            raise ValueError("need --at-z, --layer or --lines")
        a, b = _layer_span(s, idx)
        head = f"# layer {idx + 1}/{nl} Z={_f(s['layers'][idx][1])} lines {a}-{b}"
        tag = {"layer": idx + 1, "layer_z": round(s["layers"][idx][1], 5)}
    st = GState()
    for raw in src[: a - 1]:
        st.feed(raw)
    out = [head, "STATE_IN " + json.dumps({**st.snapshot(), **tag}, separators=(",", ":"))]
    shown = src[a - 1: b][: max(1, max_lines)]
    for i, raw in enumerate(shown, a):
        st.feed(raw)
        out.append(f"{i}| {raw}")
    if len(shown) < b - a + 1:
        last = a + len(shown) - 1
        out.append(f"... truncated {b - last} lines; STATE_OUT is after line {last} "
                   f"(use --lines {last + 1}:{b})")
    out.append("STATE_OUT " + json.dumps(st.snapshot(), separators=(",", ":")))
    return "\n".join(out)


def _check_gcode(path: Path, cone_deg: float | None, nozzle_r: float) -> list[dict]:
    s = _scan_gcode(_read_lines(path))
    rel = _rel(path)
    geom, end, moves = s["geom"], s["end"], s["moves"]
    diags = [{"code": "NAN", "line": ln, "msg": "non-finite coordinate/feed value"} for ln in s["nan"]]
    flows: dict[str, list] = {}
    for m in moves:
        if m[9] == 0 and m[7] > 0 and geom <= m[0] < end and _dl(m) >= 1e-4:
            flows.setdefault(m[8], []).append(m[7] / _dl(m))
    med = {t: median(v) for t, v in flows.items()}
    pending = 0.0
    purge_marks, last_xy = s["purges"], 0
    for m in moves:
        ln, de, kind = m[0], m[7], m[9]
        if m[6] < 0 and kind == 0:
            diags.append({"code": "PLUNGE", "line": ln, "msg": f"Z={_f(m[6])} below bed (Z<0)"})
        if kind:
            pending = 0.0 if kind == 2 else pending
            continue
        if de < 0:
            pending -= de
            continue
        if de <= 0:
            continue
        dl = _dl(m)
        if pending > 0 and de <= pending * 1.1 + 0.01:
            pending = max(0.0, pending - de)
            continue
        if dl >= 1e-4:
            pending = 0.0
        if ln < geom or ln >= end or de <= 0.05:
            last_xy = ln if dl >= 1e-4 else last_xy
            continue
        if dl < 1e-4:
            # Toolchange / filament-change purge: pure-E between T<n>|M600 and next XY extrusion.
            k = bisect_right(purge_marks, ln) - 1
            if k >= 0 and purge_marks[k] > last_xy:
                continue
            diags.append({"code": "BLOB", "line": ln,
                          "msg": f"zero-length extrusion dE={_f(de, 4)} outside prime/unretract"})
        elif m[8] in med and de / dl > 10 * med[m[8]]:
            diags.append({"code": "BLOB", "line": ln, "msg": f"flow spike dE/dL={_f(de / dl, 4)} > 10x "
                          f"median {_f(med[m[8]], 4)} of TYPE {m[8] or '?'}"})
        if dl >= 1e-4:
            last_xy = ln
    if cone_deg is not None:
        diags += _cone(moves, s, cone_deg, nozzle_r)
    diags.sort(key=lambda d: d["line"])
    for d in diags:
        d["file"] = rel
    return diags


def _cone(moves: list[tuple], s: dict[str, Any], cone_deg: float, nozzle_r: float) -> list[dict]:
    """Coarse heightmap (0.5 mm cells) nozzle-cone intrusion test; first hit per layer."""
    tan = math.tan(math.radians(max(0.1, min(cone_deg, 89.0))))
    cell, hm, max_h = 0.5, {}, -math.inf
    starts = [lay[0] for lay in s["layers"]]
    hit_layers: set[int] = set()
    out = []
    for m in moves:
        ln, x0, y0, z0, x1, y1, z1, de = m[:8]
        if m[9] or de <= 0 or ln < s["geom"] or ln >= s["end"]:
            continue
        dl = _dl(m)
        if dl < 1e-4:
            continue
        chord = math.dist(m[1:4], m[4:7])
        n = int(chord / cell) + 1
        pts = [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n, z0 + (z1 - z0) * i / n)
               for i in range(n + 1)]
        lay = bisect_right(starts, ln)
        if max_h > min(z0, z1) + 1e-3 and lay not in hit_layers:
            for x, y, z in pts:
                if max_h <= z + 1e-3:
                    continue
                r = min(nozzle_r + (max_h - z) * tan, 12.0)
                cx, cy, k = math.floor(x / cell), math.floor(y / cell), int(r / cell) + 1
                hit = None
                for i in range(cx - k, cx + k + 1):
                    for j in range(cy - k, cy + k + 1):
                        h = hm.get((i, j))
                        if h is None or h <= z + 1e-3:
                            continue
                        d = math.hypot((i + 0.5) * cell - x, (j + 0.5) * cell - y)
                        if d <= r and (d <= nozzle_r or (h - z) * tan > d - nozzle_r):
                            hit = (h, d)
                            break
                    if hit:
                        break
                if hit:
                    hit_layers.add(lay)
                    out.append({"code": "CONE", "line": ln, "msg": (
                        f"nozzle cone ({_f(cone_deg)}deg, r={_f(nozzle_r)}) hits material h={_f(hit[0])}"
                        f" at d={_f(hit[1], 2)}mm from ({_f(x, 2)},{_f(y, 2)},z={_f(z)})")})
                    break
        for x, y, z in pts:
            key = (math.floor(x / cell), math.floor(y / cell))
            if hm.get(key, -math.inf) < z:
                hm[key] = z
        max_h = max(max_h, z0, z1)
    return out


# ----------------------------------------------------------------------------- STL
def _load_stl(path: Path, kind: str) -> tuple[list[tuple], list[int] | None, list[int]]:
    """Return (triangles as 9-tuples, facet line numbers (ASCII) or None, bad facet idx)."""
    tris: list[tuple] = []
    bad: list[int] = []
    if kind == "stl_bin":
        data = path.read_bytes()
        n = struct.unpack_from("<I", data, 80)[0]
        for i, t in enumerate(struct.iter_unpack("<12fH", memoryview(data)[84: 84 + 50 * n])):
            ok = math.isfinite(sum(t[:12]))
            if not ok:
                bad.append(i)
            tris.append(t[3:12] if ok else ())
        return tris, None, bad
    flines: list[int] = []
    vals: list[float] = []
    ok = True
    for ln, raw in enumerate(_read_lines(path), 1):
        w = raw.split()
        if not w:
            continue
        try:
            if w[0] == "facet":
                flines.append(ln)
                vals, ok = [], all(math.isfinite(float(x)) for x in w[2:5])
            elif w[0] == "vertex":
                v = [float(x) for x in w[1:4]]
                ok = ok and all(math.isfinite(x) for x in v)
                vals += v
            elif w[0] == "endfacet":
                if ok and len(vals) == 9:
                    tris.append(tuple(vals))
                else:
                    bad.append(len(flines) - 1)
                    tris.append(())
        except ValueError:
            ok = False
    return tris, flines, bad


def _analyze_mesh(tris: list[tuple]) -> dict[str, Any]:
    vid: dict[tuple, int] = {}
    parent: list[int] = []

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    edges: dict[tuple, list] = {}
    vol = area = 0.0
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    shelves: dict[tuple, float] = {}
    zmin_facet = -1
    for fi, t in enumerate(tris):
        if not t:
            continue
        ids = []
        for k in (0, 3, 6):
            key = (round(t[k] * 1e6), round(t[k + 1] * 1e6), round(t[k + 2] * 1e6))
            if key not in vid:
                vid[key] = len(parent)
                parent.append(len(parent))
            ids.append(vid[key])
            for a in range(3):
                if t[k + a] < lo[a]:
                    lo[a] = t[k + a]
                    if a == 2:
                        zmin_facet = fi
                hi[a] = max(hi[a], t[k + a])
        for a, b in ((ids[0], ids[1]), (ids[1], ids[2]), (ids[2], ids[0])):
            if a != b:
                edges.setdefault((min(a, b), max(a, b)), [0, fi])[0] += 1
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[ra] = rb
        ax, ay, az, bx, by, bz, cx, cy, cz = t
        ux, uy, uz, wx, wy, wz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx
        vol += (ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)) / 6
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        area += ln / 2
        if ln > 0 and abs(nz) / ln > 0.999:
            key2 = (round((az + bz + cz) / 3, 3), "up" if nz > 0 else "down")
            shelves[key2] = shelves.get(key2, 0.0) + ln / 2
    roots = {find(i) for i in range(len(parent))}
    boundary = [(e, v[1]) for e, v in edges.items() if v[0] == 1]
    nonman = [(e, v[1]) for e, v in edges.items() if v[0] > 2]
    hp = {}

    def hfind(a: int) -> int:
        hp.setdefault(a, a)
        while hp[a] != a:
            hp[a] = hp[hp[a]]  # path halving: keeps open-mesh audits O(n α(n))
            a = hp[a]
        return a

    for (a, b), _ in boundary:
        ra, rb = hfind(a), hfind(b)
        if ra != rb:
            hp[ra] = rb
    holes = len({hfind(a) for a in hp})
    top = sorted(shelves.items(), key=lambda kv: -kv[1])[:4]
    return {"bbox": [[lo[i], hi[i]] for i in range(3)] if parent else None,
            "volume": vol, "area": area, "shells": len(roots), "verts": len(parent),
            "boundary_edges": len(boundary), "nonmanifold_edges": len(nonman),
            "hole_loops": holes, "open_facet": (boundary or nonman or [((0, 0), -1)])[0][1],
            "zmin_facet": zmin_facet,
            "shelves": [{"z": z, "dir": dr, "area": round(a, 3)} for (z, dr), a in top]}


def _sum_stl(path: Path, kind: str) -> dict[str, Any]:
    tris, _, bad = _load_stl(path, kind)
    d = _analyze_mesh(tris)
    zmin = d["bbox"][2][0] if d["bbox"] else 0.0
    seat = "SEATED" if abs(zmin) <= 0.01 else ("FLOATING" if zmin > 0 else "SUNKEN")
    d.update(format="stl", file=_rel(path), encoding="binary" if kind == "stl_bin" else "ascii",
             triangles=len(tris), nan_facets=len(bad), z_min=zmin, seating=seat,
             watertight=not d["boundary_edges"] and not d["nonmanifold_edges"])
    return d


def _render_stl(d: dict[str, Any]) -> list[str]:
    bb = d["bbox"] or [[0, 0]] * 3
    dims = " x ".join(_f(hi - lo) for lo, hi in bb)
    shelves = "; ".join(f"Z{_f(s['z'])} {s['dir']} {_f(s['area'], 1)}mm2" for s in d["shelves"])
    return [
        f"STL {d['file']} | {d['encoding']} | {d['triangles']} tris | {d['verts']} verts"
        + (f" | NaN facets {d['nan_facets']}" if d["nan_facets"] else ""),
        "bbox " + " ".join(f"{a}{_f(lo)}..{_f(hi)}" for a, (lo, hi) in zip("XYZ", bb)) + f" | dims {dims} mm",
        f"volume {_f(d['volume'])} mm3 | area {_f(d['area'])} mm2 | z_min={_f(d['z_min'], 4)} {d['seating']}",
        f"shells {d['shells']} | boundary edges {d['boundary_edges']} | non-manifold {d['nonmanifold_edges']}"
        f" | hole loops ~{d['hole_loops']} -> {'WATERTIGHT' if d['watertight'] else 'OPEN'}",
        f"shelves: {shelves or 'none'}",
        f"Next: python scripts/bb_3d.py --check {d['file']}",
    ]


def _check_stl(path: Path, kind: str) -> list[dict]:
    tris, flines, bad = _load_stl(path, kind)
    d = _analyze_mesh(tris)

    def loc(fi: int) -> tuple[int, str]:
        if flines is None:
            return 0, f" facet={max(fi, 0)}"
        return (flines[fi] if 0 <= fi < len(flines) else 1), ""

    diags = []
    for fi in bad:
        ln, tag = loc(fi)
        diags.append({"code": "NAN", "line": ln, "msg": f"non-finite vertex/normal{tag}"})
    if d["bbox"]:
        zmin = d["bbox"][2][0]
        ln, tag = loc(d["zmin_facet"])
        if zmin < -0.01:
            diags.append({"code": "SUNKEN", "line": ln, "msg": f"mesh below bed: z_min={_f(zmin, 4)}{tag}"})
        elif zmin > 0.01:
            diags.append({"code": "FLOATING", "line": ln,
                          "msg": f"mesh not seated: z_min={_f(zmin, 4)} (floating){tag}"})
    if d["boundary_edges"] or d["nonmanifold_edges"]:
        ln, tag = loc(d["open_facet"])
        diags.append({"code": "OPEN_MESH", "line": ln, "msg": (
            f"boundary_edges={d['boundary_edges']} nonmanifold_edges={d['nonmanifold_edges']}"
            f" hole_loops~{d['hole_loops']}{tag}")})
    rel = _rel(path)
    for x in diags:
        x["file"] = rel
    return diags


# ----------------------------------------------------------------------------- STEP
def _parse_step(path: Path) -> tuple[str, dict[int, tuple[str, str, int]]]:
    text = path.read_bytes().decode("utf-8", "replace")
    start = text.find("DATA;")
    ents: dict[int, tuple[str, str, int]] = {}
    pos, line = 0, 1
    for m in RE_ENT.finditer(text, max(start, 0)):
        line += text.count("\n", pos, m.start())
        pos = m.start()
        ents[int(m.group(1))] = (m.group(2), " ".join(m.group(3).split()), line)
    return text[: max(start, 0)] or text[:2000], ents


def _floats(body: str) -> list[float]:
    return [float(x) for x in RE_NUM.findall(RE_STR.sub("''", body))]


def _point(ents: dict, i: int) -> list[float] | None:
    e = ents.get(i)
    if not e:
        return None
    m = re.findall(r"\(([^()]*)\)", e[1])
    try:
        return [float(x) for x in m[-1].split(",")] if m else None
    except ValueError:
        return [math.nan]


def _placement(ents: dict, i: int) -> tuple[list[float], list[float]]:
    refs = [int(r) for r in RE_REF.findall(ents.get(i, ("", "", 0))[1])]
    loc = _point(ents, refs[0]) if refs else None
    ax = _point(ents, refs[1]) if len(refs) > 1 else None
    return (loc or [0.0, 0.0, 0.0]), (ax or [0.0, 0.0, 1.0])


def _sum_step(path: Path) -> dict[str, Any]:
    header, ents = _parse_step(path)
    sm = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']*)'", header)
    raw_schema = (sm.group(1).split() or ["?"])[0] if sm else "?"
    ap = next((v for k, v in STEP_SCHEMAS if k in raw_schema.upper()), "?")
    blob = " ".join(e[1] for e in ents.values() if not e[0] or "UNIT" in e[0])
    units = ("mm" if re.search(r"SI_UNIT\s*\(\s*\.MILLI\.\s*,\s*\.METRE\.", blob) else
             "in" if re.search(r"'INCH'", blob, re.I) else
             "m" if re.search(r"SI_UNIT\s*\(\s*\$\s*,\s*\.METRE\.", blob) else "?")
    counts: dict[str, int] = {}
    pts = []
    cyl: dict[float, list] = {}
    planes: set[float] = set()
    other_planes = 0
    products = []
    for i, (name, body, _) in ents.items():
        counts[name] = counts.get(name, 0) + 1
        if name == "CARTESIAN_POINT":
            p = _point(ents, i)
            if p and len(p) == 3 and all(map(math.isfinite, p)):
                pts.append(p)
        elif name == "PRODUCT":
            strs = re.findall(r"'([^']*)'", body)
            if strs and strs[0] not in products:
                products.append(strs[0])
        elif name in ("CYLINDRICAL_SURFACE", "PLANE"):
            refs = RE_REF.findall(body)
            loc, ax = _placement(ents, int(refs[0])) if refs else ([0.0] * 3, [0.0, 0.0, 1.0])
            if name == "PLANE":
                if len(ax) == 3 and abs(ax[2]) > 0.999:
                    planes.add(round(loc[2], 4))
                else:
                    other_planes += 1
            else:
                nums = _floats(body)
                r = round(nums[0], 4) if nums else 0.0
                cyl.setdefault(r, []).append({"id": i, "center": loc, "axis": ax})
    bbox = [[min(p[k] for p in pts), max(p[k] for p in pts)] for k in range(3)] if pts else None
    return {"format": "step", "file": _rel(path), "schema": ap, "schema_raw": raw_schema,
            "units": units, "entities": len(ents), "products": products,
            "nauo": counts.get("NEXT_ASSEMBLY_USAGE_OCCURRENCE", 0), "bbox": bbox,
            "cylinders": {str(r): v for r, v in sorted(cyl.items())},
            "plane_z": sorted(planes), "other_planes": other_planes,
            "cones": counts.get("CONICAL_SURFACE", 0), "tori": counts.get("TOROIDAL_SURFACE", 0),
            "spheres": counts.get("SPHERICAL_SURFACE", 0), "faces": counts.get("ADVANCED_FACE", 0),
            "shells": counts.get("CLOSED_SHELL", 0) + counts.get("OPEN_SHELL", 0),
            "breps": counts.get("MANIFOLD_SOLID_BREP", 0)}


def _render_step(d: dict[str, Any]) -> list[str]:
    def v3(v: list[float]) -> str:
        return ",".join(_f(x, 2) for x in v)
    bb = d["bbox"]
    cyl = []
    for r, items in list(d["cylinders"].items())[:5]:
        e = "; ".join(f"#{c['id']} c({v3(c['center'])}) ax({v3(c['axis'])})" for c in items[:3])
        cyl.append(f"cyl r={_f(float(r), 4)} x{len(items)}: {e}" + (" ..." if len(items) > 3 else ""))
    first = next(iter(d["cylinders"].values()), [{}])[0].get("id")
    return [
        f"STEP {d['file']} | {d['schema']} ({d['schema_raw'][:48]}) | units {d['units']} | {d['entities']} entities",
        f"products: {', '.join(d['products'][:5]) or '-'} | NAUO {d['nauo']}",
        ("points bbox " + " ".join(f"{a}{_f(lo)}..{_f(hi)}" for a, (lo, hi) in zip("XYZ", bb))) if bb else "points bbox -",
        *cyl,
        f"planes Z: {', '.join(_f(z) for z in d['plane_z'][:8]) or '-'} (+{d['other_planes']} non-Z)",
        f"cone {d['cones']} torus {d['tori']} sphere {d['spheres']} | faces {d['faces']}"
        f" shells {d['shells']} breps {d['breps']}",
        f"Next: python scripts/bb_3d.py --slice {d['file']} --entity #{first}" if first
        else f"Next: python scripts/bb_3d.py --check {d['file']}",
    ]


def slice_step_entity(path: str | Path, entity_id: str | int) -> str:
    """Depth-first, deduped #id reference sub-tree, capped at 40 lines."""
    _, ents = _parse_step(Path(path))
    eid = int(str(entity_id).strip().lstrip("#"))
    if eid not in ents:
        raise ValueError(f"entity #{eid} not found")
    out: list[str] = []
    seen: set[int] = set()
    stack = [(eid, 0)]
    while stack:
        i, depth = stack.pop()
        if i in seen:
            continue
        if len(out) >= STEP_SLICE_LINES - 1:
            out.append(f"... truncated (cap {STEP_SLICE_LINES} lines)")
            break
        seen.add(i)
        name, body, ln = ents[i]
        out.append(f"{'  ' * depth}#{i}={name}{body if len(body) <= 140 else body[:137] + '...'}  L{ln}")
        refs = [int(r) for r in RE_REF.findall(body)]
        stack.extend((r, depth + 1) for r in reversed(refs) if r in ents and r not in seen)
    return "\n".join(out)


def _check_step(path: Path) -> list[dict]:
    _, ents = _parse_step(path)
    rel = _rel(path)
    return [{"code": "NAN", "line": ln, "msg": f"non-finite {name} #{i}", "file": rel}
            for i, (name, _b, ln) in ents.items()
            if name in ("CARTESIAN_POINT", "DIRECTION")
            and not all(map(math.isfinite, _point(ents, i) or [math.nan]))]


# ----------------------------------------------------------------------------- API / CLI
def summarize(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    kind = detect(p)
    if kind == "gcode":
        return _sum_gcode(p)
    if kind.startswith("stl"):
        return _sum_stl(p, kind)
    return _sum_step(p)


def render_summary(path: str | Path) -> str:
    d = summarize(path)
    lines = {"gcode": _render_gcode, "stl": _render_stl, "step": _render_step}[d["format"]](d)
    text = "\n".join(lines)
    while len(text.encode("utf-8")) > MAX_SUMMARY_BYTES and d["format"] == "gcode" and "; " in lines[3]:
        lines[3] = lines[3].rsplit("; ", 1)[0] + " ..."
        lines[3] = lines[3].replace(" ... ...", " ...")
        text = "\n".join(lines)
    while len(text.encode("utf-8")) > MAX_SUMMARY_BYTES and len(lines) > 2:
        longest = max(range(len(lines) - 1), key=lambda i: len(lines[i]))
        if len(lines[longest]) <= 23:
            break
        lines[longest] = lines[longest][: max(20, len(lines[longest]) - 80)] + "..."
        text = "\n".join(lines)
    return text


def check_file(path: str | Path, *, cone_deg: float | None = None, nozzle_r: float = 0.4) -> list[dict]:
    p = Path(path)
    kind = detect(p)
    if kind == "gcode":
        return _check_gcode(p, cone_deg, nozzle_r)
    if kind.startswith("stl"):
        return _check_stl(p, kind)
    return _check_step(p)


def _log(root: str, **kw: Any) -> None:
    try:
        script_dir = str(Path(__file__).resolve().parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import prism_gain  # type: ignore[import-not-found]

        prism_gain.log_event(Path(root).resolve(), tool="bb_3d", kind="3d", **kw)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bb_3d.py", description="3D print/CAD oracle (G-code/STL/STEP).")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--summary", metavar="FILE")
    g.add_argument("--slice", metavar="FILE")
    g.add_argument("--check", nargs="+", metavar="FILE")
    ap.add_argument("--at-z", type=float)
    ap.add_argument("--layer", type=int, help="1-based layer index")
    ap.add_argument("--lines", help="A:B inclusive 1-based")
    ap.add_argument("--entity", help="STEP entity #id")
    ap.add_argument("--max-lines", type=int, default=120)
    ap.add_argument("--cone-deg", type=float)
    ap.add_argument("--nozzle-r", type=float, default=0.4)
    ap.add_argument("--root", default=".")
    ap.add_argument("--json", action="store_true")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)
    t0 = time.perf_counter()
    files = args.check or [args.summary or args.slice]
    mode = "check" if args.check else ("summary" if args.summary else "slice")
    code = 0
    try:
        if mode == "summary":
            out = (json.dumps(summarize(args.summary), separators=(",", ":")) if args.json
                   else render_summary(args.summary))
        elif mode == "slice":
            if args.entity:
                out = slice_step_entity(args.slice, args.entity)
            elif args.at_z is None and args.layer is None and args.lines is None:
                raise ValueError("--slice needs --at-z, --layer, --lines or --entity")
            else:
                out = slice_gcode(args.slice, at_z=args.at_z, layer=args.layer,
                                  lines=args.lines, max_lines=args.max_lines)
            if args.json:
                out = json.dumps({"file": _rel(args.slice), "text": out})
        else:
            diags = [d for f in files for d in check_file(f, cone_deg=args.cone_deg, nozzle_r=args.nozzle_r)]
            code = 1 if diags else 0
            tail = f"{len(diags)} errors ({len(files)} files checked)"
            if args.json:
                out = json.dumps({"errors": len(diags), "files": len(files), "diagnostics": diags,
                                  "summary": tail}, separators=(",", ":"))
            else:
                rows = [f"{d['file']}:{d['line']}: [{d['code']}] {d['msg']}" for d in diags[:MAX_DIAGS]]
                if len(diags) > MAX_DIAGS:
                    rows.append(f"... {len(diags) - MAX_DIAGS} more diagnostics not shown")
                out = "\n".join(rows + [tail])
    except (OSError, ValueError, IndexError, struct.error) as e:
        print(f"bb_3d: error: {e}", file=sys.stderr)
        out, code = "", 2
    if out:
        try:
            sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
    raw = 0
    for f in files:
        try:
            raw += Path(f).stat().st_size
        except OSError:
            pass
    _log(args.root, mode=mode, target=_rel(files[0]), raw_bytes=raw,
         emitted_bytes=len(out.encode("utf-8")) + (1 if out else 0),
         elapsed_ms=int((time.perf_counter() - t0) * 1000), exit_code=code)
    return code


if __name__ == "__main__":
    sys.exit(main())
