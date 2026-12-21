"""Self-tests for prism_init.py (dry-run, non-destructive preservation, global rule, hooks)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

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


def _clean_guard_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PRISM_BB_ACTIVE", None)
    env["PRISM_METRICS"] = "0"
    if extra:
        env.update(extra)
    return env


def _run_guard(
    guard_path: Path,
    harness: str,
    payload: str | dict[str, object],
    *,
    cwd: Path,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    stdin_text = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(guard_path), "--harness", harness],
        input=stdin_text,
        cwd=str(cwd),
        env=_clean_guard_env(extra_env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )


def test_with_hooks_is_strictly_opt_in_and_honors_dry_run(tmp_path: Path) -> None:
    cli_only = tmp_path / "cli_only"
    prism_init.install_workspace(cli_only)
    assert not (cli_only / ".agents" / "hooks").exists()
    assert not (cli_only / ".opencode").exists()
    assert not (cli_only / ".claude").exists()
    assert not (cli_only / ".cursor").exists()

    dry_target = tmp_path / "hooks_dry"
    proc_dry = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "prism_init.py"),
            "--target",
            str(dry_target),
            "--with-hooks",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc_dry.returncode == 0, proc_dry.stderr
    assert "[DRY-RUN]" in proc_dry.stdout
    assert not dry_target.exists()

    hooked = tmp_path / "hooked_repo"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "prism_init.py"),
            "--target",
            str(hooked),
            "--with-hooks",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr

    assert (hooked / ".agents" / "hooks" / "prism_guard.py").is_file()
    assert (hooked / ".opencode" / "plugins" / "prism-guard.js").is_file()

    expected_py = "python" if os.name == "nt" else "python3"
    claude_cfg = json.loads((hooked / ".claude" / "settings.json").read_text(encoding="utf-8"))
    pre_tool = claude_cfg["hooks"]["PreToolUse"]
    assert len(pre_tool) == 1
    assert pre_tool[0]["matcher"] == "Bash"
    assert pre_tool[0]["hooks"][0]["type"] == "command"
    assert (
        pre_tool[0]["hooks"][0]["command"]
        == f"{expected_py} .agents/hooks/prism_guard.py --harness claude"
    )

    cursor_cfg = json.loads((hooked / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
    assert cursor_cfg["version"] == 1
    before_shell = cursor_cfg["hooks"]["beforeShellExecution"]
    assert len(before_shell) == 1
    assert (
        before_shell[0]["command"]
        == f"{expected_py} .agents/hooks/prism_guard.py --harness cursor"
    )


def test_with_hooks_non_destructive_merge_idempotency_and_malformed_json(tmp_path: Path) -> None:
    repo = tmp_path / "existing_hooks_repo"
    (repo / ".claude").mkdir(parents=True)
    (repo / ".cursor").mkdir(parents=True)

    existing_claude = {
        "model": "claude-sonnet",
        "permissions": {"allow": ["Read"]},
        "hooks": {
            "PostToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": "echo post"}]}],
            "PreToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [{"type": "command", "command": "echo existing-claude-guard"}],
                }
            ],
        },
    }
    existing_cursor = {
        "version": 1,
        "customFlag": True,
        "hooks": {
            "afterFileEdit": [{"command": "echo after-edit"}],
            "beforeShellExecution": [{"command": "echo existing-cursor-guard"}],
        },
    }
    (repo / ".claude" / "settings.json").write_text(
        json.dumps(existing_claude, indent=2), encoding="utf-8"
    )
    (repo / ".cursor" / "hooks.json").write_text(
        json.dumps(existing_cursor, indent=2), encoding="utf-8"
    )

    prism_init.install_workspace(repo, with_hooks=True)

    merged_claude = json.loads((repo / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert merged_claude["model"] == "claude-sonnet"
    assert merged_claude["permissions"] == {"allow": ["Read"]}
    assert merged_claude["hooks"]["PostToolUse"] == existing_claude["hooks"]["PostToolUse"]
    assert len(merged_claude["hooks"]["PreToolUse"]) == 2
    assert merged_claude["hooks"]["PreToolUse"][0] == existing_claude["hooks"]["PreToolUse"][0]
    assert "prism_guard.py" in merged_claude["hooks"]["PreToolUse"][1]["hooks"][0]["command"]

    merged_cursor = json.loads((repo / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
    assert merged_cursor["version"] == 1
    assert merged_cursor["customFlag"] is True
    assert merged_cursor["hooks"]["afterFileEdit"] == existing_cursor["hooks"]["afterFileEdit"]
    assert len(merged_cursor["hooks"]["beforeShellExecution"]) == 2
    assert (
        merged_cursor["hooks"]["beforeShellExecution"][0]
        == existing_cursor["hooks"]["beforeShellExecution"][0]
    )
    assert "prism_guard.py" in merged_cursor["hooks"]["beforeShellExecution"][1]["command"]

    # Re-run must be idempotent (no duplicate prism_guard.py entries)
    second_actions = prism_init.install_workspace(repo, with_hooks=True)
    by_path = {Path(item["path"]).name: item["action"] for item in second_actions}
    assert by_path["settings.json"] == "UNCHANGED"
    assert by_path["hooks.json"] == "UNCHANGED"

    after_rerun_claude = json.loads(
        (repo / ".claude" / "settings.json").read_text(encoding="utf-8")
    )
    after_rerun_cursor = json.loads((repo / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
    assert len(after_rerun_claude["hooks"]["PreToolUse"]) == 2
    assert len(after_rerun_cursor["hooks"]["beforeShellExecution"]) == 2

    # Malformed existing JSON files are skipped cleanly and preserved verbatim
    bad_repo = tmp_path / "malformed_hooks_repo"
    (bad_repo / ".claude").mkdir(parents=True)
    (bad_repo / ".cursor").mkdir(parents=True)
    raw_bad = "{not valid json\n"
    (bad_repo / ".claude" / "settings.json").write_text(raw_bad, encoding="utf-8")
    (bad_repo / ".cursor" / "hooks.json").write_text(raw_bad, encoding="utf-8")

    bad_actions = prism_init.install_workspace(bad_repo, with_hooks=True)
    bad_by_name = {Path(item["path"]).name: item["action"] for item in bad_actions}
    assert bad_by_name["settings.json"] == "SKIP"
    assert bad_by_name["hooks.json"] == "SKIP"
    assert (bad_repo / ".claude" / "settings.json").read_text(encoding="utf-8") == raw_bad
    assert (bad_repo / ".cursor" / "hooks.json").read_text(encoding="utf-8") == raw_bad
    assert (bad_repo / ".agents" / "hooks" / "prism_guard.py").is_file()
    assert (bad_repo / ".opencode" / "plugins" / "prism-guard.js").is_file()


def test_prism_guard_blocks_bare_runners_claude_and_cursor(tmp_path: Path) -> None:
    ws = tmp_path / "guarded_ws"
    prism_init.install_workspace(ws, with_hooks=True)
    guard = ws / ".agents" / "hooks" / "prism_guard.py"

    blocked_commands = [
        "pytest",
        "pytest tests/test_demo.py -q",
        "python -m pytest tests/",
        "python3 -u -m pytest",
        "py -3 -m pytest",
        'FOO=1 BAR="a b" uv run pytest tests/',
        "env -u DEBUG python -m mypy src/",
        "npm test",
        "npm run test",
        "tsc --noEmit",
        "npx --yes tsc --noEmit",
        "ruff check .",
        "mypy src/",
        "npx pyright",
        "cd sub && pytest",
        "echo ok; ruff check .",
        "false || mypy src/",
        "pytest | head -n 20",
        r".\.venv\Scripts\pytest.exe tests/",
    ]
    for cmd in blocked_commands:
        proc = _run_guard(
            guard,
            "claude",
            {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(ws)},
            cwd=ws,
        )
        assert proc.returncode == 2, f"Expected Claude block for {cmd!r}, got rc={proc.returncode}"
        assert proc.stdout == ""
        err_lines = proc.stderr.strip().splitlines()
        assert len(err_lines) == 1
        assert "scripts/bb_test.py" in err_lines[0]

    for payload in (
        {"command": "pytest tests/", "cwd": str(ws)},
        {"command": "ruff check .", "workspace_roots": [str(ws)]},
    ):
        proc = _run_guard(guard, "cursor", payload, cwd=ws)
        assert proc.returncode == 0, proc.stderr
        assert proc.stderr == ""
        out_lines = proc.stdout.strip().splitlines()
        assert len(out_lines) == 1
        parsed = json.loads(out_lines[0])
        assert parsed["permission"] == "deny"
        assert parsed["user_message"]
        assert "scripts/bb_test.py" in parsed["agent_message"]


def test_prism_guard_allows_bypass_safe_commands_and_missing_bb_test(tmp_path: Path) -> None:
    ws = tmp_path / "allowed_ws"
    prism_init.install_workspace(ws, with_hooks=True)
    guard = ws / ".agents" / "hooks" / "prism_guard.py"

    # PRISM_BB_ACTIVE=1 bypasses immediately for both harnesses
    for harness, payload in (
        ("claude", {"tool_name": "Bash", "tool_input": {"command": "pytest"}, "cwd": str(ws)}),
        ("cursor", {"command": "pytest", "cwd": str(ws)}),
    ):
        proc = _run_guard(
            guard,
            harness,
            payload,
            cwd=ws,
            extra_env={"PRISM_BB_ACTIVE": "1"},
        )
        assert proc.returncode == 0
        assert proc.stdout == ""
        assert proc.stderr == ""

    allowed_commands = [
        "python scripts/bb_test.py",
        'python scripts/bb_test.py --cmd "pytest -q"',
        'python scripts/bb_test.py --kind lint --cmd "ruff check ."',
        "pytest --version",
        "pytest --help",
        "python -m pytest --version",
        "ruff --version",
        "mypy --help",
        "tsc --version",
        "pyright --version",
        "npm test -- --help",
        "echo pytest",
        'git commit -m "fix pytest && ruff"',
        "npm install",
        'python -c "import pytest; print(1)"',
    ]
    for cmd in allowed_commands:
        proc = _run_guard(
            guard,
            "claude",
            {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(ws)},
            cwd=ws,
        )
        assert proc.returncode == 0, f"Unexpected block for {cmd!r}: {proc.stderr}"
        assert proc.stdout == ""
        assert proc.stderr == ""

    # Non-shell tool and empty/malformed payloads exit 0 cleanly
    for raw_payload in (
        {"tool_name": "Read", "tool_input": {"command": "pytest"}, "cwd": str(ws)},
        "",
        "   \n",
        "{malformed json",
        "[]",
    ):
        proc = _run_guard(guard, "claude", raw_payload, cwd=ws)
        assert proc.returncode == 0
        assert proc.stdout == ""
        assert proc.stderr == ""

    # Missing scripts/bb_test.py in workspace cwd bypasses even if launched from REPO_ROOT
    empty_ws = tmp_path / "no_bb_test_ws"
    empty_ws.mkdir()
    proc_explicit_cwd = _run_guard(
        guard,
        "claude",
        {"tool_name": "Bash", "tool_input": {"command": "pytest"}, "cwd": str(empty_ws)},
        cwd=REPO_ROOT,
    )
    assert proc_explicit_cwd.returncode == 0
    assert proc_explicit_cwd.stderr == ""

    proc_proc_cwd = _run_guard(
        guard,
        "cursor",
        {"command": "pytest"},
        cwd=empty_ws,
    )
    assert proc_proc_cwd.returncode == 0
    assert proc_proc_cwd.stdout == ""


def test_opencode_prism_guard_js_syntax_and_behavior(tmp_path: Path) -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node not available in PATH")

    js_template = REPO_ROOT / "templates" / "hooks" / "opencode-prism-guard.js"
    syntax_proc = subprocess.run(
        [node_bin, "--input-type=module", "--check"],
        input=js_template.read_text(encoding="utf-8"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert syntax_proc.returncode == 0, syntax_proc.stderr

    ws = tmp_path / "opencode_ws"
    prism_init.install_workspace(ws, with_hooks=True)
    empty_ws = tmp_path / "opencode_empty_ws"
    empty_ws.mkdir()

    plugin_path = ws / ".opencode" / "plugins" / "prism-guard.js"
    driver = r"""
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const [pluginPath, wsDir, emptyDir] = process.argv.slice(1);
const mod = await import(pathToFileURL(pluginPath).href);
const hooks = await mod.default({ directory: wsDir });
const before = hooks["tool.execute.before"];
assert.equal(typeof before, "function");

for (const cmd of [
  "pytest",
  "python -m pytest tests/",
  "FOO=1 uv run pytest",
  "npm test",
  "npx tsc --noEmit",
  "ruff check .",
  "mypy src/",
  "pyright",
  "cd sub && pytest",
]) {
  await assert.rejects(
    () => before({ tool: "bash" }, { args: { command: cmd } }),
    /scripts\/bb_test\.py/,
    `expected block for ${cmd}`
  );
}

for (const cmd of [
  'python scripts/bb_test.py --cmd "pytest -q"',
  "pytest --version",
  "pytest --help",
  "echo pytest",
  'git commit -m "pytest && ruff"',
]) {
  await before({ tool: "bash" }, { args: { command: cmd } });
}

await before({ tool: "read" }, { args: { command: "pytest" } });

const emptyHooks = await mod.default({ directory: emptyDir });
await emptyHooks["tool.execute.before"]({ tool: "bash" }, { args: { command: "pytest" } });

process.env.PRISM_BB_ACTIVE = "1";
await before({ tool: "bash" }, { args: { command: "pytest" } });
"""
    run_proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", driver, str(plugin_path), str(ws), str(empty_ws)],
        env=_clean_guard_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert run_proc.returncode == 0, run_proc.stderr
