"""Self-tests for scripts/repo_graph.py (AST blast-radius, lock-check, collapse, fallback)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
REPO_GRAPH = REPO_ROOT / "scripts" / "repo_graph.py"


def _run_graph(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO_GRAPH), "--root", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _make_sample_repo(tmp_path: Path) -> Path:
    _write(
        tmp_path / "core" / "__init__.py",
        "",
    )
    _write(
        tmp_path / "core" / "schema.py",
        "class Order:\n    def validate(self, amount: float) -> bool:\n        return amount > 0\n\n"
        "def parse_order(raw: dict) -> Order:\n    return Order()\n",
    )
    _write(
        tmp_path / "core" / "utils.py",
        "def normalize_units(mm: float) -> float:\n    return round(mm, 4)\n",
    )
    _write(
        tmp_path / "services" / "billing.py",
        "from core.schema import parse_order\nfrom core.utils import normalize_units\n\n"
        "def charge(payload: dict) -> float:\n    parse_order(payload)\n    return normalize_units(12.5)\n",
    )
    _write(
        tmp_path / "services" / "shipping.py",
        "from core.schema import Order\nfrom core.utils import normalize_units\n\n"
        "def estimate(o: Order) -> float:\n    return normalize_units(3.0)\n",
    )
    _write(
        tmp_path / "services" / "standalone.py",
        "def ping() -> str:\n    return 'pong'\n",
    )
    _write(
        tmp_path / "tests" / "conftest.py",
        "import pytest\n\n@pytest.fixture\ndef sample_id() -> str:\n    return 'ord-1'\n",
    )
    _write(
        tmp_path / "tests" / "test_billing.py",
        "from services.billing import charge\n\ndef test_charge(sample_id):\n    assert charge({}) > 0\n",
    )
    _write(
        tmp_path / "tests" / "test_shipping.py",
        "from services.shipping import estimate\n\ndef test_ship(sample_id):\n    assert estimate(None) > 0\n",
    )
    # 10 uniform leaf plugins (> 8 triggers fan-out collapse)
    for idx in range(1, 11):
        _write(
            tmp_path / "plugins" / f"p{idx:02d}.py",
            f"from core.schema import Order\n\ndef handle(order: Order) -> int:\n    return {idx}\n",
        )
    # Dark-matter cross-language coupling overlay
    _write(
        tmp_path / ".agents" / "couplings.json",
        json.dumps(
            {
                "version": 1,
                "couplings": [
                    {
                        "source": "core/schema.py",
                        "target": "web/types.ts",
                        "kind": "wire_contract",
                        "contract": "JSON keys: id, amount_cents",
                        "bidirectional": True,
                        "symbols": ["Order", "parse_order"],
                    }
                ],
            }
        ),
    )
    return tmp_path


def test_impact_signatures_callers_fanout_collapse_and_couplings(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    proc = _run_graph(repo, "--impact", "core/schema.py")
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert len(lines) < 35
    out = proc.stdout
    assert "class Order" in out
    assert "def parse_order" in out
    assert "services/billing.py" in out
    assert "services/shipping.py" in out
    # Fan-out collapse for 10 uniform leaf plugins
    assert "plugins/* (10 modules -> canary: plugins/p01.py)" in out
    # Dark-matter coupling overlay
    assert "web/types.ts" in out
    assert "wire_contract" in out
    # Cache persisted in .blackbox/graph_cache.json
    cache_file = repo / ".blackbox" / "graph_cache.json"
    assert cache_file.is_file()
    cache_data = json.loads(cache_file.read_text(encoding="utf-8"))
    assert "core/schema.py" in cache_data["files"]


def test_impact_by_symbol_name(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    proc = _run_graph(repo, "--impact", "parse_order")
    assert proc.returncode == 0, proc.stderr
    assert "core/schema.py::parse_order" in proc.stdout
    assert "services/billing.py" in proc.stdout


def test_lock_check_detects_shared_helper_and_conftest_chokepoints(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)

    # Shared 1-hop helper chokepoints (core/schema.py and core/utils.py)
    proc = _run_graph(
        repo, "--lock-check", "services/billing.py", "--", "services/shipping.py"
    )
    assert proc.returncode == 0, proc.stderr
    assert "CHOKEPOINTS DETECTED" in proc.stdout
    assert "core/schema.py" in proc.stdout
    assert "core/utils.py" in proc.stdout
    assert "WRITE: W1 | READ-ONLY: W2" in proc.stdout

    # Shared pytest conftest.py fixture chokepoint
    proc_fix = _run_graph(
        repo, "--lock-check", "tests/test_billing.py", "--", "tests/test_shipping.py"
    )
    assert proc_fix.returncode == 0, proc_fix.stderr
    assert "tests/conftest.py" in proc_fix.stdout
    assert "WRITE: W1 | READ-ONLY: W2" in proc_fix.stdout

    # Direct path overlap
    proc_overlap = _run_graph(
        repo, "--lock-check", "core/utils.py", "--", "core/utils.py"
    )
    assert proc_overlap.returncode == 0, proc_overlap.stderr
    assert "Direct Path Overlaps" in proc_overlap.stdout

    # Completely disjoint scopes -> CLEAN
    proc_clean = _run_graph(
        repo, "--lock-check", "services/billing.py", "--", "services/standalone.py"
    )
    assert proc_clean.returncode == 0, proc_clean.stderr
    assert "LOCK-CHECK: CLEAN" in proc_clean.stdout


def test_dirty_file_syntax_error_graceful_fallback(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    # Prime valid cache first
    prime = _run_graph(repo, "--impact", "core/utils.py")
    assert prime.returncode == 0

    # Corrupt services/billing.py with a mid-edit SyntaxError + add a brand new broken file
    _write(
        repo / "services" / "billing.py",
        "from core.utils import normalize_units\n\n"
        "def charge(payload: dict) -> float:\n"
        "    if True\n"  # deliberate SyntaxError (missing colon)
        "        return normalize_units(1.0)\n",
    )
    _write(
        repo / "services" / "broken_new.py",
        "import core.utils\n\ndef half_written(x:\n    pass\n",
    )

    proc = _run_graph(repo, "--impact", "services/billing.py")
    assert proc.returncode == 0, proc.stderr
    assert "regex fallback" in proc.stdout
    assert "def charge" in proc.stdout
    assert "core/utils.py" in proc.stdout

    proc_new = _run_graph(repo, "--impact", "core/utils.py")
    assert proc_new.returncode == 0, proc_new.stderr
    assert "services/billing.py" in proc_new.stdout
    assert "services/broken_new.py" in proc_new.stdout


def test_write_map_schema_and_byte_cap(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    proc = _run_graph(repo, "--write-map")
    assert proc.returncode == 0, proc.stderr

    map_path = repo / ".agents" / "rules" / "module-map.md"
    assert map_path.is_file()
    raw_bytes = map_path.read_bytes()
    assert len(raw_bytes) < 12_000
    text = raw_bytes.decode("utf-8")
    assert text.startswith("---\ntrigger: model_decision\n")
    assert "core/schema.py" in text
    assert "plugins/*` (10 modules -> canary: `plugins/p01.py`)" in text
    assert "web/types.ts" in text


def test_strict_git_tracked_scope_ignores_untracked_and_oversized_blobs(tmp_path: Path) -> None:
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    _write(tmp_path / "core" / "app.py", "def run() -> int:\n    return 1\n")
    _write(tmp_path / "scratch" / "untracked_vendor.py", "from core.app import run\n")
    _write(tmp_path / "my_venv_311" / "pkg.py", "from core.app import run\n")
    _write(tmp_path / "giant_blob.py", "DATA = '" + ("x" * (520 * 1024)) + "'\n")
    subprocess.run(
        ["git", "-C", str(tmp_path), "add", "core/app.py", "giant_blob.py"],
        check=True,
        capture_output=True,
    )

    proc = _run_graph(tmp_path, "--impact", "core/app.py")
    assert proc.returncode == 0, proc.stderr
    assert "untracked_vendor.py" not in proc.stdout
    assert "my_venv_311" not in proc.stdout

    cache = json.loads((tmp_path / ".blackbox" / "graph_cache.json").read_text(encoding="utf-8"))
    assert list(cache["files"].keys()) == ["core/app.py"]


def test_fallback_os_walk_excludes_venvs_vendor_and_oversized_blobs(tmp_path: Path) -> None:
    _write(tmp_path / "app.py", "def main() -> None:\n    pass\n")
    for bad_dir in (
        "custom_venv_312",
        "lib/site-packages",
        "node_modules/pkg",
        "build/lib",
        "dist",
        "__pycache__",
        ".blackbox",
    ):
        _write(tmp_path / bad_dir / "noise.py", "import app\n")
    _write(tmp_path / "oversized.py", "BLOB = '" + ("a" * (520 * 1024)) + "'\n")

    proc = _run_graph(tmp_path, "--impact", "app.py")
    assert proc.returncode == 0, proc.stderr
    cache = json.loads((tmp_path / ".blackbox" / "graph_cache.json").read_text(encoding="utf-8"))
    assert list(cache["files"].keys()) == ["app.py"]


# --- Executable couplings, gated ADRs, outline -------------------------------------------


def _write_couplings(root: Path, asserts: list[dict] | None) -> None:
    edge = {"source": "engine/mesh.py", "target": "viewer/gl.js", "kind": "buffer_layout"}
    if asserts is not None:
        edge["asserts"] = asserts
    _write(root / ".agents" / "couplings.json", json.dumps({"version": 1, "couplings": [edge]}))


def _stride_repo(tmp_path: Path, js_value: int = 8) -> Path:
    _write(tmp_path / "engine" / "mesh.py", "import struct\n\nSTRIDE_FLOATS = 8\n")
    _write(tmp_path / "viewer" / "gl.js", f"// gl\nexport const X = 1;\nconst STRIDE_FLOATS = {js_value};\n")
    _write_couplings(
        tmp_path,
        [
            {
                "name": "STRIDE_FLOATS",
                "mode": "equal",
                "sources": [
                    {"file": "engine/mesh.py", "pattern": r"STRIDE_FLOATS\s*=\s*(\d+)"},
                    {"file": "viewer/gl.js", "pattern": r"STRIDE_FLOATS\s*=\s*(\d+)"},
                ],
            }
        ],
    )
    return tmp_path


def test_verify_couplings_equal_pass_and_latency(tmp_path: Path) -> None:
    import time

    repo = _stride_repo(tmp_path)
    t0 = time.perf_counter()
    proc = _run_graph(repo, "--verify-couplings")
    wall_ms = (time.perf_counter() - t0) * 1000
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("PASS [couplings | 1 asserts | ")
    internal_ms = int(lines[0].rsplit("| ", 1)[1].rstrip("ms]"))
    print(f"verify-couplings internal={internal_ms}ms wall(incl. interpreter)={wall_ms:.0f}ms")
    assert internal_ms < 50
    assert wall_ms < 5000
    assert not (repo / ".blackbox" / "graph_cache.json").exists()  # no AST graph build


def test_verify_couplings_equal_mismatch_reports_line(tmp_path: Path) -> None:
    repo = _stride_repo(tmp_path, js_value=7)
    proc = _run_graph(repo, "--verify-couplings")
    assert proc.returncode == 1
    lines = proc.stdout.strip().splitlines()
    assert lines[0] == "viewer/gl.js:3: [COUPLING] STRIDE_FLOATS: engine/mesh.py=8 != viewer/gl.js=7"
    assert lines[-1] == "1 errors (1 asserts checked)"
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import bb_test  # type: ignore[import-not-found]

    m = bb_test.RE_DIAG_COLON.match(lines[0])
    assert m and m.group("file") == "viewer/gl.js" and m.group("line") == "3"


def test_verify_couplings_same_set_pass_fail_and_missing(tmp_path: Path) -> None:
    _write(tmp_path / "api" / "schema.py", 'PAYLOAD = {\n    "id": 1,\n    "status": 2,\n}\n')
    _write(tmp_path / "ui" / "types.ts", "interface P {\n  status: number;\n  id?: number;\n}\n")
    same_set = {
        "name": "wire keys",
        "mode": "same_set",
        "sources": [
            {"file": "api/schema.py", "pattern": r'"(\w+)":'},
            {"file": "ui/types.ts", "pattern": r"^\s+(\w+)\??:"},
        ],
    }
    _write_couplings(tmp_path, [same_set])
    ok = _run_graph(tmp_path, "--verify-couplings")
    assert ok.returncode == 0 and "PASS [couplings | 1 asserts" in ok.stdout

    _write(tmp_path / "ui" / "types.ts", "interface P {\n  status: number;\n  id?: number;\n  extra: string;\n}\n")
    bad = _run_graph(tmp_path, "--verify-couplings")
    assert bad.returncode == 1
    assert bad.stdout.splitlines()[0] == (
        "ui/types.ts:4: [COUPLING] wire keys: api/schema.py=+{} != ui/types.ts=+{extra}"
    )

    missing = dict(same_set, sources=[*same_set["sources"], {"file": "gone.ts", "pattern": "x"}])
    _write_couplings(tmp_path, [missing])
    proc = _run_graph(tmp_path, "--verify-couplings")
    assert proc.returncode == 1
    assert "gone.ts:0: [COUPLING] wire keys: missing file" in proc.stdout


def test_verify_couplings_passive_only_and_legacy_impact_unchanged(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    proc = _run_graph(repo, "--verify-couplings")
    assert proc.returncode == 0
    assert proc.stdout.strip().startswith("PASS [couplings | 0 asserts (passive only) | ")
    impact = _run_graph(repo, "--impact", "core/schema.py")
    assert (
        "  - core/schema.py <-> web/types.ts [wire_contract] | JSON keys: id, amount_cents"
        in impact.stdout
    )
    assert "ADR:" not in impact.stdout  # no docs/adr -> zero output


def _adr(root: Path, name: str, status: str, touches: str, title: str, extra: int = 0) -> None:
    body = f"---\nstatus: {status}\n{touches}\ntitle: {title}\n---\nWhy: x\n" + "pad\n" * extra
    _write(root / "docs" / "adr" / name, body)


def test_impact_gated_adrs(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    _adr(repo, "0001-a.md", "active", "touches: [core/**/*.py]", "Schema is wire contract")
    _adr(repo, "0002-b.md", "superseded", "touches: [core/*]", "Old rule")
    _adr(repo, "0003-c.md", "active", "touches: [plugins/*]", "Plugin rule")
    _adr(repo, "0004-d.md", "active", "touches:\n  - core/schema.py", "Block list rule")
    _adr(repo, "0005-e.md", "active", "touches: [core/*]", "Third active (capped)")
    _adr(repo, "0000-long.md", "active", "touches: [core/*]", "Too long", extra=20)
    out = _run_graph(repo, "--impact", "core/schema.py").stdout
    adr_lines = [ln for ln in out.splitlines() if ln.startswith("ADR:")]
    assert adr_lines == [
        "ADR: docs/adr/0001-a.md \u2014 Schema is wire contract (active)",
        "ADR: docs/adr/0004-d.md \u2014 Block list rule (active)",
    ]
    assert len(out.strip().splitlines()) <= 34
    assert "ADR:" not in _run_graph(repo, "--impact", "services/standalone.py").stdout


def test_outline_small_file_skip(tmp_path: Path) -> None:
    _write(tmp_path / "small.py", "def f():\n    pass\n")
    proc = _run_graph(tmp_path, "--outline", "small.py")
    assert proc.returncode == 0
    assert proc.stdout.strip() == (
        "OUTLINE SKIPPED: small.py has 2 lines (<= 400) \u2014 view_file it directly."
    )


def test_outline_python_and_js(tmp_path: Path) -> None:
    py = ['"""Big module."""', "MAX_ITEMS = 50", "_cache = {}", ""]
    for c in range(4):
        py += [f"class Svc{c}(Base):", f'    """Service number {c} handles things."""']
        for m in range(6):
            py += [f"    def op{m}(self, x: int = 1) -> int:", '        """Do op."""']
            py += [f"        y = self.client.fetch(x, timeout=30, retries={k}, backoff=0.5)" for k in range(4)] + ["        return y", ""]
    for f in range(30):
        py += [f"async def helper{f}(a, *, b=None):"] + [f"    v{k} = await transport.request(a, payload=b, attempt={k})" for k in range(6)] + ["    return a", ""]
    _write(tmp_path / "big.py", "\n".join(py) + "\n")
    proc = _run_graph(tmp_path, "--outline", "big.py")
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    assert out.startswith(f"# OUTLINE big.py ({len(py)} lines) \u2014 READ-ONLY neighbor scouting.")
    assert "L2 MAX_ITEMS = 50" in out and "_cache" not in out
    assert "class Svc0(Base)  # Service number 0 handles things." in out
    assert "\n  L" in out and "def op5(self, x: int = 1) -> int" in out
    assert "async def helper29(a, *, b = None)" in out and "self.client" not in out
    assert len(out.encode()) < 0.25 * (tmp_path / "big.py").stat().st_size

    js = ["import { a } from './a';", "export const LIMIT = 10;", ""]
    for c in range(6):
        js += [f"export class View{c} {{"]
        for m in range(5):
            js += [f"  render{m}(ctx) {{", "    if (ctx) {"] + [f"      ctx.draw({k});" for k in range(10)]
            js += ["    }", "    return ctx;", "  }"]
        js += ["}", ""]
    js += ["function main() {", "  const local = 1;", "  return local;", "}"]
    _write(tmp_path / "app.js", "\n".join(js) + "\n")
    out_js = _run_graph(tmp_path, "--outline", "app.js").stdout
    assert out_js.startswith("# OUTLINE app.js (")
    for needle in ("L2 export const LIMIT = 10;", "L4 export class View0 {", "  render4(ctx) {", "function main() {"):
        assert needle in out_js
    assert "if (ctx)" not in out_js and "const local" not in out_js and "ctx.draw" not in out_js
    assert len(out_js.encode()) < 0.25 * (tmp_path / "app.js").stat().st_size


def test_multilang_js_ts_cpp_rust_impact_and_lock_check(tmp_path: Path) -> None:
    # JS / TS
    _write(tmp_path / "src" / "lib" / "math.ts", "export function clamp(x: number): number { return x; }\n")
    _write(tmp_path / "src" / "ui" / "chart.tsx", "import { clamp } from '../lib/math';\nexport function Chart() { return clamp(1); }\n")
    _write(tmp_path / "src" / "ui" / "gauge.tsx", "import { clamp } from '@/lib/math';\nexport const Gauge = () => clamp(2);\n")
    # C / C++
    _write(tmp_path / "include" / "vec.h", "struct Vec3 { float x, y, z; };\n")
    _write(tmp_path / "src" / "mesh.cpp", '#include "vec.h"\nvoid packMesh(Vec3 v) {}\n')
    # Rust
    _write(tmp_path / "crates" / "sim" / "src" / "kernel.rs", "pub fn step(dt: f32) -> f32 { dt }\n")
    _write(tmp_path / "crates" / "sim" / "src" / "lib.rs", "pub mod kernel;\nuse crate::kernel::step;\npub fn run() -> f32 { step(0.1) }\n")

    ts_imp = _run_graph(tmp_path, "--impact", "src/lib/math.ts")
    assert ts_imp.returncode == 0, ts_imp.stderr
    assert "src/ui/chart.tsx" in ts_imp.stdout and "src/ui/gauge.tsx" in ts_imp.stdout
    assert "clamp" in ts_imp.stdout

    lock = _run_graph(tmp_path, "--lock-check", "src/ui/chart.tsx", "--", "src/ui/gauge.tsx")
    assert lock.returncode == 0
    assert "src/lib/math.ts" in lock.stdout and "WRITE: W1 | READ-ONLY: W2" in lock.stdout

    cpp_imp = _run_graph(tmp_path, "--impact", "include/vec.h")
    assert cpp_imp.returncode == 0 and "src/mesh.cpp" in cpp_imp.stdout

    rs_imp = _run_graph(tmp_path, "--impact", "crates/sim/src/kernel.rs")
    assert rs_imp.returncode == 0 and "crates/sim/src/lib.rs" in rs_imp.stdout


def test_graduate_adr_creates_gated_adr_surfaced_by_impact(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    p1 = _run_graph(
        repo,
        "--graduate-adr", "Float32 stride is 8",
        "--why", "float64 doubled VRAM in Wave 2",
        "--rule", "Keep STRIDE_FLOATS=8 across core and web",
        "--touches", "core/*.py,web/types.ts",
    )
    assert p1.returncode == 0, p1.stderr
    assert "CREATED docs/adr/0001-float32-stride-is-8.md" in p1.stdout
    adr1 = repo / "docs" / "adr" / "0001-float32-stride-is-8.md"
    assert adr1.is_file() and len(adr1.read_text(encoding="utf-8").splitlines()) <= 15

    # Immediately surfaced by --impact on matching file, silent on non-matching
    imp = _run_graph(repo, "--impact", "core/schema.py").stdout
    assert "ADR: docs/adr/0001-float32-stride-is-8.md \u2014 Float32 stride is 8 (active)" in imp
    assert "ADR:" not in _run_graph(repo, "--impact", "services/standalone.py").stdout

    # Auto-increments sequence number to 0002
    p2 = _run_graph(repo, "--graduate-adr", "Second scar", "--touches", "services/*")
    assert p2.returncode == 0 and "CREATED docs/adr/0002-second-scar.md" in p2.stdout


def test_flat_dir_sibling_and_sys_path_unique_stem_without_false_collisions(tmp_path: Path) -> None:
    # Flat scripts/ dir (no __init__.py): scripts/a.py imports scripts/b.py directly
    _write(tmp_path / "scripts" / "b.py", "def helper() -> int:\n    return 7\n")
    _write(
        tmp_path / "scripts" / "a.py",
        "import math\nimport b\n\ndef run() -> int:\n    return int(math.fabs(b.helper()))\n",
    )
    # Package dir WITH __init__.py: bare `import pkg_peer` in Python 3 must NOT create a sibling edge
    _write(tmp_path / "pkg" / "__init__.py", "")
    _write(tmp_path / "pkg" / "pkg_peer.py", "X = 1\n")
    _write(tmp_path / "pkg" / "pkg_mod.py", "import pkg_peer\n")
    # Non-root module with stdlib stem `math` + duplicate `utils.py` stems -> 0 false edges
    _write(tmp_path / "vendor_like" / "math.py", "PI = 3.14\n")
    _write(tmp_path / "alpha" / "utils.py", "U = 1\n")
    _write(tmp_path / "beta" / "utils.py", "U = 2\n")
    # Test file modifying sys.path and importing unique stem `a` + stdlib `math` + duplicate `utils`
    _write(
        tmp_path / "tests" / "test_a.py",
        "import math\nimport sys\nsys.path.insert(0, 'scripts')\nimport a\nimport utils\n\n"
        "def test_run() -> None:\n    assert a.run() == 7\n",
    )

    imp_b = _run_graph(tmp_path, "--impact", "scripts/b.py")
    assert imp_b.returncode == 0, imp_b.stderr
    assert "scripts/a.py" in imp_b.stdout
    # 2-hop test oracle: scripts/b.py <- scripts/a.py <- tests/test_a.py
    assert "1 2-hop test oracle(s)" in imp_b.stdout

    imp_a = _run_graph(tmp_path, "--impact", "scripts/a.py")
    assert imp_a.returncode == 0, imp_a.stderr
    assert "tests/test_a.py" in imp_a.stdout

    # 0 false edges for stdlib `math`, duplicate `utils.py`, or bare import inside __init__.py package
    for non_caller_target in ("vendor_like/math.py", "alpha/utils.py", "beta/utils.py", "pkg/pkg_peer.py"):
        out = _run_graph(tmp_path, "--impact", non_caller_target).stdout
        assert "1-Hop AST Consumers (0 files):" in out, f"Unexpected false edge on {non_caller_target}:\n{out}"

    cache = json.loads((tmp_path / ".blackbox" / "graph_cache.json").read_text(encoding="utf-8"))
    assert cache["version"] == 3
    assert cache["files"]["tests/test_a.py"]["touches_sys_path"] is True
    assert cache["files"]["scripts/a.py"]["touches_sys_path"] is False


def test_topology_footer_line_cap_with_adrs_and_envelopes(tmp_path: Path) -> None:
    # Target with > 25 public signatures, > 25 non-collapsed callers, couplings, and 2 active ADRs
    funcs = "\n".join(f"def fn_{i:02d}(x: int) -> int:\n    return x + {i}\n" for i in range(30))
    _write(tmp_path / "core" / "__init__.py", "")
    _write(tmp_path / "core" / "hub.py", funcs)
    for i in range(28):
        _write(tmp_path / f"mod_{i:02d}" / "caller.py", f"from core.hub import fn_{i:02d}\n")
    _write(tmp_path / "tests" / "test_caller0.py", "from mod_00 import caller\n\ndef test_c():\n    assert caller\n")
    _write(
        tmp_path / ".agents" / "couplings.json",
        json.dumps(
            {
                "version": 1,
                "couplings": [
                    {"source": "core/hub.py", "target": "ui/client.ts", "kind": "rpc", "contract": "v1"},
                ],
            }
        ),
    )
    _adr(tmp_path, "0001-hub.md", "active", "touches: [core/*.py]", "Hub contract")
    _adr(tmp_path, "0002-hub2.md", "active", "touches: [core/hub.py]", "Hub invariant")
    _adr(tmp_path, "0003-hub3.md", "active", "touches: [core/**]", "Capped third")

    proc = _run_graph(tmp_path, "--impact", "core/hub.py")
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert len(lines) <= 34
    topo_lines = [ln for ln in lines if ln.startswith("Topology:")]
    assert len(topo_lines) == 1
    assert "ADR" not in topo_lines[0]
    assert (
        topo_lines[0]
        == "Topology: 1 target(s), 28 caller(s) (chokepoint), 1 2-hop test oracle(s) -> DIRECT_IF_INTERNAL | TASK0_THEN_FANOUT_IF_SIGNATURE_CHANGES"
    )
    assert lines[-3] == topo_lines[0]
    assert [ln for ln in lines if "ADR" in ln] == [
        "ADR: docs/adr/0001-hub.md \u2014 Hub contract (active)",
        "ADR: docs/adr/0002-hub2.md \u2014 Hub invariant (active)",
    ]

    # Envelope 1: 0 test oracles -> WAVE0_ADD_ORACLE_THEN_EDIT
    _write(tmp_path / "scripts" / "untested.py", "def main() -> int:\n    return 0\n")
    out_untested = _run_graph(tmp_path, "--impact", "scripts/untested.py").stdout
    assert "Topology: 1 target(s), 0 caller(s), 0 2-hop test oracle(s) -> WAVE0_ADD_ORACLE_THEN_EDIT" in out_untested

    # Envelope 2: subprocess-tested CLI script (0 AST callers, stem-matched test_<stem>.py) -> DIRECT_SURGERY
    _write(tmp_path / "scripts" / "solo_cli.py", "def main() -> int:\n    return 0\n")
    _write(tmp_path / "tests" / "test_solo_cli.py", "import subprocess\n\ndef test_cli():\n    assert subprocess\n")
    out_solo = _run_graph(tmp_path, "--impact", "scripts/solo_cli.py").stdout
    assert "Topology: 1 target(s), 0 caller(s), 1 2-hop test oracle(s) -> DIRECT_SURGERY" in out_solo


def test_three_way_lock_check_clean_and_shared_chokepoints(tmp_path: Path) -> None:
    _write(tmp_path / "core" / "__init__.py", "")
    _write(tmp_path / "core" / "shared.py", "def common() -> int:\n    return 1\n")
    _write(tmp_path / "core" / "pair_only.py", "def pair() -> int:\n    return 2\n")
    _write(tmp_path / "w1" / "mod1.py", "from core.shared import common\n")
    _write(tmp_path / "w2" / "mod2.py", "from core.shared import common\nfrom core.pair_only import pair\n")
    _write(tmp_path / "w3" / "mod3.py", "from core.shared import common\nfrom core.pair_only import pair\n")
    _write(tmp_path / "solo" / "s1.py", "X = 1\n")
    _write(tmp_path / "solo" / "s2.py", "X = 2\n")
    _write(tmp_path / "solo" / "s3.py", "X = 3\n")

    # 3-way CLEAN
    clean = _run_graph(
        tmp_path, "--lock-check", "solo/s1.py", "--", "solo/s2.py", "--", "solo/s3.py"
    )
    assert clean.returncode == 0, clean.stderr
    assert clean.stdout.strip().splitlines() == [
        "LOCK-CHECK: CLEAN (disjoint scopes, 0 shared 1-hop chokepoints)",
        "  W1 (1): solo/s1.py",
        "  W2 (1): solo/s2.py",
        "  W3 (1): solo/s3.py",
    ]

    # 3-way CHOKEPOINTS DETECTED: core/shared.py shared by W1,W2,W3; core/pair_only.py shared by W2,W3
    choke = _run_graph(
        tmp_path, "--lock-check", "w1/mod1.py", "--", "w2/mod2.py", "--", "w3/mod3.py"
    )
    assert choke.returncode == 0, choke.stderr
    assert "LOCK-CHECK: CHOKEPOINTS DETECTED" in choke.stdout
    assert "  - core/shared.py  => Lock: WRITE: W1 | READ-ONLY: W2, W3" in choke.stdout
    assert "  - core/pair_only.py  => Lock: WRITE: W2 | READ-ONLY: W3" in choke.stdout

