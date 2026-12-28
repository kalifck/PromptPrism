"""Schema, YAML frontmatter, size-budget, and JSON compliance tests for PromptPrism v3."""

from __future__ import annotations

import json
from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parent.parent
VALID_RULE_TRIGGERS = frozenset({"always_on", "glob", "model_decision", "manual"})
RULE_BYTE_LIMIT = 16_000
PLUGIN_ALLOWED_KEYS = frozenset(
    {"name", "displayName", "version", "description", "logo", "suggestedPrompts", "author", "homepage", "repository", "disabled"}
)
FORBIDDEN_READONLY_TOOLS = frozenset({"run_command", "write_file", "edit_file", "write_to_file", "replace_file_content"})
EXTERNAL_FULL_PROMPTS = (
    "agents/claude-code/prompt-prism.md",
    "agents/opencode/prism.md",
)
V3_ANTIGRAVITY_AGENTS = (
    "agents/antigravity/agents/arch-watchdog.md",
    "agents/antigravity/agents/diff-falsifier.md",
)


def _parse_simple_frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} missing opening YAML frontmatter delimiter"
    parts = text.split("\n---\n", 1)
    assert len(parts) == 2, f"{path} missing closing YAML frontmatter delimiter"
    fm_block = parts[0][4:]
    fields: dict[str, str] = {}
    for line in fm_block.splitlines():
        if not line.strip() or line.lstrip().startswith(("-", "#")) or line.startswith(" "):
            continue
        if ":" in line:
            key, val = line.split(":", 1)
            val_clean = re.sub(r"\s+#.*$", "", val.strip()).strip().strip('"').strip("'")
            fields[key.strip()] = val_clean
    return fields


