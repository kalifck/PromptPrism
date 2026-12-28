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

    # Deterministic v3 kit files installed
    assert (target / ".agents" / "agents" / "arch-watchdog.md").is_file()
    assert (target / ".agents" / "agents" / "diff-falsifier.md").is_file()
    assert (target / ".agents" / "skills" / "baton" / "SKILL.md").is_file()
    assert (target / ".agents" / "skills" / "prism-loop" / "SKILL.md").is_file()
    assert (target / "scripts" / "repo_graph.py").is_file()
    assert (target / "scripts" / "bb_test.py").is_file()
    assert (target / "scripts" / "prism_gain.py").is_file()
    assert (target / "scripts" / "prism_gate.py").is_file()
    assert (target / "scripts" / "prism_packet.py").is_file()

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


def test_install_creates_zero_mcp_plugin_files(tmp_path: Path) -> None:
    cli_only = tmp_path / "cli_only_repo"
    prism_init.install_workspace(cli_only)
    assert not (cli_only / ".agents" / "plugins" / "prism-telemetry-ui").exists()


def test_global_plugin_install_uninstall_and_workspace_dedup(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    # Seed legacy loose files & retired telemetry UI
    for rel in (
        ".gemini/config/rules/context-hygiene.md",
        ".gemini/config/skills/baton/SKILL.md",
        ".gemini/antigravity/skills/baton/SKILL.md",
        ".gemini/config/plugins/prism-telemetry-ui/plugin.json",
    ):
        p = fake_home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("legacy\n", encoding="utf-8")

    prism_init.install_global_plugin(home_dir=fake_home)
    proot = fake_home / ".gemini" / "config" / "plugins" / "prompt-prism"
    assert (proot / "plugin.json").is_file()
    assert (proot / "hooks.json").is_file()
    assert (proot / "hooks" / "prism_guard.py").is_file()
    assert (proot / "rules" / "context-hygiene.md").is_file()
    assert (proot / "agents" / "arch-watchdog.md").is_file()
    assert (proot / "agents" / "diff-falsifier.md").is_file()
    assert (proot / "skills" / "prism-loop" / "SKILL.md").is_file()
    assert (proot / "skills" / "baton" / "resources" / "BATON.template.md").is_file()
    # Legacy loose files & telemetry UI cleaned up
    assert not (fake_home / ".gemini" / "config" / "rules" / "context-hygiene.md").exists()
    assert not (fake_home / ".gemini" / "config" / "skills" / "baton").exists()
    assert not (fake_home / ".gemini" / "antigravity" / "skills" / "baton").exists()
    assert not (fake_home / ".gemini" / "config" / "plugins" / "prism-telemetry-ui").exists()

    # Uninstall removes unified global plugin cleanly
    prism_init.uninstall_global(home_dir=fake_home)
    assert not proot.exists()

    # --clean-workspace-duplicates removes v2.4 shadows but preserves custom plugins/rules/scripts
    ws = tmp_path / "ws"
    for rel in (
        ".agents/agents/prompt-prism.md",
        ".agents/agents/scout-medic.md",
        ".agents/skills/baton/SKILL.md",
        ".agents/plugins/prism-telemetry-ui/plugin.json",
        ".agents/plugins/slicercraft-team/plugin.json",
        ".agents/rules/slicer-core-physics.md",
        ".agents/couplings.json",
        "scripts/bb_test.py",
    ):
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n", encoding="utf-8")

    prism_init.clean_workspace_duplicates(ws)
    assert not (ws / ".agents" / "agents" / "prompt-prism.md").exists()
    assert not (ws / ".agents" / "agents" / "scout-medic.md").exists()
    assert not (ws / ".agents" / "skills" / "baton").exists()
    assert not (ws / ".agents" / "plugins" / "prism-telemetry-ui").exists()
    assert (ws / ".agents" / "plugins" / "slicercraft-team" / "plugin.json").is_file()
    assert (ws / ".agents" / "rules" / "slicer-core-physics.md").is_file()
    assert (ws / ".agents" / "couplings.json").is_file()
    assert (ws / "scripts" / "bb_test.py").is_file()


def test_install_global_plugin_continues_when_legacy_dir_is_locked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    locked_dir = fake_home / ".gemini" / "config" / "plugins" / "prism-telemetry-ui"
    locked_dir.mkdir(parents=True)
    (locked_dir / "plugin.json").write_text('{"name":"prism-telemetry-ui"}\n', encoding="utf-8")

    real_rmtree = shutil.rmtree
    real_rmdir = Path.rmdir

    def fake_rmtree(path: Path | str) -> None:
        if Path(path) == locked_dir:
            raise PermissionError(13, "The process cannot access the file", str(path))
        real_rmtree(path)

    def fake_rmdir(self: Path) -> None:
        if self == locked_dir:
            raise PermissionError(13, "The process cannot access the file", str(self))
        real_rmdir(self)

    monkeypatch.setattr(shutil, "rmtree", fake_rmtree)
    monkeypatch.setattr(Path, "rmdir", fake_rmdir)

    actions = prism_init.install_global_plugin(home_dir=fake_home)
    proot = fake_home / ".gemini" / "config" / "plugins" / "prompt-prism"
    # Unlocked child files inside the locked legacy dir were still removed
    assert not (locked_dir / "plugin.json").exists()
    # Warning emitted instead of aborting, and the unified plugin installed completely
    assert any(a["action"] == "WARN" and "prism-telemetry-ui" in a["path"] for a in actions)
    assert (proot / "plugin.json").is_file()
    assert (proot / "hooks.json").is_file()
    assert (proot / "hooks" / "prism_guard.py").is_file()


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
    assert len(pre_tool) == 2
    assert [e["matcher"] for e in pre_tool] == ["Bash", "Read"]
    assert pre_tool[0]["hooks"][0]["type"] == "command"
    assert (
        pre_tool[0]["hooks"][0]["command"]
        == f'{expected_py} "${{CLAUDE_PROJECT_DIR}}/.agents/hooks/prism_guard.py" --harness claude'
    )
    assert pre_tool[1]["hooks"][0]["command"] == pre_tool[0]["hooks"][0]["command"]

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
    assert len(merged_claude["hooks"]["PreToolUse"]) == 3
    assert merged_claude["hooks"]["PreToolUse"][0] == existing_claude["hooks"]["PreToolUse"][0]
    assert "prism_guard.py" in merged_claude["hooks"]["PreToolUse"][1]["hooks"][0]["command"]
    assert [e["matcher"] for e in merged_claude["hooks"]["PreToolUse"][1:]] == ["Bash", "Read"]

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
    assert len(after_rerun_claude["hooks"]["PreToolUse"]) == 3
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

    (ws / "parts").mkdir()
    (ws / "parts" / "big.gcode").write_text("G1 X1 Y1\n" * 6000, encoding="utf-8")
    (ws / "parts" / "small.stl").write_text("solid s\nendsolid s\n", encoding="utf-8")
    (ws / "parts" / "big.txt").write_text("x" * 50_000, encoding="utf-8")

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

// Large 3D read redirect: only once scripts/bb_3d.py exists in the workspace root.
const bigRel = "parts/big.gcode";
await before({ tool: "read" }, { args: { filePath: bigRel } });
await import("node:fs").then((fs) =>
  fs.writeFileSync(`${wsDir}/scripts/bb_3d.py`, "print('stub')\n")
);
await assert.rejects(
  () => before({ tool: "read" }, { args: { filePath: bigRel } }),
  /Blocked full read of big\.gcode \(\d+ KB\): use python scripts\/bb_3d\.py --summary/
);
await assert.rejects(
  () => before({ tool: "read" }, { args: { filePath: bigRel, offset: null, limit: undefined } }),
  /Blocked full read of big\.gcode/
);
await before({ tool: "read" }, { args: { filePath: bigRel, offset: 0, limit: 50 } });
await before({ tool: "read" }, { args: { filePath: "parts/small.stl" } });
await before({ tool: "read" }, { args: { filePath: "parts/big.txt" } });

process.env.PRISM_BB_ACTIVE = "1";
await before({ tool: "bash" }, { args: { command: "pytest" } });
await before({ tool: "read" }, { args: { filePath: bigRel } });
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


def _load_guard_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "prism_guard_under_test", REPO_ROOT / "templates" / "hooks" / "prism_guard.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_prism_guard_read_redirect_for_large_3d_artifacts(tmp_path: Path) -> None:
    guard = _load_guard_module()
    ws = tmp_path / "ws3d"
    (ws / "scripts").mkdir(parents=True)
    (ws / "parts").mkdir()
    big = ws / "parts" / "Bracket.GCODE"
    big.write_text("G1 X10 Y10 E0.1\n" * 4000, encoding="utf-8")  # ~64 KB
    (ws / "parts" / "tiny.stl").write_text("solid t\nendsolid t\n", encoding="utf-8")
    (ws / "parts" / "big.log").write_text("x" * 50_000, encoding="utf-8")
    env: dict[str, str] = {}

    def _read(path: str, **extra: object) -> dict[str, object]:
        return {"tool_name": "Read", "tool_input": {"file_path": path, **extra}, "cwd": str(ws)}

    # No scripts/bb_3d.py -> pass through (gate is bb_3d.py, not bb_test.py)
    (ws / "scripts" / "bb_test.py").write_text("# stub\n", encoding="utf-8")
    assert guard.evaluate_payload(_read("parts/Bracket.GCODE"), env=env) is None

    (ws / "scripts" / "bb_3d.py").write_text("print('stub')\n", encoding="utf-8")
    msg = guard.evaluate_payload(_read("parts/Bracket.GCODE"), env=env)
    assert msg is not None
    assert msg.startswith("Blocked full read of Bracket.GCODE (")
    assert "KB): use python scripts/bb_3d.py --summary parts/Bracket.GCODE then --slice" in msg
    assert "\n" not in msg
    assert guard.format_redirect_message(msg) == msg
    # Absolute path also resolves
    assert guard.evaluate_payload(_read(str(big)), env=env) is not None

    # Null offset/limit fields must still block (not treated as ranged)
    assert guard.evaluate_payload(_read("parts/Bracket.GCODE", offset=None, limit=None), env=env) is not None

    # Pass-through cases
    assert guard.evaluate_payload(_read("parts/Bracket.GCODE", offset=1, limit=200), env=env) is None
    assert guard.evaluate_payload(_read("parts/Bracket.GCODE", limit=200), env=env) is None
    assert guard.evaluate_payload(_read("parts/tiny.stl"), env=env) is None
    assert guard.evaluate_payload(_read("parts/big.log"), env=env) is None
    assert guard.evaluate_payload(_read("parts/missing.step"), env=env) is None
    assert guard.evaluate_payload(_read("parts/Bracket.GCODE"), env={"PRISM_BB_ACTIVE": "1"}) is None

    # Shell path unchanged
    bash = {"tool_name": "Bash", "tool_input": {"command": "pytest"}, "cwd": str(ws)}
    assert guard.evaluate_payload(bash, env=env) == "pytest"

    # End-to-end Claude protocol: exit 2 + 1 stderr line; Cursor protocol: deny JSON
    guard_path = REPO_ROOT / "templates" / "hooks" / "prism_guard.py"
    proc = _run_guard(guard_path, "claude", _read("parts/Bracket.GCODE"), cwd=ws)
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert len(proc.stderr.strip().splitlines()) == 1
    assert "scripts/bb_3d.py --summary" in proc.stderr
    proc_c = _run_guard(guard_path, "cursor", _read("parts/Bracket.GCODE"), cwd=ws)
    assert proc_c.returncode == 0
    parsed = json.loads(proc_c.stdout.strip())
    assert parsed["permission"] == "deny"
    assert "bb_3d.py" in parsed["agent_message"]


def test_claude_hooks_per_matcher_upgrade_of_bash_only_install(tmp_path: Path) -> None:
    repo = tmp_path / "legacy_hooks"
    (repo / ".claude").mkdir(parents=True)
    expected_py = "python" if os.name == "nt" else "python3"
    guard_cmd = f'{expected_py} "${{CLAUDE_PROJECT_DIR}}/.agents/hooks/prism_guard.py" --harness claude'
    legacy = {
        "hooks": {
            "PreToolUse": [
                {"matcher": "Write", "hooks": [{"type": "command", "command": "echo user"}]},
                {"matcher": "Bash", "hooks": [{"type": "command", "command": guard_cmd}]},
            ]
        }
    }
    settings = repo / ".claude" / "settings.json"
    settings.write_text(json.dumps(legacy, indent=2), encoding="utf-8")

    dry = prism_init.install_workspace(repo, with_hooks=True, dry_run=True)
    dry_by_name = {Path(a["path"]).name: a for a in dry}
    assert dry_by_name["settings.json"]["action"] == "DRY-RUN UPDATE"
    assert "Read" in dry_by_name["settings.json"]["detail"]
    assert json.loads(settings.read_text(encoding="utf-8")) == legacy

    actions = prism_init.install_workspace(repo, with_hooks=True)
    by_name = {Path(a["path"]).name: a for a in actions}
    assert by_name["settings.json"]["action"] == "UPDATE"
    pre = json.loads(settings.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    assert pre[:2] == legacy["hooks"]["PreToolUse"]
    assert len(pre) == 3
    assert pre[2]["matcher"] == "Read"
    assert pre[2]["hooks"][0]["command"] == guard_cmd

    again = {Path(a["path"]).name: a["action"] for a in prism_init.install_workspace(repo, with_hooks=True)}
    assert again["settings.json"] == "UNCHANGED"

    # A combined "Bash|Read" guard entry already covers both matchers
    combo = repo / "combo"
    (combo / ".claude").mkdir(parents=True)
    combo_cfg = {"hooks": {"PreToolUse": [{"matcher": "Bash|Read", "hooks": [{"type": "command", "command": guard_cmd}]}]}}
    (combo / ".claude" / "settings.json").write_text(json.dumps(combo_cfg), encoding="utf-8")
    combo_actions = {Path(a["path"]).name: a["action"] for a in prism_init.install_workspace(combo, with_hooks=True)}
    assert combo_actions["settings.json"] == "UNCHANGED"


def _make_fake_kit(kit: Path, *, with_bb_3d: bool) -> None:
    rels = [s for s, _ in prism_init.CUSTOMIZATION_FILES]
    rels += [s for s, _ in prism_init.SCRIPT_FILES]
    rels += [s for s, _ in prism_init.SCAFFOLD_FILES]
    rels += [s for s, _, _ in prism_init.HOOK_FILES]
    for rel in rels:
        dst = kit / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / rel, dst)
    if with_bb_3d:
        (kit / "scripts" / "bb_3d.py").write_text("print('0 errors (0 files checked)')\n", encoding="utf-8")


def test_with_3d_is_opt_in_honors_dry_run_force_and_missing_source(tmp_path: Path) -> None:
    kit = tmp_path / "kit"
    _make_fake_kit(kit, with_bb_3d=True)

    # Without --with-3d: zero 3D files
    plain = tmp_path / "plain"
    prism_init.install_workspace(plain, kit_root=kit)
    assert not (plain / "scripts" / "bb_3d.py").exists()

    # Dry-run writes nothing
    dry = tmp_path / "dry3d"
    dry_actions = prism_init.install_workspace(dry, with_3d=True, dry_run=True, kit_root=kit)
    assert not dry.exists()
    assert any(a["action"] == "DRY-RUN CREATE" and a["path"].endswith("bb_3d.py") for a in dry_actions)

    # Real install copies bb_3d.py; existing .agents/bb_test.json is never clobbered
    real = tmp_path / "real3d"
    (real / ".agents").mkdir(parents=True)
    cfg_text = '{"cmd": "pytest -x"}\n'
    (real / ".agents" / "bb_test.json").write_text(cfg_text, encoding="utf-8")
    prism_init.install_workspace(real, with_3d=True, kit_root=kit)
    stub = (kit / "scripts" / "bb_3d.py").read_text(encoding="utf-8")
    assert (real / "scripts" / "bb_3d.py").read_text(encoding="utf-8") == stub
    assert (real / ".agents" / "bb_test.json").read_text(encoding="utf-8") == cfg_text

    # Script sync semantics: local edits preserved unless --force-scripts
    (real / "scripts" / "bb_3d.py").write_text("# local patch\n", encoding="utf-8")
    prism_init.install_workspace(real, with_3d=True, kit_root=kit)
    assert (real / "scripts" / "bb_3d.py").read_text(encoding="utf-8") == "# local patch\n"
    prism_init.install_workspace(real, with_3d=True, force_scripts=True, kit_root=kit)
    assert (real / "scripts" / "bb_3d.py").read_text(encoding="utf-8") == stub

    # Missing kit source -> clean SKIP record, no traceback
    kit_no3d = tmp_path / "kit_no3d"
    _make_fake_kit(kit_no3d, with_bb_3d=False)
    miss = tmp_path / "miss3d"
    miss_actions = prism_init.install_workspace(miss, with_3d=True, kit_root=kit_no3d)
    skip = [a for a in miss_actions if a["path"].endswith("bb_3d.py")]
    assert len(skip) == 1 and skip[0]["action"] == "SKIP"
    assert "kit source missing" in skip[0]["detail"]
    assert not (miss / "scripts" / "bb_3d.py").exists()

    # CLI flag wiring (dry-run, real kit): exits 0 whether or not the kit bb_3d.py exists yet
    cli_target = tmp_path / "cli3d"
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "prism_init.py"), "--target", str(cli_target), "--with-3d", "--dry-run"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    assert "bb_3d.py" in proc.stdout
    assert not cli_target.exists()
