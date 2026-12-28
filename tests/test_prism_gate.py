"""Unit & regression tests for Increment 1: prism_gate, repo_graph v3, bb_test v3, prism_guard antigravity."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "scripts"
GUARD = REPO_ROOT / "templates" / "hooks" / "prism_guard.py"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *args],
        cwd=str(cwd), check=True, capture_output=True, text=True, encoding="utf-8",
    )


def _init_repo(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, content in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "base")
    return tmp_path


def _run(script: Path, *args: str, cwd: Path | None = None, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("PRISM_BB_ACTIVE", None)
    env["PRISM_METRICS"] = "0"
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd or REPO_ROOT),
        input=stdin,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_prism_gate_catches_hallucinated_local_import_and_allows_untracked_helper(tmp_path: Path) -> None:
    repo = _init_repo(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/contracts.py": "FLAG_PROTECTED = 1\ndef encode():\n    return b'ok'\n",
            "pkg/app.py": "from pkg.contracts import FLAG_PROTECTED\n",
        },
    )
    # 1. Hallucinated local symbol -> caught
    (repo / "pkg" / "app.py").write_text(
        "from pkg.contracts import FLAG_PROTECTED, FLAG_NONEXISTENT\n", encoding="utf-8"
    )
    bad = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check")
    assert bad.returncode == 1
    assert "[LOCAL_IMPORT]" in bad.stdout and "FLAG_NONEXISTENT" in bad.stdout

    # 2. Newly extracted untracked helper + guarded try/except ImportError -> PASS (0 FP)
    (repo / "pkg" / "helper.py").write_text("def clean_fn() -> int:\n    return 42\n", encoding="utf-8")
    (repo / "pkg" / "app.py").write_text(
        "from pkg.contracts import FLAG_PROTECTED\n"
        "from pkg.helper import clean_fn\n"
        "try:\n    from pkg.contracts import OPTIONAL_MISSING\nexcept ImportError:\n    OPTIONAL_MISSING = None\n",
        encoding="utf-8",
    )
    ok = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert ok.stdout.startswith("PASS [gate |")


def test_prism_gate_lazy_fallback_diff_scoped_zero_legacy_fp(tmp_path: Path) -> None:
    repo = _init_repo(
        tmp_path,
        {
            "app.py": (
                "def legacy():\n"
                "    try:\n"
                "        return 1\n"
                "    except Exception:\n"
                "        pass\n"
                "\n"
                "def parse_num(s: str):\n"
                "    try:\n"
                "        return int(s)\n"
                "    except (ValueError, IndexError):\n"
                "        return None\n"
            ),
        },
    )
    # Touch unrelated function with typed catch -> 0 FP on pre-existing except:pass!
    src = (repo / "app.py").read_text(encoding="utf-8")
    (repo / "app.py").write_text(
        src + "\ndef safe_div(a: int, b: int):\n    try:\n        return a / b\n    except ZeroDivisionError:\n        return None\n",
        encoding="utf-8",
    )
    ok = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check")
    assert ok.returncode == 0, ok.stdout

    # Add broad silent except Exception: return None -> caught!
    (repo / "app.py").write_text(
        src + "\ndef bad_fn(x):\n    try:\n        return x()\n    except Exception:\n        return None\n",
        encoding="utf-8",
    )
    bad = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check")
    assert bad.returncode == 1 and "[LAZY_FALLBACK]" in bad.stdout

    # Explicit escape hatch `# prism: allow-silent` -> passes!
    (repo / "app.py").write_text(
        src + "\ndef ok_silent(x):\n    try:\n        return x()\n    except Exception:  # prism: allow-silent telemetry\n        return None\n",
        encoding="utf-8",
    )
    esc = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check")
    assert esc.returncode == 0, esc.stdout


def test_prism_gate_gravity_monolith_delta_rename_and_anti_golf(tmp_path: Path) -> None:
    big = "\n".join(f"X_{i} = {i}" for i in range(900)) + "\n"
    repo = _init_repo(tmp_path, {"monolith.py": big, "small.py": "a = 1\n"})

    # Adding 10 lines to pre-existing 900-LOC monolith -> PASS (<= +25)
    (repo / "monolith.py").write_text(big + "\n".join(f"Y_{i} = {i}" for i in range(10)) + "\n", encoding="utf-8")
    ok = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check", "monolith.py")
    assert ok.returncode == 0, ok.stdout

    # Adding 90 lines to pre-existing monolith -> FAIL (> +80)
    (repo / "monolith.py").write_text(big + "\n".join(f"Y_{i} = {i}" for i in range(90)) + "\n", encoding="utf-8")
    bad = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check", "monolith.py")
    assert bad.returncode == 1 and "[GRAVITY]" in bad.stdout

    # Anti-golf: 3 semicolon-packed statements on one line -> FAIL
    (repo / "small.py").write_text("a = 1\nx = 1; y = 2; z = 3\n", encoding="utf-8")
    golf = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check", "small.py")
    assert golf.returncode == 1 and "[ANTI_GOLF]" in golf.stdout


def test_prism_gate_test_weaken_pytest_and_unittest_and_hot_path(tmp_path: Path) -> None:
    repo = _init_repo(
        tmp_path,
        {
            ".agents/prism_gate.json": json.dumps(
                {
                    "hot_paths": ["engine/**"],
                    "forbidden_patterns": [
                        {"pattern": r"\[XYZEFIJ\]", "exclude": ["engine/codec.py"], "message": "duplicated motion grammar"}
                    ],
                }
            ),
            "engine/hot.py": "import re\ndef scan(rows):\n    return len(rows)\n",
            "tests/test_ut.py": "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(1 + 1, 2)\n",
        },
    )
    (repo / "engine" / "hot.py").write_text(
        "import re\ndef scan(rows):\n    for r in rows:\n        re.compile('[XYZEFIJ]')\n    return len(rows)\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_ut.py").write_text(
        "import unittest\nclass T(unittest.TestCase):\n    @unittest.skip('later')\n    def test_a(self):\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    res = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check")
    assert res.returncode == 1
    assert "[HOT_PATH]" in res.stdout
    assert "[TEST_WEAKEN]" in res.stdout


def test_prism_gate_scope_enforcement_exempts_tests(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path, {"a.py": "x = 1\n", "b.py": "y = 1\n", "tests/test_a.py": "def test_x():\n    assert 1 == 1\n"})
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "tests" / "test_a.py").write_text("def test_x():\n    assert 2 == 2\n", encoding="utf-8")
    ok = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check", "--scope", "a.py")
    assert ok.returncode == 0, ok.stdout

    (repo / "b.py").write_text("y = 2\n", encoding="utf-8")
    bad = _run(SCRIPTS / "prism_gate.py", "--root", str(repo), "--check", "--scope", "a.py")
    assert bad.returncode == 1 and "[SCOPE]" in bad.stdout and "b.py" in bad.stdout


def test_repo_graph_js_unique_global_bridge_and_verify_couplings_refs(tmp_path: Path) -> None:
    # Classic JS bare class + Object.assign(globalThis) bridge + comment noise
    (tmp_path / "shared").mkdir()
    (tmp_path / "ui").mkdir()
    (tmp_path / "shared" / "safety.js").write_text(
        "export const SafetyGate = { check() { return true; } };\n", encoding="utf-8"
    )
    (tmp_path / "shared" / "bridge.js").write_text(
        "import { SafetyGate } from './safety.js';\nObject.assign(globalThis, { SafetyGate });\n",
        encoding="utf-8",
    )
    (tmp_path / "ui" / "viewer.js").write_text(
        "const esc = s => String(s).replace(/\"/g, '&quot;');\n"
        "window.StudioDesign = (function () { return {}; })();\n"
        "class GcodeViewer3D {\n  loadSctjBuffer(buf) { return buf; }\n}\n",
        encoding="utf-8",
    )
    (tmp_path / "ui" / "hud.js").write_text(
        "function boot() { const v = new GcodeViewer3D(); return SafetyGate.check(v); }\n", encoding="utf-8"
    )
    (tmp_path / "ui" / "comment_only.js").write_text(
        "// Mentions GcodeViewer3D and SafetyGate only in a comment!\n/* GcodeViewer3D */\nconst s = 'GcodeViewer3D';\n",
        encoding="utf-8",
    )
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "couplings.json").write_text(
        json.dumps(
            {
                "version": 1,
                "couplings": [
                    {
                        "source": "ui/viewer.js",
                        "target": "shared/safety.js",
                        "kind": "gpu_buffer",
                        "severity": "critical",
                        "symbols": ["GcodeViewer3D", "loadSctjBuffer", "StudioDesign", "SafetyGate"],
                        "asserts": [
                            {
                                "name": "viewer_exists",
                                "mode": "exists",
                                "sources": [{"file": "ui/viewer.js", "symbols": ["GcodeViewer3D", "loadSctjBuffer"]}],
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    imp_v = _run(SCRIPTS / "repo_graph.py", "--root", str(tmp_path), "--impact", "ui/viewer.js", "--json")
    assert imp_v.returncode == 0, imp_v.stderr
    data_v = json.loads(imp_v.stdout)
    assert "ui/hud.js" in data_v["callers"]
    assert "ui/comment_only.js" not in data_v["callers"]  # comment/string stripped!

    imp_s = _run(SCRIPTS / "repo_graph.py", "--root", str(tmp_path), "--impact", "shared/safety.js", "--json")
    data_s = json.loads(imp_s.stdout)
    assert "ui/hud.js" in data_s["callers"]  # resolved through Object.assign(globalThis) bridge!

    vc = _run(SCRIPTS / "repo_graph.py", "--root", str(tmp_path), "--verify-couplings", "--check-refs")
    assert vc.returncode == 0, vc.stdout
    assert "PASS [couplings | 1 asserts" in vc.stdout

    # Plant deleted file & missing symbol -> caught!
    (tmp_path / ".agents" / "couplings.json").write_text(
        json.dumps(
            {
                "version": 1,
                "couplings": [
                    {
                        "source": "ui/studio-stage-webgl.js",
                        "target": "ui/viewer.js",
                        "symbols": ["noSuchMethod"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    vc_bad = _run(SCRIPTS / "repo_graph.py", "--root", str(tmp_path), "--verify-couplings", "--check-refs")
    assert vc_bad.returncode == 1
    assert "studio-stage-webgl.js" in vc_bad.stdout and "noSuchMethod" in vc_bad.stdout


def test_bb_test_diagnostics_pyrefly_github_and_changed_js_warn(tmp_path: Path) -> None:
    sys.path.insert(0, str(SCRIPTS))
    import bb_test  # type: ignore[import-not-found]

    # Pyrefly Windows `ERROR C:\...` and Biome `::error ...` parsing
    p1 = bb_test.parse_generic_diagnostics(
        r"ERROR C:\repo\pkg\app.py:12:5: Attribute 'bad' missing", exit_code=1
    )
    assert p1["failed_count"] == 1
    assert p1["failures"][0]["file"] == "C:/repo/pkg/app.py" and p1["failures"][0]["line"] == 12

    p2 = bb_test.parse_generic_diagnostics(
        "::error title=lint/correctness/noUndeclaredVariables,file=web/preview.js,line=7,col=3::Undeclared var",
        exit_code=1,
    )
    assert p2["failed_count"] == 1
    assert p2["failures"][0]["file"] == "web/preview.js" and p2["failures"][0]["line"] == 7

    # --changed on pure JS edit emits WARN instead of false-green PASS
    repo = _init_repo(tmp_path, {"web/app.js": "export const x = 1;\n"})
    (repo / "web" / "app.js").write_text("export const x = 2;\n", encoding="utf-8")
    ch = _run(SCRIPTS / "bb_test.py", "--root", str(repo), "--changed")
    assert ch.returncode == 0
    assert ch.stdout.startswith("WARN [changed | 0 Python tests mapped")


def test_prism_guard_antigravity_utf8_multiworkspace_and_ps5_escaping(tmp_path: Path) -> None:
    ws_with_bb = tmp_path / "ws_prism"
    ws_no_bb = tmp_path / "ws_other"
    (ws_with_bb / "scripts").mkdir(parents=True)
    (ws_with_bb / "scripts" / "bb_test.py").write_text("# stub\n", encoding="utf-8")
    ws_no_bb.mkdir()

    # 1. Antigravity allow path MUST emit `{}\n` and exit 0 (multi-workspace: cwd in ws_no_bb must NOT block!)
    p_other = json.dumps(
        {
            "cwd": str(ws_no_bb),
            "workspacePaths": [str(ws_with_bb), str(ws_no_bb)],
            "toolCall": {"name": "run_command", "args": {"CommandLine": "pytest tests/"}},
        }
    )
    r_other = _run(GUARD, "--harness", "antigravity", stdin=p_other)
    assert r_other.returncode == 0 and r_other.stdout.strip() == "{}"

    # 2. Antigravity deny path for bare `ty` / `uvx ruff` / `biome` / `tsgo` in ws_with_bb
    for cmd_str in ("ty check .", "uvx --from ruff ruff check .", "biome lint web/", "npx @typescript/native-preview --noEmit"):
        payload = json.dumps(
            {
                "cwd": str(ws_with_bb),
                "workspacePaths": [str(ws_with_bb)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": cmd_str}},
            }
        )
        res = _run(GUARD, "--harness", "antigravity", stdin=payload)
        assert res.returncode == 0, f"{cmd_str}: {res.stderr}"
        body = json.loads(res.stdout)
        assert body["decision"] == "deny", f"{cmd_str}: {body}"

    # 3. PowerShell 5.1 backtick quote escape must NOT false-trigger pytest block
    ps_payload = json.dumps(
        {
            "cwd": str(ws_with_bb),
            "workspacePaths": [str(ws_with_bb)],
            "toolCall": {"name": "run_command", "args": {"CommandLine": 'Write-Output "foo `"; pytest"'}},
        }
    )
    r_ps = _run(GUARD, "--harness", "antigravity", stdin=ps_payload)
    assert r_ps.returncode == 0 and r_ps.stdout.strip() == "{}"

    # 4. UTF-8 Unicode filename under `python -S` read_file 3D redirect
    (ws_with_bb / "scripts" / "bb_3d.py").write_text("# stub\n", encoding="utf-8")
    stl = ws_with_bb / "Boquilla León Savannah3.stl"
    stl.write_bytes(b"solid x\n" + b"0" * 40_000)
    u_payload = json.dumps(
        {
            "cwd": str(ws_with_bb),
            "workspacePaths": [str(ws_with_bb)],
            "toolCall": {"name": "read_file", "args": {"Path": str(stl)}},
        },
        ensure_ascii=False,
    )
    env_s = os.environ.copy()
    env_s.pop("PRISM_BB_ACTIVE", None)
    proc = subprocess.run(
        [sys.executable, "-S", str(GUARD), "--harness", "antigravity"],
        input=u_payload.encode("utf-8"),
        env=env_s,
        capture_output=True,
    )
    assert proc.returncode == 0
    dec = json.loads(proc.stdout.decode("utf-8"))
    assert dec["decision"] == "deny" and "bb_3d.py" in dec["reason"]
