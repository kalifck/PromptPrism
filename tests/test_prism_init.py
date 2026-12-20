"""Self-tests for prism_init.py (dry-run, non-destructive preservation, global rule)."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
import prism_init  # noqa: E402


def test_dry_run_makes_zero_filesystem_changes(tmp_path: Path) -> None:
    target = tmp_path / "fresh_workspace"
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "prism_init.py"), "--target", str(target), "--dry-run"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    assert "[DRY-RUN]" in proc.stdout
    assert not target.exists()


def test_non_destructive_preserves_existing_agents_and_founder_dna(tmp_path: Path) -> None:
    target = tmp_path / "existing_repo"
    target.mkdir()

    existing_agents = "# My Custom Project AGENTS.md\nDO NOT OVERWRITE ME.\n"
    existing_dna = "# My Custom Founder DNA\nKeep this untouched.\n"
    existing_gitignore = "dist/\n*.pyc"

    (target / "AGENTS.md").write_text(existing_agents, encoding="utf-8")
    (target / ".agents").mkdir(parents=True)
    (target / ".agents" / "founder_dna.md").write_text(existing_dna, encoding="utf-8")
    (target / ".gitignore").write_text(existing_gitignore, encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "prism_init.py"), "--target", str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr

    # Existing project files preserved verbatim
    assert (target / "AGENTS.md").read_text(encoding="utf-8") == existing_agents
    assert (target / ".agents" / "founder_dna.md").read_text(encoding="utf-8") == existing_dna

    # Deterministic kit files installed
    assert (target / ".agents" / "agents" / "prompt-prism.md").is_file()
    assert (target / ".agents" / "agents" / "scout-medic.md").is_file()
    assert (target / ".agents" / "skills" / "baton" / "SKILL.md").is_file()
    assert (target / "scripts" / "repo_graph.py").is_file()
    assert (target / "scripts" / "bb_test.py").is_file()
    assert (target / "scripts" / "prism_gain.py").is_file()

    # Missing scaffolds created
    assert (target / ".agents" / "couplings.json").is_file()
    assert (target / ".blackbox" / "BATON.md").is_file()

    # .gitignore updated cleanly with .blackbox/ (and idempotent on re-run)
    gi_after = (target / ".gitignore").read_text(encoding="utf-8")
    assert ".blackbox/" in gi_after
    assert "dist/" in gi_after

    # Customize scripts/bb_test.py and verify --force-scripts behavior
    custom_marker = "# custom user patch\n"
    (target / "scripts" / "bb_test.py").write_text(custom_marker, encoding="utf-8")

    prism_init.install_workspace(target, force_scripts=False)
    assert (target / "scripts" / "bb_test.py").read_text(encoding="utf-8") == custom_marker
    assert (target / ".gitignore").read_text(encoding="utf-8").count(".blackbox/") == 1

    prism_init.install_workspace(target, force_scripts=True)
    assert (target / "scripts" / "bb_test.py").read_text(encoding="utf-8") != custom_marker
    # Even with --force-scripts, AGENTS.md and founder_dna.md are NEVER overwritten
    assert (target / "AGENTS.md").read_text(encoding="utf-8") == existing_agents
    assert (target / ".agents" / "founder_dna.md").read_text(encoding="utf-8") == existing_dna


def test_install_global_rule_never_touches_global_agents_md(tmp_path: Path) -> None:
    target = tmp_path / "repo"
    fake_home = tmp_path / "fake_home"
    global_agents = fake_home / ".gemini" / "AGENTS.md"
    global_agents.parent.mkdir(parents=True)
    sentinel = "# User Global AGENTS.md — MUST NOT BE TOUCHED\n"
    global_agents.write_text(sentinel, encoding="utf-8")

    # Dry-run with global rule writes nothing
    prism_init.install_workspace(
        target, install_global_rule=True, dry_run=True, home_dir=fake_home
    )
    dst_rule = fake_home / ".gemini" / "config" / "rules" / "context-hygiene.md"
    assert not dst_rule.exists()

    # Real run installs only context-hygiene.md, leaving ~/.gemini/AGENTS.md untouched
    prism_init.install_workspace(
        target, install_global_rule=True, dry_run=False, home_dir=fake_home
    )
    assert dst_rule.is_file()
    assert "trigger: always_on" in dst_rule.read_text(encoding="utf-8")
    assert global_agents.read_text(encoding="utf-8") == sentinel


def test_with_ui_is_strictly_opt_in(tmp_path: Path) -> None:
    cli_only = tmp_path / "cli_only_repo"
    prism_init.install_workspace(cli_only)
    # Default install creates zero MCP plugin files (0 MCP schema tokens)
    assert not (cli_only / ".agents" / "plugins" / "prism-telemetry-ui").exists()

    # --with-ui --dry-run writes nothing
    ui_dry = tmp_path / "ui_dry_repo"
    prism_init.install_workspace(ui_dry, with_ui=True, dry_run=True)
    assert not ui_dry.exists()

    # --with-ui installs the complete MCP App plugin bundle
    ui_repo = tmp_path / "ui_repo"
    prism_init.install_workspace(ui_repo, with_ui=True)
    plugin_dst = ui_repo / ".agents" / "plugins" / "prism-telemetry-ui"
    assert (plugin_dst / "plugin.json").is_file()
    assert (plugin_dst / "mcp_config.json").is_file()
    assert (plugin_dst / "server.py").is_file()
    assert (plugin_dst / "ui" / "dashboard.html").is_file()

    # Verify installed server.py executes cleanly against the installed workspace
    proc = subprocess.run(
        [sys.executable, str(plugin_dst / "server.py"), "--workspace-root", str(ui_repo)],
        input='{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"open_prism_telemetry","arguments":{}}}\n',
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert '"Hard Measured Runway' in proc.stdout or "Hard Measured Runway" in proc.stdout
