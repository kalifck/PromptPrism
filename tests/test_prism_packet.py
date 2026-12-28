"""Unit tests for Increment 2: repo_graph --skeleton and prism_packet (--route, --packet, --callsites)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "scripts"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *args],
        cwd=str(cwd), check=True, capture_output=True, text=True, encoding="utf-8",
    )


def _run(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("PRISM_BB_ACTIVE", None)
    env["PRISM_METRICS"] = "0"
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True, text=True, encoding="utf-8", env=env,
    )


def _make_slicer_like_repo(tmp_path: Path) -> Path:
    files = {
        "AGENTS.md": "# Spine\n- Keep float32 TrajIR.\n- Stale ref: `ui/studio-stage-webgl.js`.\n",
        ".agents/founder_dna.md": "# DNA\n- Zero O-rings.\n",
        ".agents/prism_gate.json": json.dumps({"hot_paths": ["export/studio_preview.py"], "loop_policy": "solo_opt_in"}),
        ".agents/couplings.json": json.dumps(
            {
                "version": 1,
                "couplings": [
                    {
                        "source": "export/studio_preview.py",
                        "target": "web/preview.js",
                        "kind": "binary_format",
                        "severity": "critical",
                        "contract": "SCTP v1 little-endian float32 columns",
                        "symbols": ["encode_frame", "decodePreview"],
                        "asserts": [
                            {
                                "name": "SCTP_MAGIC",
                                "mode": "equal",
                                "sources": [
                                    {"file": "export/studio_preview.py", "pattern": r'MAGIC = "(\w+)"'},
                                    {"file": "web/preview.js", "pattern": r'MAGIC = "(\w+)"'},
                                ],
                            }
                        ],
                    }
                ],
            }
        ),
        ".blackbox/BATON.md": "<!-- @HITL_OVERRIDE:START -->\nNever break SCTP header alignment.\n<!-- @HITL_OVERRIDE:END -->\n",
        "contracts/__init__.py": "",
        "contracts/traj_ir.py": (
            "from dataclasses import dataclass\nfrom enum import IntEnum\n"
            "_DTYPES = {'xyz': 'float32', 'feed': 'float32', 'layer_idx': 'int32'}\n"
            "class MoveKind(IntEnum):\n    TRAVEL = 0\n    PRINT = 1\n\n"
            "@dataclass(frozen=True)\nclass TrajIR:\n    xyz: object\n    feed: object\n"
            "    def with_columns(self, **updates):\n        '''Copy-on-write column replace.'''\n        return self\n"
        ),
        "export/__init__.py": "",
        "export/studio_preview.py": (
            'MAGIC = "SCTP"\n'
            "from contracts.traj_ir import TrajIR\n"
            "def encode_frame(program, metadata, known_geometry_token=None):\n"
            '    """SCTP v1. Offsets are relative to aligned start."""\n'
            "    return b'SCTP'\n"
        ),
        "web/preview.js": (
            'export const MAGIC = "SCTP";\n'
            "export function decodePreview(buffer, previous) {\n"
            "  const dv = new DataView(buffer);\n"
            "  return new Float32Array(buffer, 8);\n"
            "}\n"
        ),
        "app.py": (
            "from export.studio_preview import encode_frame\n"
            "def serve(prog):\n    return encode_frame(prog, {'v': 1})\n"
        ),
        "util.py": "def clamp(x: float) -> float:\n    return max(0.0, x)\n",
        "tests/test_util.py": "from util import clamp\ndef test_c():\n    assert clamp(-1.0) == 0.0\n",
    }
    for rel, txt in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    return tmp_path


def test_skeleton_exposes_python_dataclass_fields_constants_and_js_binary_shapes(tmp_path: Path) -> None:
    repo = _make_slicer_like_repo(tmp_path)
    sk = _run(
        SCRIPTS / "repo_graph.py", "--root", str(repo),
        "--skeleton", "contracts/traj_ir.py", "export/studio_preview.py", "web/preview.js",
        "--max-bytes", "4800",
    )
    assert sk.returncode == 0, sk.stderr
    out = sk.stdout
    assert "_DTYPES = {'xyz': 'float32'" in out
    assert "class TrajIR [shape]" in out and "xyz: object" in out
    assert "TRAVEL = 0" in out
    assert "def encode_frame(program, metadata, known_geometry_token = None)" in out
    assert "SCTP v1. Offsets are relative" in out
    assert "[shape]" in out and "DataView" in out and "Float32Array" in out


def test_prism_packet_route_packet_stale_ref_and_callsites(tmp_path: Path) -> None:
    repo = _make_slicer_like_repo(tmp_path)

    # Tier 0 fast-path for leaf util.py with test oracle
    r0 = _run(SCRIPTS / "prism_packet.py", "--root", str(repo), "--route", "--json", "util.py")
    assert r0.returncode == 0, r0.stderr
    d0 = json.loads(r0.stdout)
    assert d0["route"] == "TIER0_FAST_PATH" and d0["subagents_cap"] == 0

    # Tier 2 for critical binary coupling export/studio_preview.py
    r2 = _run(SCRIPTS / "prism_packet.py", "--root", str(repo), "--route", "--json", "export/studio_preview.py")
    d2 = json.loads(r2.stdout)
    assert d2["route"] == "TIER2_LOOP" and d2["subagents_cap"] == 2
    assert any("critical coupling" in x for x in d2["reasons"])

    # Stage-0 packet includes HITL override, STALE_REF warning, skeleton, and stays under budget
    pkt = _run(SCRIPTS / "prism_packet.py", "--root", str(repo), "--packet", "--max-bytes", "6000", "export/studio_preview.py")
    assert pkt.returncode == 0, pkt.stderr
    assert len(pkt.stdout.encode("utf-8")) <= 6000
    assert "Never break SCTP header alignment." in pkt.stdout
    assert "[STALE_REF]" in pkt.stdout and "ui/studio-stage-webgl.js" in pkt.stdout
    assert "encode_frame" in pkt.stdout

    # Callsites grounds exact caller:line for Tier-2 diff-falsifier
    cs = _run(SCRIPTS / "prism_packet.py", "--root", str(repo), "--callsites", "export/studio_preview.py")
    assert cs.returncode == 0, cs.stderr
    assert "app.py:3: return encode_frame(prog, {'v': 1})" in cs.stdout
