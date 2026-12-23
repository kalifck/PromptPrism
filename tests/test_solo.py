"""Regression checks for quota-conscious routing, migration and bounded reads."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import prism_init
import prism_gain


def run(root, script, *args):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / script), "--root", str(root), *args],
                          cwd=root, capture_output=True, timeout=30)


def test_no_automatic_routing():
    paths = ["templates/AGENTS.template.md", "templates/rules/context-hygiene.md",
             "agents/cursor-codex/prompt-prism.mdc", "agents/claude-code/prompt-prism.md",
             "agents/opencode/prism.md", "agents/opencode/scout-medic.md",
             "agents/antigravity/agents/prompt-prism.md", "agents/antigravity/agents/scout-medic.md"]
    for rel in paths:
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "SOLO" in text and "[DUO]" in text, rel
        for old in ("Pin **1 warm", "Delegate 5+", "spawn fresh", "re-spawn recommended",
                    "TASK0_THEN_FANOUT", "Invoke via @prism on"):
            assert old not in text, rel
        if "scout-medic" not in rel:
            assert "zero helpers" in text and "isola" in text
    assert json.loads((ROOT / "agents/antigravity/plugin.json").read_text())["version"] == "2.4.0"


def test_migration_is_opt_in_and_preserves_custom_bytes(tmp_path):
    path = tmp_path / "AGENTS.md"
    legacy = "- **Bypass & Team:** 5+ @scout-medic pin **1 warm @prompt-prism**. Team: My team\r\n"
    protected = "<!-- @HITL_OVERRIDE:START -->\r\n" + legacy + "<!-- @HITL_OVERRIDE:END -->\r\n"
    original = ("# My Project\r\n" + legacy + protected + "Custom rules\r\n").encode()
    path.write_bytes(original)
    prism_init.install_workspace(tmp_path, migrate_solo=True, dry_run=True)
    assert path.read_bytes() == original and not (tmp_path / ".blackbox").exists()
    prism_init.install_workspace(tmp_path)
    assert path.read_bytes() == original
    prism_init.install_workspace(tmp_path, migrate_solo=True)
    migrated = path.read_bytes()
    assert b"SOLO" in migrated and b"Team:** My team" in migrated
    assert protected.encode() in migrated and b"Custom rules\r\n" in migrated
    assert next((tmp_path / ".blackbox").glob("AGENTS.before-solo-*")).read_bytes() == original
    prism_init.install_workspace(tmp_path, migrate_solo=True)
    assert path.read_bytes() == migrated


def test_context_and_slice(tmp_path):
    (tmp_path / "one.py").write_text(
        "class One:\n    @staticmethod\n    def render():\n        return 1\n"
        "class Two:\n    def render(self):\n        return 2\n", encoding="utf-8")
    (tmp_path / "test_one.py").write_text("from one import One\n", encoding="utf-8")
    query = "one.py::One.render"
    graph = "repo_graph.py"
    a = run(tmp_path, graph, "--context", query)
    assert a.returncode == 0 and b"test_one.py" in a.stdout and b"Topology:" in a.stdout
    assert b"@staticmethod" in a.stdout and b"return 2" not in a.stdout
    assert run(tmp_path, graph, "--slice", "one.py::render").returncode == 2
    assert run(tmp_path, graph, "--slice", "one.py::9-20").returncode == 2
    assert run(tmp_path, graph, "--slice", str(ROOT / "prism_init.py") + "::main").returncode == 2
    js = "class View {\n  draw() {\n    return 'ok';\n  }\n  skip() {}\n}\n"
    (tmp_path / "ui.js").write_text(js, encoding="utf-8")
    b = run(tmp_path, graph, "--slice", "ui.js::draw")
    assert b.returncode == 0 and b"L2-4" in b.stdout and b"skip" not in b.stdout
    (tmp_path / "big.py").write_text("# " + chr(0x20ac) * 4096, encoding="utf-8")
    c = run(tmp_path, graph, "--slice", "big.py::1-1", "--max-bytes", "512")
    assert c.returncode == 0 and len(c.stdout) <= 512 and "truncated" in c.stdout.decode()
    assert run(tmp_path, graph, "--context", query).stdout == a.stdout
    assert run(tmp_path, "prism_gain.py", "--record-helper").returncode == 0
    metrics = prism_gain.compute_metrics([("ws", prism_gain.default_db_path(tmp_path))])
    usage = metrics["context_usage"]
    assert usage["reported_helpers"] == usage["repeated_packets"] == 1
    assert usage["repeated_bytes"] == len(a.stdout)
    assert usage["emitted_bytes"] == 2 * len(a.stdout) + len(b.stdout) + len(c.stdout)


def test_changed_chain_forwards_selected_tests_as_argv(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "bb_test.json").write_text(
        json.dumps({"cmd": "echo unrelated && echo success"}), encoding="utf-8")
    folder = tmp_path / "new tests"
    folder.mkdir()
    path = folder / "test_new.py"
    path.write_text("def test_mark():\n    assert False\n", encoding="utf-8")
    proc = run(tmp_path, "bb_test.py", "--changed")
    assert proc.returncode and b"test_mark" in proc.stdout, proc.stdout
    proc = run(tmp_path, "bb_test.py", "--changed", "-k", "test_mark")
    assert proc.returncode and b"test_mark" in proc.stdout
    assert run(tmp_path, "bb_test.py", "--changed-base", "bogus-revision").returncode == 2


def test_migration_leaves_custom_routing_prose(tmp_path):
    path = tmp_path / "AGENTS.md"
    custom = "- **3-Gate Auto-Bypass & Warm Cache:** Project-specific note"
    path.write_text(custom + "\n" + prism_init._LEGACY_DISPATCH[0] + " Keep my exception.\n",
                    encoding="utf-8")
    prism_init.install_workspace(tmp_path, migrate_solo=True)
    result = path.read_text(encoding="utf-8")
    assert result.startswith(custom + "\n- Keep my exception.\n")
    assert "SOLO" in result and "Pin **1 warm" not in result
