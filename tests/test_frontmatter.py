"""Schema, YAML frontmatter, size-budget, and JSON compliance tests for PromptPrism v2."""

from __future__ import annotations

import json
from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parent.parent
VALID_RULE_TRIGGERS = frozenset({"always_on", "glob", "model_decision", "manual"})
RULE_BYTE_LIMIT = 16_000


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
            # Strip inline YAML comments outside quotes
            val_clean = re.sub(r"\s+#.*$", "", val.strip()).strip().strip('"').strip("'")
            fields[key.strip()] = val_clean
    return fields


def test_prompt_prism_v2_frontmatter_and_upgrades() -> None:
    p = REPO_ROOT / "agents" / "antigravity" / "agents" / "prompt-prism.md"
    fm = _parse_simple_frontmatter(p)
    assert fm["name"] == "prompt-prism"
    assert fm["model"] == "inherit"
    assert fm["subagent"] == "true"
    assert fm["mainAgent"] == "false"
    assert fm["inheritMcp"] == "false"

    text = p.read_text(encoding="utf-8")
    assert "Principal Founder" not in text
    assert "Falsification Ratchet" in text
    assert ".blackbox/BATON.md" in text
    assert "@HITL_OVERRIDE" in text
    assert "repo_graph.py --impact" in text
    assert "repo_graph.py --lock-check" in text
    assert "WRITE: W1 | READ-ONLY: W2" in text
    assert "PYTHONDONTWRITEBYTECODE=1" in text
    assert "git status --porcelain" in text
    assert "git diff --stat" in text
    assert "0. PRISM ACK: <verified file::symbol> | <exact 1-line bb_test.py PASS output>" in text


def test_scout_medic_frontmatter() -> None:
    p = REPO_ROOT / "agents" / "antigravity" / "agents" / "scout-medic.md"
    fm = _parse_simple_frontmatter(p)
    assert fm["name"] == "scout-medic"
    assert fm["model"] == "flash"
    assert fm["subagent"] == "true"
    assert fm["mainAgent"] == "false"
    assert fm["inheritMcp"] == "false"


def test_baton_skill_and_template() -> None:
    skill = REPO_ROOT / "agents" / "antigravity" / "skills" / "baton" / "SKILL.md"
    fm = _parse_simple_frontmatter(skill)
    assert fm["name"] == "baton"
    assert fm.get("description")
    skill_text = skill.read_text(encoding="utf-8")
    for token in (
        "@HITL_OVERRIDE",
        "UPDATED_AT",
        "GIT_HEAD_SHA",
        "ACTIVE_OBJECTIVE",
        "LOCKED_DECISIONS",
        "GRAVEYARD",
        "NEXT_VERIFY",
        "/compact",
    ):
        assert token in skill_text

    tmpl = (REPO_ROOT / "templates" / "BATON.template.md").read_text(encoding="utf-8")
    for token in ("@HITL_OVERRIDE", "UPDATED_AT", "GIT_HEAD_SHA", "GRAVEYARD", "NEXT_VERIFY"):
        assert token in tmpl


def test_rule_frontmatter_triggers_and_budgets() -> None:
    rule = REPO_ROOT / "templates" / "rules" / "context-hygiene.md"
    size = rule.stat().st_size
    assert size < RULE_BYTE_LIMIT
    fm = _parse_simple_frontmatter(rule)
    assert fm["trigger"] in VALID_RULE_TRIGGERS
    assert fm["trigger"] == "always_on"
    # Conservative token estimate (~1.35 tokens/word) must stay strictly < 180 tokens
    words = len(rule.read_text(encoding="utf-8").split())
    assert words * 1.35 < 180, f"context-hygiene.md too long: {words} words"


def test_json_templates_and_manifest_valid() -> None:
    plugin = json.loads((REPO_ROOT / "agents" / "antigravity" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["name"] == "prompt-prism"
    assert plugin["version"].startswith("2.")

    couplings = json.loads((REPO_ROOT / "templates" / "couplings.template.json").read_text(encoding="utf-8"))
    assert isinstance(couplings["couplings"], list)
    assert couplings["couplings"] == []


def test_agent_prompts_do_not_reference_prism_gain() -> None:
    """Keep active agent prompts free of human analytics references (zero token overhead)."""
    for rel in (
        "agents/antigravity/agents/prompt-prism.md",
        "templates/AGENTS.template.md",
        "templates/rules/context-hygiene.md",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "prism_gain" not in text, f"{rel} should not mention prism_gain"
