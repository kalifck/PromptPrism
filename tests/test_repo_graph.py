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
