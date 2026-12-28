"""Installed files must work together: tools the prompts mention, hooks from any folder, laws in the packet."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import prism_init  # noqa: E402
import prism_packet  # noqa: E402

TOOLS = {Path(dst).name for _, dst in prism_init.SCRIPT_FILES}
LEGACY = "python .agents/hooks/prism_guard.py --harness claude"


def test_every_local_import_of_an_installed_tool_is_installed_too() -> None:
    local = {p.stem for p in (ROOT / "scripts").glob("*.py")}
    for tool in TOOLS:
        text = (ROOT / "scripts" / tool).read_text(encoding="utf-8")
        needed = set(re.findall(r"^\s*import (\w+)", text, re.MULTILINE)) & local
        assert {f"{n}.py" for n in needed} <= TOOLS, tool


def test_shell_installers_ship_the_same_tools() -> None:
    for name in ("install.sh", "install.ps1"):
        text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        for tool in TOOLS:
            assert re.search(rf"\b{Path(tool).stem}\b", text), f"{name} does not install {tool}"


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell installer")
def test_powershell_installer_brings_the_tools(tmp_path: Path) -> None:
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "bb_test.py").write_text("# mine\n", encoding="utf-8")
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "scripts" / "install.ps1"),
         "-Target", str(tmp_path), "-Claude"], check=True, capture_output=True,
    )
    assert TOOLS <= {p.name for p in (tmp_path / "scripts").iterdir()}
    assert (tmp_path / "scripts" / "bb_test.py").read_text(encoding="utf-8") == "# mine\n"


@pytest.mark.skipif(os.name == "nt", reason="POSIX installer")
def test_bash_installer_brings_the_tools(tmp_path: Path) -> None:
    subprocess.run(["bash", str(ROOT / "scripts" / "install.sh"), "--target", str(tmp_path), "--claude"], check=True, capture_output=True)
    assert TOOLS <= {p.name for p in (tmp_path / "scripts").iterdir()}


def _claude_commands(target: Path) -> list[str]:
    data = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))
    return [h["command"] for entry in data["hooks"]["PreToolUse"] for h in entry["hooks"]]


def test_claude_hook_works_from_a_subfolder(tmp_path: Path) -> None:
    prism_init.install_workspace(tmp_path, with_hooks=True)
    command = _claude_commands(tmp_path)[0].replace("${CLAUDE_PROJECT_DIR}", tmp_path.as_posix())
    command = command.replace("python3" if os.name != "nt" else "python", f'"{Path(sys.executable).as_posix()}"', 1)
    sub = tmp_path / "deep" / "er"
    sub.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if k != "PRISM_BB_ACTIVE"}
    for shell_command, want in (("ls", 0), ("pytest -q", 2)):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": shell_command}, "cwd": str(tmp_path)})
        res = subprocess.run(command, shell=True, cwd=sub, input=payload, text=True, capture_output=True, env=env)
        assert res.returncode == want, res.stderr


def test_old_relative_hook_is_upgraded_and_custom_hooks_survive(tmp_path: Path) -> None:
    (tmp_path / ".claude").mkdir()
    old = {"hooks": {"PreToolUse": [
        {"matcher": "Bash", "hooks": [{"type": "command", "command": LEGACY}, {"type": "command", "command": "mine"}]},
        {"matcher": "Read", "hooks": [{"type": "command", "command": LEGACY}]},
    ]}}
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    prism_init.install_workspace(tmp_path, with_hooks=True)
    commands = _claude_commands(tmp_path)
    assert len(commands) == 3 and "mine" in commands and LEGACY not in commands
    before = (tmp_path / ".claude" / "settings.json").read_bytes()
    prism_init.install_workspace(tmp_path, with_hooks=True)
    assert (tmp_path / ".claude" / "settings.json").read_bytes() == before


def test_packet_keeps_every_law_of_the_template(tmp_path: Path) -> None:
    shutil.copy2(ROOT / "templates" / "AGENTS.template.md", tmp_path / "AGENTS.md")
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    laws = [ln for ln in (tmp_path / "AGENTS.md").read_text(encoding="utf-8").splitlines() if "**DO NOT**" in ln]
    out, rc = prism_packet.render_packet(tmp_path, ["calc.py"])
    assert rc == 0 and laws
    assert all(law in out for law in laws)


def test_helper_agents_have_no_shell() -> None:
    claude = (ROOT / "agents/claude-code/prompt-prism.md").read_text(encoding="utf-8")
    assert re.search(r"^tools: Read, Grep, Glob$", claude, re.MULTILINE)
    for rel in ("agents/opencode/prism.md", "agents/opencode/scout-medic.md"):
        assert "  bash: false\n" in (ROOT / rel).read_text(encoding="utf-8"), rel
