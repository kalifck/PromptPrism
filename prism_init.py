#!/usr/bin/env python3
"""PromptPrism v2 — Portable Zero-Dependency Antigravity Workspace Installer.

Usage:
  python prism_init.py --target <workspace_path> [--install-global-rule] [--with-hooks] [--with-3d] [--dry-run] [--force-scripts] [--migrate-solo]

Safely installs deterministic PromptPrism customizations (`scripts/repo_graph.py`,
`scripts/bb_test.py`, `scripts/prism_gain.py`) into a target workspace and non-destructively
scaffolds `.agents/founder_dna.md`, `.agents/couplings.json`, `.blackbox/BATON.md`, and
`.gitignore` (`.blackbox/`). Never overwrites existing `AGENTS.md`, `.agents/founder_dna.md`,
or `~/.gemini/AGENTS.md`.

`--with-hooks` registers PreToolUse guards for Claude Code (`Bash` + `Read`, per-matcher
idempotent upgrade), Cursor, and OpenCode. (Google Antigravity and Codex CLI do not execute
Claude/OpenCode hooks; they rely on `context-hygiene.md` and `AGENTS.md`.)
`--with-3d` (opt-in) installs `scripts/bb_3d.py` for `bb_test.py --kind 3d` and the large
3D-artifact read redirect; it never touches an existing `.agents/bb_test.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any

KIT_ROOT = Path(__file__).resolve().parent
RULE_BYTE_LIMIT = 16_000

# Deterministic Antigravity customization files (v3: 2 dedicated read-only subagents + skills).
CUSTOMIZATION_FILES: tuple[tuple[str, str], ...] = (
    ("agents/antigravity/agents/arch-watchdog.md", ".agents/agents/arch-watchdog.md"),
    ("agents/antigravity/agents/diff-falsifier.md", ".agents/agents/diff-falsifier.md"),
    ("agents/antigravity/skills/baton/SKILL.md", ".agents/skills/baton/SKILL.md"),
    ("agents/antigravity/skills/baton/resources/BATON.template.md", ".agents/skills/baton/resources/BATON.template.md"),
    ("agents/antigravity/skills/prism-loop/SKILL.md", ".agents/skills/prism-loop/SKILL.md"),
)

# Unified global Antigravity plugin bundle (`~/.gemini/config/plugins/prompt-prism/`).
GLOBAL_PLUGIN_FILES: tuple[tuple[str, str, bool], ...] = (
    ("agents/antigravity/plugin.json", "plugin.json", False),
    ("agents/antigravity/hooks.json", "hooks.json", False),
    ("templates/hooks/prism_guard.py", "hooks/prism_guard.py", True),
    ("agents/antigravity/rules/context-hygiene.md", "rules/context-hygiene.md", False),
    ("agents/antigravity/skills/baton/SKILL.md", "skills/baton/SKILL.md", False),
    ("agents/antigravity/skills/baton/resources/BATON.template.md", "skills/baton/resources/BATON.template.md", False),
    ("agents/antigravity/skills/prism-loop/SKILL.md", "skills/prism-loop/SKILL.md", False),
    ("agents/antigravity/agents/arch-watchdog.md", "agents/arch-watchdog.md", False),
    ("agents/antigravity/agents/diff-falsifier.md", "agents/diff-falsifier.md", False),
)

# Deterministic helper scripts (installed if missing; updated on diff only with --force-scripts).
SCRIPT_FILES: tuple[tuple[str, str], ...] = (
    ("scripts/repo_graph.py", "scripts/repo_graph.py"),
    ("scripts/bb_test.py", "scripts/bb_test.py"),
    ("scripts/prism_gain.py", "scripts/prism_gain.py"),
    ("scripts/prism_diff.py", "scripts/prism_diff.py"),
    ("scripts/prism_gate.py", "scripts/prism_gate.py"),
    ("scripts/prism_packet.py", "scripts/prism_packet.py"),
)

# Optional 3D artifact checker (installed ONLY when --with-3d is passed; same sync as scripts).
THREE_D_FILES: tuple[tuple[str, str], ...] = (("scripts/bb_3d.py", "scripts/bb_3d.py"),)

# Non-destructive workspace scaffolds (created ONLY if missing; never overwritten).
SCAFFOLD_FILES: tuple[tuple[str, str], ...] = (
    ("templates/founder_dna.template.md", ".agents/founder_dna.md"),
    ("templates/couplings.template.json", ".agents/couplings.json"),
    ("templates/BATON.template.md", ".blackbox/BATON.md"),
)

# Optional cross-harness shell guard hooks (installed ONLY when --with-hooks is passed).
HOOK_FILES: tuple[tuple[str, str, bool], ...] = (
    ("templates/hooks/prism_guard.py", ".agents/hooks/prism_guard.py", True),
    ("templates/hooks/opencode-prism-guard.js", ".opencode/plugins/prism-guard.js", False),
)
HOOK_GUARD_MARKER = "prism_guard.py"
CLAUDE_GUARD_MATCHERS: tuple[str, ...] = ("Bash", "Read")
CLAUDE_SETTINGS_REL = ".claude/settings.json"
CURSOR_HOOKS_REL = ".cursor/hooks.json"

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


def _python_cmd() -> str:
    return "python" if os.name == "nt" else "python3"


def _has_claude_guard(entries: list[Any]) -> bool:
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        cmd = entry.get("command")
        if isinstance(cmd, str) and HOOK_GUARD_MARKER in cmd:
            return True
        nested = entry.get("hooks")
        if isinstance(nested, list):
            for item in nested:
                if isinstance(item, dict):
                    item_cmd = item.get("command")
                    if isinstance(item_cmd, str) and HOOK_GUARD_MARKER in item_cmd:
                        return True
    return False


def _entry_has_guard(entry: Any) -> bool:
    return isinstance(entry, dict) and _has_claude_guard([entry])


def _claude_guarded_matchers(entries: list[Any]) -> set[str]:
    """Return which of CLAUDE_GUARD_MATCHERS already route to prism_guard.py."""
    covered: set[str] = set()
    for entry in entries:
        if not _entry_has_guard(entry):
            continue
        matcher = entry.get("matcher")
        if not isinstance(matcher, str) or matcher.strip() in ("", "*"):
            covered.update(CLAUDE_GUARD_MATCHERS)  # match-all entry covers every tool
            continue
        parts = {p.strip() for p in matcher.split("|")}
        covered.update(m for m in CLAUDE_GUARD_MATCHERS if m in parts)
    return covered


def _anchor_claude_guards(entries: list[Any], command: str) -> bool:
    """Rewrite guards older kits registered with a relative path.

    Hooks run in the session's current directory. From a subfolder Python cannot find a relative
    script and exits 2, which Claude Code treats as "block this tool call".
    """
    changed = False
    for entry in entries:
        for hook in (entry.get("hooks") or []) if isinstance(entry, dict) else []:
            old = hook.get("command") if isinstance(hook, dict) else None
            if isinstance(old, str) and re.fullmatch(r"python3? \.agents/hooks/prism_guard\.py --harness claude", old):
                hook["command"] = command
                changed = True
    return changed


def _merge_claude_hooks(dst: Path, *, py_cmd: str, dry_run: bool) -> dict[str, str]:
    command = f'{py_cmd} "${{CLAUDE_PROJECT_DIR}}/.agents/hooks/prism_guard.py" --harness claude'

    def _guard_entry(matcher: str) -> dict[str, Any]:
        return {
            "matcher": matcher,
            "hooks": [
                {
                    "type": "command",
                    "command": command,
                }
            ],
        }

    if dst.exists():
        try:
            data = json.loads(dst.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"action": "SKIP", "path": str(dst), "detail": "malformed JSON (preserved)"}
        if not isinstance(data, dict):
            return {"action": "SKIP", "path": str(dst), "detail": "malformed JSON (preserved)"}

        hooks = data.get("hooks")
        if hooks is None:
            hooks = {}
            data["hooks"] = hooks
        elif not isinstance(hooks, dict):
            return {
                "action": "SKIP",
                "path": str(dst),
                "detail": "unexpected hooks schema (preserved)",
            }

        pre_tool = hooks.get("PreToolUse")
        if pre_tool is None:
            pre_tool = []
            hooks["PreToolUse"] = pre_tool
        elif not isinstance(pre_tool, list):
            return {
                "action": "SKIP",
                "path": str(dst),
                "detail": "unexpected PreToolUse schema (preserved)",
            }

        anchored = _anchor_claude_guards(pre_tool, command)
        missing = [m for m in CLAUDE_GUARD_MATCHERS if m not in _claude_guarded_matchers(pre_tool)]
        if not missing and not anchored:
            return {
                "action": "UNCHANGED",
                "path": str(dst),
                "detail": "prism_guard.py already registered",
            }

        pre_tool.extend(_guard_entry(m) for m in missing)
        action = "UPDATE"
        detail = f"merged PreToolUse {'+'.join(missing)} guard" if missing else "anchored guard path to the project root"
    else:
        data = {"hooks": {"PreToolUse": [_guard_entry(m) for m in CLAUDE_GUARD_MATCHERS]}}
        action = "CREATE"
        detail = f"added PreToolUse {'+'.join(CLAUDE_GUARD_MATCHERS)} guard"

    payload = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(payload)
    return {
        "action": f"DRY-RUN {action}" if dry_run else action,
        "path": str(dst),
        "detail": detail,
    }


def _has_cursor_guard(entries: list[Any]) -> bool:
    for entry in entries:
        if isinstance(entry, dict):
            cmd = entry.get("command")
            if isinstance(cmd, str) and HOOK_GUARD_MARKER in cmd:
                return True
        elif isinstance(entry, str) and HOOK_GUARD_MARKER in entry:
            return True
    return False


def _merge_cursor_hooks(dst: Path, *, py_cmd: str, dry_run: bool) -> dict[str, str]:
    guard_entry: dict[str, Any] = {
        "command": f"{py_cmd} .agents/hooks/prism_guard.py --harness cursor",
    }

    if dst.exists():
        try:
            data = json.loads(dst.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"action": "SKIP", "path": str(dst), "detail": "malformed JSON (preserved)"}
        if not isinstance(data, dict):
            return {"action": "SKIP", "path": str(dst), "detail": "malformed JSON (preserved)"}

        data.setdefault("version", 1)
        hooks = data.get("hooks")
        if hooks is None:
            hooks = {}
            data["hooks"] = hooks
        elif not isinstance(hooks, dict):
            return {
                "action": "SKIP",
                "path": str(dst),
                "detail": "unexpected hooks schema (preserved)",
            }

        before_shell = hooks.get("beforeShellExecution")
        if before_shell is None:
            before_shell = []
            hooks["beforeShellExecution"] = before_shell
        elif not isinstance(before_shell, list):
            return {
                "action": "SKIP",
                "path": str(dst),
                "detail": "unexpected beforeShellExecution schema (preserved)",
            }

        if _has_cursor_guard(before_shell):
            return {
                "action": "UNCHANGED",
                "path": str(dst),
                "detail": "prism_guard.py already registered",
            }

        before_shell.append(guard_entry)
        action = "UPDATE"
        detail = "merged beforeShellExecution guard"
    else:
        data = {"version": 1, "hooks": {"beforeShellExecution": [guard_entry]}}
        action = "CREATE"
        detail = "added beforeShellExecution guard"

    payload = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(payload)
    return {
        "action": f"DRY-RUN {action}" if dry_run else action,
        "path": str(dst),
        "detail": detail,
    }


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


# Exact v2.2 and v2.3 template text so custom rules with similar headings survive.
_LEGACY_DISPATCH = (
    ('- **3-Gate Auto-Bypass & Warm Cache:** Handle clear 1–2 file fixes directly. Pin **1 warm '
     '`@prompt-prism`** per session via `send_message` on 3+ file, cross-layer, visual, or ambiguous '
     'tasks (re-spawn ONLY on restart, model change, user cancel, or `>50%` context bloat). Reuse idle '
     'workers via `send_message` for warm same-file follow-ups; spawn fresh for parallel lanes, '
     'unrelated modules, or clean-slate pivots.'),
    ('- **Context Firewall (`@scout-medic`):** Delegate 5+ file codebase scouting or `.blackbox/` '
     'failure triage to `@scout-medic` (`flash` model, `< 180`-token summaries).'),
    ('- `[COOK]`: Single-session multi-wave execution (`TASK0_THEN_FANOUT_IF_SIGNATURE_CHANGES` / '
     '`LOCK-CHECK: CLEAN` parallel fan-out; add oracle first on `WAVE0_ADD_ORACLE_THEN_EDIT`); pause '
     'only on UX taste ambiguity or an unresolvable oracle failure.'),
    ('- `[REDTEAM]`: Wake `@prompt-prism` Mode 4 strictly read-only (`0` file/DB mutations) to falsify '
     'the premise before any code edits.'),
    ('- Pin **1 warm `@prompt-prism`** (`Reality Compiler & Falsification Ratchet`) via `send_message` '
     'on 3+ file, cross-layer, visual, or ambiguous tasks (re-spawn ONLY on restart, model change, user '
     'cancel, or `>50%` bloat).'),
    ('- Delegate 5+ file scouting or `.blackbox/` failure triage to `@scout-medic` (`Context Firewall & '
     'Signature Extractor`, `< 180`-token sensor summaries).'),
    ('- Reuse idle workers via `send_message` for warm same-file follow-ups; spawn fresh for parallel '
     'lanes, unrelated modules, or clean-slate pivots.'),
)


def _migrate_solo(path: Path, kit_root: Path, dry_run: bool) -> dict[str, str]:
    """Replace known dispatch bullets only, preserving unrelated bytes and human overrides."""
    original = path.read_bytes()
    text = original.decode("utf-8")
    marker = "<!-- PromptPrism SOLO v2.4 -->"
    result = {"action": "SKIP", "path": str(path), "detail": "no legacy routing matched"}
    if marker in text or "## 5. PromptPrism v3 workflow" in text or "## 5. PromptPrism v2.4 workflow" in text:
        result["detail"] = "SOLO already installed"
        return result
    template = (kit_root / AGENTS_TEMPLATE_REL).read_text(encoding="utf-8")
    split_hdr = "## 5. PromptPrism v3 workflow\n" if "## 5. PromptPrism v3 workflow\n" in template else "## 5. PromptPrism v2.4 workflow\n"
    policy = template.split(split_hdr, 1)[1].strip()
    lines = []
    changed = protected = False
    for raw in text.splitlines(keepends=True):
        line = raw.strip()
        if "@HITL_OVERRIDE:START" in line:
            protected = True
        if protected:
            lines.append(raw)
            if "@HITL_OVERRIDE:END" in line:
                protected = False
            continue
        # SlicerCraft combines legacy dispatch and its own roster on one line.
        if (line.startswith("- **Bypass & Team:**") and "warm " in line and "@prompt-prism" in line
                and "@scout-medic" in line and " Team: " in raw):
            raw = "- **Team:** " + raw.split(" Team: ", 1)[1]
            changed = True
        elif line.startswith(_LEGACY_DISPATCH):
            rule = next(old for old in _LEGACY_DISPATCH if line.startswith(old))
            changed = True
            if line == rule:
                continue
            raw = raw.replace(rule, "-", 1)
        lines.append(raw)
    if not changed:
        return result
    if protected:
        raise ValueError(f"Unclosed HITL override in {path}")
    nl = "\r\n" if "\r\n" in text else "\n"
    replacement = (marker + "\n## PromptPrism workflow\n\n" + policy + "\n").replace("\n", nl)
    updated = ("".join(lines) + nl + replacement).encode("utf-8")
    backup = path.parent / ".blackbox" / ("AGENTS.before-solo-" + hashlib.sha256(original).hexdigest()[:12] + ".md")
    if not dry_run:
        backup.parent.mkdir(parents=True, exist_ok=True)
        if not backup.exists():
            backup.write_bytes(original)
        if backup.read_bytes() != original or path.read_bytes() != original:
            raise ValueError(f"Concurrent AGENTS change or backup mismatch at {path}")
        path.write_bytes(updated)
    result.update(action="DRY-RUN MIGRATE" if dry_run else "MIGRATE", detail=f"SOLO rules, backup {backup}")
    return result


def install_workspace(
    target: Path,
    *,
    install_global_rule: bool = False,
    with_hooks: bool = False,
    with_3d: bool = False,
    dry_run: bool = False,
    force_scripts: bool = False,
    init_agents: bool = False,
    migrate_solo: bool = False,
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

    # 2b. Optional 3D artifact checker (opt-in via --with-3d; never touches .agents/bb_test.json)
    if with_3d:
        for src_rel, dst_rel in THREE_D_FILES:
            src_3d = kit_root / src_rel
            if not src_3d.is_file():
                actions.append(
                    {
                        "action": "SKIP",
                        "path": str(target_abs / dst_rel),
                        "detail": f"kit source missing: {src_3d.as_posix()} (--with-3d skipped)",
                    }
                )
                continue
            actions.append(
                _sync_file(
                    src_3d,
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

    # 4. AGENTS.md preservation, except for explicit SOLO migrations
    agents_md = target_abs / "AGENTS.md"
    if agents_md.exists() and migrate_solo:
        actions.append(_migrate_solo(agents_md, kit_root, dry_run))
    elif agents_md.exists():
        actions.append(
            {
                "action": "SKIP",
                "path": str(agents_md),
                "detail": "existing AGENTS.md preserved",
            }
        )
    elif init_agents or migrate_solo:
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

    # 6. Optional shell guard hooks (opt-in via --with-hooks; zero hook files when omitted)
    if with_hooks:
        py_cmd = _python_cmd()
        for src_rel, dst_rel, is_exec in HOOK_FILES:
            actions.append(
                _sync_file(
                    kit_root / src_rel,
                    target_abs / dst_rel,
                    allow_overwrite=True,
                    dry_run=dry_run,
                    executable=is_exec,
                )
            )
        actions.append(
            _merge_claude_hooks(
                target_abs / CLAUDE_SETTINGS_REL,
                py_cmd=py_cmd,
                dry_run=dry_run,
            )
        )
        actions.append(
            _merge_cursor_hooks(
                target_abs / CURSOR_HOOKS_REL,
                py_cmd=py_cmd,
                dry_run=dry_run,
            )
        )

    # 8. Optional global micro-rule (never touches ~/.gemini/AGENTS.md)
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


def _remove_path(path: Path, *, dry_run: bool, reason: str) -> dict[str, str]:
    if not path.exists() and not path.is_symlink():
        return {"action": "SKIP", "path": str(path), "detail": "not present"}
    if not dry_run:
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as exc:
            if path.is_dir() and not path.is_symlink():
                for root, dirs, files in os.walk(path, topdown=False):
                    for name in files:
                        try:
                            (Path(root) / name).unlink()
                        except OSError:
                            pass
                    for name in dirs:
                        try:
                            (Path(root) / name).rmdir()
                        except OSError:
                            pass
                try:
                    path.rmdir()
                except OSError:
                    pass
            if path.exists() or path.is_symlink():
                detail = f"locked by running process ({exc.strerror or exc}); restart host then remove"
                return {"action": "WARN", "path": str(path), "detail": detail}
    return {"action": "DRY-RUN REMOVE" if dry_run else "REMOVE", "path": str(path), "detail": reason}


def uninstall_global(
    *,
    dry_run: bool = False,
    home_dir: Path | None = None,
) -> list[dict[str, str]]:
    """Remove legacy loose global PromptPrism rules/skills, telemetry UI, and global plugin."""
    home = (home_dir or Path.home()).resolve()
    targets: tuple[tuple[Path, str], ...] = (
        (home / ".gemini" / "config" / "rules" / "context-hygiene.md", "legacy loose global rule"),
        (home / ".gemini" / "config" / "skills" / "baton", "legacy loose global baton skill"),
        (home / ".gemini" / "antigravity" / "skills" / "baton", "legacy duplicate antigravity baton skill"),
        (home / ".gemini" / "config" / "plugins" / "prism-telemetry-ui", "retired telemetry UI MCP plugin"),
        (home / ".gemini" / "config" / "plugins" / "prompt-prism", "existing global prompt-prism plugin"),
    )
    return [_remove_path(p, dry_run=dry_run, reason=reason) for p, reason in targets]


def install_global_plugin(
    *,
    dry_run: bool = False,
    kit_root: Path = KIT_ROOT,
    home_dir: Path | None = None,
) -> list[dict[str, str]]:
    """Install unified PromptPrism v3 global Antigravity plugin into ~/.gemini/config/plugins/prompt-prism/."""
    home = (home_dir or Path.home()).resolve()
    plugin_root = home / ".gemini" / "config" / "plugins" / "prompt-prism"
    actions: list[dict[str, str]] = []
    # Remove loose legacy rules/skills and retired telemetry UI so zero duplicates remain.
    for legacy, reason in (
        (home / ".gemini" / "config" / "rules" / "context-hygiene.md", "superseded by plugin rule"),
        (home / ".gemini" / "config" / "skills" / "baton", "superseded by plugin baton skill"),
        (home / ".gemini" / "antigravity" / "skills" / "baton", "duplicate legacy baton skill"),
        (home / ".gemini" / "config" / "plugins" / "prism-telemetry-ui", "retired telemetry UI plugin"),
    ):
        if legacy.exists() or legacy.is_symlink():
            actions.append(_remove_path(legacy, dry_run=dry_run, reason=reason))

    rule_src = kit_root / "agents" / "antigravity" / "rules" / "context-hygiene.md"
    if rule_src.stat().st_size >= RULE_BYTE_LIMIT:
        raise ValueError(f"Plugin rule {rule_src} exceeds {RULE_BYTE_LIMIT}-byte Antigravity limit")

    for src_rel, dst_rel, is_exec in GLOBAL_PLUGIN_FILES:
        actions.append(_sync_file(kit_root / src_rel, plugin_root / dst_rel, allow_overwrite=True, dry_run=dry_run, executable=is_exec))

    # Check ~/.gemini/config/config.json to warn if prompt-prism was manually disabled.
    cfg_path = home / ".gemini" / "config" / "config.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            entry = (cfg.get("plugins") or {}).get("prompt-prism") if isinstance(cfg, dict) else None
            if isinstance(entry, dict) and entry.get("enabled") is False:
                actions.append({"action": "WARN", "path": str(cfg_path), "detail": "plugins.prompt-prism.enabled is false; enable in Antigravity"})
        except (OSError, ValueError):
            pass
    return actions


def clean_workspace_duplicates(target: Path, *, dry_run: bool = False) -> list[dict[str, str]]:
    """Remove shadowed workspace v2.4 agents/skills/telemetry-UI while preserving scripts, rules, and custom plugins."""
    target_abs = target.resolve()
    candidates: tuple[tuple[Path, str], ...] = (
        (target_abs / ".agents" / "agents" / "prompt-prism.md", "shadowed v2.4 workspace agent"),
        (target_abs / ".agents" / "agents" / "scout-medic.md", "shadowed v2.4 workspace agent"),
        (target_abs / ".agents" / "skills" / "baton", "shadowed workspace baton skill"),
        (target_abs / ".agents" / "plugins" / "prism-telemetry-ui", "retired workspace telemetry UI plugin"),
        (target_abs / ".agents" / "plugins" / "prompt-prism", "shadowed workspace prompt-prism plugin"),
    )
    actions = [_remove_path(p, dry_run=dry_run, reason=reason) for p, reason in candidates if p.exists() or p.is_symlink()]
    if not actions:
        actions.append({"action": "UNCHANGED", "path": str(target_abs / ".agents"), "detail": "no shadowed duplicates found"})
    return actions


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prism_init.py",
        description="Install PromptPrism v3 workspace tools or unified global Antigravity plugin.",
    )
    parser.add_argument(
        "--target",
        default=None,
        help="Target workspace directory to install PromptPrism v3 tools into.",
    )
    parser.add_argument(
        "--install-global-plugin",
        action="store_true",
        help="Install unified global Antigravity plugin into ~/.gemini/config/plugins/prompt-prism/ and prune legacy loose files.",
    )
    parser.add_argument(
        "--uninstall-global",
        action="store_true",
        help="Remove global PromptPrism plugin, legacy loose rules/skills, and retired telemetry UI plugin.",
    )
    parser.add_argument(
        "--clean-workspace-duplicates",
        action="store_true",
        help="Remove shadowed v2.4 workspace agents/skills/telemetry-UI while preserving scripts, rules, and custom plugins.",
    )
    parser.add_argument(
        "--install-global-rule",
        action="store_true",
        help="Install standalone ~/.gemini/config/rules/context-hygiene.md (prefer --install-global-plugin).",
    )
    parser.add_argument(
        "--with-hooks",
        action="store_true",
        help="Opt-in: install PreToolUse guards for Claude Code, Cursor, and OpenCode.",
    )
    parser.add_argument(
        "--with-3d",
        action="store_true",
        help="Opt-in: install scripts/bb_3d.py (bb_test.py --kind 3d; .gcode/.stl/.step checks).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned operations without creating or modifying any files.",
    )
    parser.add_argument(
        "--force-scripts",
        action="store_true",
        help="Overwrite existing scripts/{repo_graph,bb_test,prism_gain,prism_diff,prism_gate,prism_packet}.py if they differ.",
    )
    parser.add_argument(
        "--init-agents",
        action="store_true",
        help="Create AGENTS.md from templates/AGENTS.template.md ONLY if missing (never overwrites).",
    )
    parser.add_argument(
        "--migrate-solo", action="store_true",
        help="Update recognized PromptPrism routing in AGENTS.md with a backup, or create it if absent.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.target and not args.install_global_plugin and not args.uninstall_global:
        parser.error("Provide --target <dir>, --install-global-plugin, or --uninstall-global.")

    mode_banner = "[DRY-RUN] " if args.dry_run else ""
    try:
        if args.uninstall_global:
            actions = uninstall_global(dry_run=args.dry_run)
            print(f"{mode_banner}PromptPrism v3 global uninstall")
            for item in actions:
                print(f"  [{item['action']:<14}] {item['path']} ({item['detail']})")

        if args.install_global_plugin:
            actions = install_global_plugin(dry_run=args.dry_run)
            print(f"{mode_banner}PromptPrism v3 global Antigravity plugin install")
            for item in actions:
                print(f"  [{item['action']:<14}] {item['path']} ({item['detail']})")

        if args.target:
            target_path = Path(args.target)
            if args.clean_workspace_duplicates:
                dup_actions = clean_workspace_duplicates(target_path, dry_run=args.dry_run)
                print(f"{mode_banner}PromptPrism v3 workspace duplicate cleanup -> {target_path.resolve()}")
                for item in dup_actions:
                    print(f"  [{item['action']:<14}] {item['path']} ({item['detail']})")
            else:
                actions = install_workspace(
                    target_path,
                    install_global_rule=args.install_global_rule,
                    with_hooks=args.with_hooks,
                    with_3d=args.with_3d,
                    dry_run=args.dry_run,
                    force_scripts=args.force_scripts,
                    init_agents=args.init_agents,
                    migrate_solo=args.migrate_solo,
                )
                print(f"{mode_banner}PromptPrism v3 workspace install -> {target_path.resolve()}")
                for item in actions:
                    print(f"  [{item['action']:<14}] {item['path']} ({item['detail']})")

                target_agents = target_path.resolve() / "AGENTS.md"
                if not target_agents.exists() and not args.init_agents:
                    print(
                        "  [TIP           ] No AGENTS.md found in target. Copy templates/AGENTS.template.md "
                        "or pass --init-agents to scaffold a Sniper Spine."
                    )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