def _parse_frontmatter_tools(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    fm = text.split("\n---\n", 1)[0]
    tools: list[str] = []
    in_tools = False
    for line in fm.splitlines():
        if line.strip() == "tools:":
            in_tools = True
            continue
        if in_tools:
            if line.startswith("  - "):
                tools.append(line.strip()[2:].strip())
            elif line.strip() and not line.startswith(" "):
                break
    return tools


def test_v3_antigravity_agents_are_structurally_readonly() -> None:
    assert not (REPO_ROOT / "agents" / "antigravity" / "agents" / "prompt-prism.md").exists()
    assert not (REPO_ROOT / "agents" / "antigravity" / "agents" / "scout-medic.md").exists()

    for rel, expected_name in (
        ("agents/antigravity/agents/arch-watchdog.md", "arch-watchdog"),
        ("agents/antigravity/agents/diff-falsifier.md", "diff-falsifier"),
    ):
        p = REPO_ROOT / rel
        fm = _parse_simple_frontmatter(p)
        assert fm["name"] == expected_name
        assert fm["model"] == "inherit"
        assert fm["subagent"] == "true"
        assert fm["mainAgent"] == "false"
        assert fm["inheritMcp"] == "false"
        tools = _parse_frontmatter_tools(p)
        assert tools, f"{rel} must declare tools"
        assert not (set(tools) & FORBIDDEN_READONLY_TOOLS), f"{rel} leaks write/shell tool: {tools}"


def test_v3_templates_and_external_harnesses() -> None:
    agents_tmpl = REPO_ROOT / "templates" / "AGENTS.template.md"
    raw = agents_tmpl.read_bytes()
    assert len(raw) < 8_000, f"AGENTS.template.md exceeds 8 KB spine cap: {len(raw)} bytes"
    assert len(raw) // 4 <= 1_400, f"AGENTS.template.md exceeds 1,400-token cap: {len(raw) // 4} tok"


def test_every_command_in_the_prompts_exists() -> None:
    """An agent follows these texts literally, so each tool and flag they name must be real."""
    texts = [p for d in ("agents", "templates", "docs") for p in (REPO_ROOT / d).rglob("*.md*")] + [REPO_ROOT / "README.md"]
    seen = 0
    for path in texts:
        for tool, rest in re.findall(r"\b((?:prism|repo|bb)_\w+\.py)([^`\"|\n]*)", path.read_text(encoding="utf-8")):
            source = next((p for d in ("scripts", ".", "templates/hooks") if (p := REPO_ROOT / d / tool).is_file()), None)
            assert source, f"{path.name} names {tool}, which does not exist"
            code = source.read_text(encoding="utf-8")
            for flag in re.findall(r"(?<!\S)--[a-z][\w-]*", rest.split("#")[0]):
                seen += 1
                assert f'"{flag}"' in code, f"{path.name}: {tool} has no {flag}"
    assert seen > 30


def test_skills_and_baton_resources() -> None:
    skill = REPO_ROOT / "agents" / "antigravity" / "skills" / "baton" / "SKILL.md"
    fm = _parse_simple_frontmatter(skill)
    assert fm["name"] == "baton" and fm.get("description")
    assert (REPO_ROOT / "agents" / "antigravity" / "skills" / "baton" / "resources" / "BATON.template.md").is_file()

    loop_skill = REPO_ROOT / "agents" / "antigravity" / "skills" / "prism-loop" / "SKILL.md"
    lfm = _parse_simple_frontmatter(loop_skill)
    assert lfm["name"] == "prism-loop" and lfm.get("description")


def test_rule_frontmatter_triggers_and_budgets() -> None:
    for rel in ("templates/rules/context-hygiene.md", "agents/antigravity/rules/context-hygiene.md"):
        rule = REPO_ROOT / rel
        size = rule.stat().st_size
        assert size < RULE_BYTE_LIMIT
        fm = _parse_simple_frontmatter(rule)
        assert fm["trigger"] in VALID_RULE_TRIGGERS and fm["trigger"] == "always_on"
        words = len(rule.read_text(encoding="utf-8").split())
        assert words * 1.35 < 180, f"{rel} too long: {words} words"
        # Sent with every request: a date, time, hash or template slot would defeat prompt caching.
        assert not re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}|\{\{|\$\{|\b[0-9a-f]{7,40}\b", rule.read_text(encoding="utf-8").split("---", 2)[2])
    assert (REPO_ROOT / "templates/rules/context-hygiene.md").read_bytes() == (
        REPO_ROOT / "agents/antigravity/rules/context-hygiene.md"
    ).read_bytes()


def test_json_manifests_and_hooks_valid() -> None:
    plugin = json.loads((REPO_ROOT / "agents" / "antigravity" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["name"] == "prompt-prism"
    assert plugin["version"].startswith("3.")
    assert set(plugin.keys()) <= PLUGIN_ALLOWED_KEYS
    assert len(plugin.get("suggestedPrompts", [])) <= 3

    hooks = json.loads((REPO_ROOT / "agents" / "antigravity" / "hooks.json").read_text(encoding="utf-8"))
    guard = hooks["prism-bare-runner-guard"]
    assert "Stop" not in guard
    pre = guard["PreToolUse"]
    assert len(pre) == 1 and pre[0]["matcher"] == "run_command"
    assert "python -S hooks/prism_guard.py --harness antigravity" == pre[0]["hooks"][0]["command"]

    couplings = json.loads((REPO_ROOT / "templates" / "couplings.template.json").read_text(encoding="utf-8"))
    assert isinstance(couplings["couplings"], list) and couplings["couplings"] == []


def test_agent_prompts_do_not_reference_prism_gain() -> None:
    """Keep active agent prompts free of human analytics references (zero token overhead)."""
    for rel in (
        *V3_ANTIGRAVITY_AGENTS,
        *EXTERNAL_FULL_PROMPTS,
        "agents/cursor-codex/prompt-prism.mdc",
        "templates/AGENTS.template.md",
        "templates/rules/context-hygiene.md",
        "agents/antigravity/rules/context-hygiene.md",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "prism_gain" not in text, f"{rel} should not mention prism_gain"
