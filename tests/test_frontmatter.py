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
LENS2_PROMPTS = (
    "agents/antigravity/agents/arch-watchdog.md",
    *EXTERNAL_FULL_PROMPTS,
    "agents/cursor-codex/prompt-prism.mdc",
)
VERBATIM_LENS_2 = (
    '2. **Mandatory 2-Line `10× Leap & Anti-Shim Check`:** Before blessing an incremental compromise, '
    'ask: *"Is there a cleaner data representation, precomputation, or architectural split that '
    'eliminates the speed/quality trade-off?"* Never estimate or phase work in human calendar units '
    '(*hours/days/weeks/sprints*) or propose intra-task throwaway "Phase 1 MVP" compatibility shims '
    "when a deterministic CPU oracle exists and callers can be migrated in the same session. "
    "**Carve-outs (NEVER flatten):** (i) Wave-0 contract+oracle locks on shared `--lock-check` "
    "chokepoints before changing shared signatures; (ii) permanent backwards-compatibility readers "
    "for persisted schemas/configs or public APIs; (iii) ambiguous UX/product taste not locked in "
    "`.agents/founder_dna.md`; (iv) `@HITL_OVERRIDE`, destructive/irreversible migrations, or missing "
    "physical/external runtime ground truth."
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

    wd_text = (REPO_ROOT / "agents/antigravity/agents/arch-watchdog.md").read_text(encoding="utf-8")
    for tok in ("<ARCH_CONTRACT>", "SCOPE:", "LEAP_CHECK:", "INVARIANTS:", "PROOF_COMMANDS:", "CONTRACT_AMEND:", "@HITL_OVERRIDE"):
        assert tok in wd_text

    df_text = (REPO_ROOT / "agents/antigravity/agents/diff-falsifier.md").read_text(encoding="utf-8")
    for tok in ("VERDICT: PASS", "VERDICT: REJECT", "Proof-of-Bug", "caller:line -> callee:line", "bb_test.py --kind diff", "prism_packet.py --callsites"):
        assert tok in df_text


def test_v3_templates_and_external_harnesses() -> None:
    agents_tmpl = REPO_ROOT / "templates" / "AGENTS.template.md"
    raw = agents_tmpl.read_bytes()
    assert len(raw) < 8_000, f"AGENTS.template.md exceeds 8 KB spine cap: {len(raw)} bytes"
    assert len(raw) // 4 <= 1_400, f"AGENTS.template.md exceeds 1,400-token cap: {len(raw) // 4} tok"
    tmpl_text = raw.decode("utf-8")
    for token in (
        "SOLO by default",
        "DIRECT_SURGERY",
        "[COOK]",
        "[WATCHDOG]",
        "[PRISM-LOOP]",
        "WAVE0_ADD_ORACLE_THEN_EDIT",
        "[SNIPER]",
        "[REDTEAM]",
        "prism_gate.py --check",
        "prism_packet.py --route",
        "bb_test.py --changed",
        "--verify-couplings",
        "zero helpers",
    ):
        assert token in tmpl_text, f"AGENTS.template.md missing v3 contract: {token}"


def test_lens2_anti_calendar_anti_shim_and_carveouts() -> None:
    for rel in LENS2_PROMPTS:
        path = REPO_ROOT / rel
        _parse_simple_frontmatter(path)
        text = path.read_text(encoding="utf-8")
        assert "10× Leap & Anti-Shim Check" in text, rel
        if rel != "agents/cursor-codex/prompt-prism.mdc":
            assert VERBATIM_LENS_2 in text, f"{rel} missing verbatim Lens #2 block"


def test_skills_and_baton_resources() -> None:
    skill = REPO_ROOT / "agents" / "antigravity" / "skills" / "baton" / "SKILL.md"
    fm = _parse_simple_frontmatter(skill)
    assert fm["name"] == "baton" and fm.get("description")
    assert (REPO_ROOT / "agents" / "antigravity" / "skills" / "baton" / "resources" / "BATON.template.md").is_file()
    skill_text = skill.read_text(encoding="utf-8")
    for token in ("@HITL_OVERRIDE", "UPDATED_AT", "GIT_HEAD_SHA", "ACTIVE_OBJECTIVE", "LOCKED_DECISIONS", "GRAVEYARD", "NEXT_VERIFY", "/compact", "./resources/BATON.template.md"):
        assert token in skill_text

    loop_skill = REPO_ROOT / "agents" / "antigravity" / "skills" / "prism-loop" / "SKILL.md"
    lfm = _parse_simple_frontmatter(loop_skill)
    assert lfm["name"] == "prism-loop" and lfm.get("description")
    ltxt = loop_skill.read_text(encoding="utf-8")
    for token in ("prism_packet.py --route", "prism_packet.py --packet", "prism_gate.py --check", "arch-watchdog", "diff-falsifier", "CONTRACT_AMEND"):
        assert token in ltxt


def test_rule_frontmatter_triggers_and_budgets() -> None:
    for rel in ("templates/rules/context-hygiene.md", "agents/antigravity/rules/context-hygiene.md"):
        rule = REPO_ROOT / rel
        size = rule.stat().st_size
        assert size < RULE_BYTE_LIMIT
        fm = _parse_simple_frontmatter(rule)
        assert fm["trigger"] in VALID_RULE_TRIGGERS and fm["trigger"] == "always_on"
        words = len(rule.read_text(encoding="utf-8").split())
        assert words * 1.35 < 180, f"{rel} too long: {words} words"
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
