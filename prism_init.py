#!/usr/bin/env python3
"""PromptPrism v2 — Portable Zero-Dependency Antigravity Workspace Installer.

Usage:
  python prism_init.py --target <workspace_path> [--install-global-rule] [--with-ui] [--dry-run] [--force-scripts]

Safely installs deterministic PromptPrism v2 customizations (`prompt-prism.md`,
`scout-medic.md`, `skills/baton/SKILL.md`, `scripts/repo_graph.py`, `scripts/bb_test.py`,
`scripts/prism_gain.py`) into a target workspace and non-destructively scaffolds
`.agents/founder_dna.md`, `.agents/couplings.json`, `.blackbox/BATON.md`, and `.gitignore`
(`.blackbox/`). Optional MCP App telemetry dashboard (`prism-telemetry-ui`) is opt-in via
`--with-ui` so CLI-only workspaces pay zero MCP schema tokens by default. Never overwrites
existing `AGENTS.md`, `.agents/founder_dna.md`, or `~/.gemini/AGENTS.md`.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

KIT_ROOT = Path(__file__).resolve().parent
RULE_BYTE_LIMIT = 16_000

# Deterministic Antigravity customization files (created or updated cleanly).
CUSTOMIZATION_FILES: tuple[tuple[str, str], ...] = (
    ("agents/antigravity/agents/prompt-prism.md", ".agents/agents/prompt-prism.md"),
    ("agents/antigravity/agents/scout-medic.md", ".agents/agents/scout-medic.md"),
    ("agents/antigravity/skills/baton/SKILL.md", ".agents/skills/baton/SKILL.md"),
)

# Deterministic helper scripts (installed if missing; updated on diff only with --force-scripts).
SCRIPT_FILES: tuple[tuple[str, str], ...] = (
    ("scripts/repo_graph.py", "scripts/repo_graph.py"),
    ("scripts/bb_test.py", "scripts/bb_test.py"),
    ("scripts/prism_gain.py", "scripts/prism_gain.py"),
)

# Non-destructive workspace scaffolds (created ONLY if missing; never overwritten).
SCAFFOLD_FILES: tuple[tuple[str, str], ...] = (
    ("templates/founder_dna.template.md", ".agents/founder_dna.md"),
    ("templates/couplings.template.json", ".agents/couplings.json"),
    ("templates/BATON.template.md", ".blackbox/BATON.md"),
)

# Optional MCP App UI plugin files (installed ONLY when --with-ui is passed).
UI_PLUGIN_FILES: tuple[tuple[str, str, bool], ...] = (
    (
        "plugins/prism-telemetry-ui/plugin.json",
        ".agents/plugins/prism-telemetry-ui/plugin.json",
        False,
    ),
    (
        "plugins/prism-telemetry-ui/server.py",
        ".agents/plugins/prism-telemetry-ui/server.py",
        True,
    ),
    (
        "plugins/prism-telemetry-ui/ui/dashboard.html",
        ".agents/plugins/prism-telemetry-ui/ui/dashboard.html",
        False,
    ),
)
UI_MCP_CONFIG_SRC_REL = "plugins/prism-telemetry-ui/mcp_config.json"
UI_MCP_CONFIG_DST_REL = ".agents/plugins/prism-telemetry-ui/mcp_config.json"

AGENTS_TEMPLATE_REL = "templates/AGENTS.template.md"
GLOBAL_RULE_SRC_REL = "templates/rules/context-hygiene.md"
BLACKBOX_IGNORE_ALIASES = frozenset({".blackbox", ".blackbox/", "/.blackbox", "/.blackbox/"})


def _read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def _same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _sync_file(
    src: Path,
    dst: Path,
    *,
    allow_overwrite: bool,
    dry_run: bool,
    reason_skip: str = "exists (preserved)",
    executable: bool = False,
) -> dict[str, str]:
    if not src.is_file():
        raise FileNotFoundError(f"Kit source file missing: {src}")

    if _same_path(src, dst):
        return {"action": "SKIP", "path": str(dst), "detail": "same as kit source"}

    src_bytes = _read_bytes(src)
    if dst.exists():
        dst_bytes = _read_bytes(dst)
        if dst_bytes == src_bytes:
            return {"action": "UNCHANGED", "path": str(dst), "detail": "up-to-date"}
        if not allow_overwrite:
            return {"action": "SKIP", "path": str(dst), "detail": reason_skip}
        action = "UPDATE"
    else:
        action = "CREATE"

    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src_bytes)
        if executable and os.name != "nt":
            try:
                dst.chmod(0o755)
            except OSError:
                pass

    return {
        "action": f"DRY-RUN {action}" if dry_run else action,
        "path": str(dst),
        "detail": f"{len(src_bytes)} bytes",
    }


def _sync_bytes(
    src_bytes: bytes,
    dst: Path,
    *,
    allow_overwrite: bool,
    dry_run: bool,
    reason_skip: str = "exists (preserved)",
    executable: bool = False,
) -> dict[str, str]:
    if dst.exists():
        dst_bytes = _read_bytes(dst)
        if dst_bytes == src_bytes:
            return {"action": "UNCHANGED", "path": str(dst), "detail": "up-to-date"}
        if not allow_overwrite:
            return {"action": "SKIP", "path": str(dst), "detail": reason_skip}
        action = "UPDATE"
    else:
        action = "CREATE"

    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src_bytes)
        if executable and os.name != "nt":
            try:
                dst.chmod(0o755)
            except OSError:
                pass

    return {
        "action": f"DRY-RUN {action}" if dry_run else action,
        "path": str(dst),
        "detail": f"{len(src_bytes)} bytes",
    }


def _render_ui_mcp_config(src: Path) -> bytes:
    """Adapt python command cleanly for Windows (`python`) vs POSIX (`python3`)."""
    data = json.loads(src.read_text(encoding="utf-8"))
    py_cmd = "python" if os.name == "nt" else "python3"
    servers = data.get("mcpServers")
    if isinstance(servers, dict):
        for cfg in servers.values():
            if isinstance(cfg, dict) and cfg.get("command") in ("python", "python3"):
                cfg["command"] = py_cmd
    return (json.dumps(data, indent=2) + "\n").encode("utf-8")


def _ensure_gitignore_blackbox(target: Path, *, dry_run: bool) -> dict[str, str]:
    gi = target / ".gitignore"
    entry_block = "# PromptPrism blackbox runtime artifacts\n.blackbox/\n"

    if not gi.exists():
        if not dry_run:
            gi.parent.mkdir(parents=True, exist_ok=True)
            gi.write_text(entry_block, encoding="utf-8", newline="\n")
        return {
            "action": "DRY-RUN CREATE" if dry_run else "CREATE",
            "path": str(gi),
            "detail": "added .blackbox/",
        }

    existing = gi.read_text(encoding="utf-8", errors="replace")
    lines = [ln.strip() for ln in existing.splitlines()]
    if any(ln in BLACKBOX_IGNORE_ALIASES for ln in lines):
        return {"action": "UNCHANGED", "path": str(gi), "detail": ".blackbox/ already ignored"}

    prefix = "" if (not existing or existing.endswith("\n")) else "\n"
    sep = "\n" if existing.strip() else ""
    updated = existing + prefix + sep + entry_block
    if not dry_run:
        gi.write_text(updated, encoding="utf-8", newline="\n")
    return {
        "action": "DRY-RUN APPEND" if dry_run else "APPEND",
        "path": str(gi),
        "detail": "added .blackbox/",
    }


def install_workspace(
    target: Path,
    *,
    install_global_rule: bool = False,
    with_ui: bool = False,
    dry_run: bool = False,
    force_scripts: bool = False,
    init_agents: bool = False,
    kit_root: Path = KIT_ROOT,
    home_dir: Path | None = None,
) -> list[dict[str, str]]:
    """Install PromptPrism v2 kit into `target` and return structured action records."""
    target_abs = target.resolve()
    actions: list[dict[str, str]] = []

    if not dry_run:
        target_abs.mkdir(parents=True, exist_ok=True)

    # 1. Antigravity subagents and skills
    for src_rel, dst_rel in CUSTOMIZATION_FILES:
        actions.append(
            _sync_file(
                kit_root / src_rel,
                target_abs / dst_rel,
                allow_overwrite=True,
                dry_run=dry_run,
            )
        )

    # 2. Companion Python scripts
    for src_rel, dst_rel in SCRIPT_FILES:
        actions.append(
            _sync_file(
                kit_root / src_rel,
                target_abs / dst_rel,
                allow_overwrite=force_scripts,
                dry_run=dry_run,
                reason_skip="differs from kit (pass --force-scripts to overwrite)",
                executable=True,
            )
        )

    # 3. Non-destructive scaffolds (never overwrite)
    for src_rel, dst_rel in SCAFFOLD_FILES:
        actions.append(
            _sync_file(
                kit_root / src_rel,
                target_abs / dst_rel,
                allow_overwrite=False,
                dry_run=dry_run,
                reason_skip="exists (preserved)",
            )
        )

    # 4. AGENTS.md preservation (optional create-only with --init-agents)
    agents_md = target_abs / "AGENTS.md"
    if agents_md.exists():
        actions.append(
            {
                "action": "SKIP",
                "path": str(agents_md),
                "detail": "existing AGENTS.md preserved",
            }
        )
    elif init_agents:
        actions.append(
            _sync_file(
                kit_root / AGENTS_TEMPLATE_REL,
                agents_md,
                allow_overwrite=False,
                dry_run=dry_run,
                reason_skip="existing AGENTS.md preserved",
            )
        )

    # 5. Ensure .blackbox/ is gitignored
    actions.append(_ensure_gitignore_blackbox(target_abs, dry_run=dry_run))

    # 6. Optional MCP App telemetry UI plugin (opt-in via --with-ui; 0 MCP tokens by default)
    if with_ui:
        for src_rel, dst_rel, is_exec in UI_PLUGIN_FILES:
            actions.append(
                _sync_file(
                    kit_root / src_rel,
                    target_abs / dst_rel,
                    allow_overwrite=True,
                    dry_run=dry_run,
                    executable=is_exec,
                )
            )
        mcp_src = kit_root / UI_MCP_CONFIG_SRC_REL
        mcp_dst = target_abs / UI_MCP_CONFIG_DST_REL
        if _same_path(mcp_src, mcp_dst):
            actions.append({"action": "SKIP", "path": str(mcp_dst), "detail": "same as kit source"})
        else:
            actions.append(
                _sync_bytes(
                    _render_ui_mcp_config(mcp_src),
                    mcp_dst,
                    allow_overwrite=True,
                    dry_run=dry_run,
                )
            )

    # 7. Optional global micro-rule (never touches ~/.gemini/AGENTS.md)
    if install_global_rule:
        resolved_home = (home_dir or Path.home()).resolve()
        src_rule = kit_root / GLOBAL_RULE_SRC_REL
        if src_rule.stat().st_size >= RULE_BYTE_LIMIT:
            raise ValueError(
                f"Global rule {src_rule} exceeds {RULE_BYTE_LIMIT}-byte Antigravity limit"
            )
        dst_rule = resolved_home / ".gemini" / "config" / "rules" / "context-hygiene.md"
        actions.append(
            _sync_file(
                src_rule,
                dst_rule,
                allow_overwrite=True,
                dry_run=dry_run,
            )
        )

    return actions


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prism_init.py",
        description="Install the PromptPrism v2 Antigravity workspace customization kit.",
    )
    parser.add_argument(
        "--target",
        required=True,
        help="Target workspace directory to install PromptPrism v2 into.",
    )
    parser.add_argument(
        "--install-global-rule",
        action="store_true",
        help="Also install ~/.gemini/config/rules/context-hygiene.md (never touches ~/.gemini/AGENTS.md).",
    )
    parser.add_argument(
        "--with-ui",
        action="store_true",
        help="Opt-in: install optional prism-telemetry-ui MCP App plugin into .agents/plugins/prism-telemetry-ui/.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned operations without creating or modifying any files.",
    )
    parser.add_argument(
        "--force-scripts",
        action="store_true",
        help="Overwrite existing scripts/repo_graph.py, scripts/bb_test.py, and scripts/prism_gain.py if they differ.",
    )
    parser.add_argument(
        "--init-agents",
        action="store_true",
        help="Create AGENTS.md from templates/AGENTS.template.md ONLY if missing (never overwrites).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        actions = install_workspace(
            Path(args.target),
            install_global_rule=args.install_global_rule,
            with_ui=args.with_ui,
            dry_run=args.dry_run,
            force_scripts=args.force_scripts,
            init_agents=args.init_agents,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    mode_banner = "[DRY-RUN] " if args.dry_run else ""
    print(f"{mode_banner}PromptPrism v2 workspace install -> {Path(args.target).resolve()}")
    for item in actions:
        print(f"  [{item['action']:<14}] {item['path']} ({item['detail']})")

    target_agents = Path(args.target).resolve() / "AGENTS.md"
    if not target_agents.exists() and not args.init_agents:
        print(
            "  [TIP           ] No AGENTS.md found in target. Copy templates/AGENTS.template.md "
            "or pass --init-agents to scaffold a Sniper Spine."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
