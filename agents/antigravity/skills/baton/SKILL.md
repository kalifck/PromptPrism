---
name: baton
description: >-
  Update machine-owned session handoff sections in .blackbox/BATON.md without
  overwriting human @HITL_OVERRIDE directives, then output the exact /compact
  re-hydration command. Use when invoking /baton before compacting or switching sessions.
---

# `/baton` — HITL Post-Compaction Handoff Skill

Use this procedure to checkpoint active session state into `.blackbox/BATON.md` before running `/compact` or pausing work, while preserving human `@HITL_OVERRIDE` directives verbatim.

## Steps

1. **Read Current Baton:**
   - Read `.blackbox/BATON.md` if it exists.
   - If missing, initialize from [BATON.template.md](./resources/BATON.template.md) (or create the standard structure with an empty `<!-- @HITL_OVERRIDE:START -->` ... `<!-- @HITL_OVERRIDE:END -->` block).
2. **Freeze `@HITL_OVERRIDE` (STRICTLY READ-ONLY FOR AGENTS):**
   - Extract everything inside `<!-- @HITL_OVERRIDE:START -->` and `<!-- @HITL_OVERRIDE:END -->` (or the `## @HITL_OVERRIDE` section).
   - **NEVER** edit, rephrase, summarize, or remove any human text inside `@HITL_OVERRIDE`. Preserve it byte-for-byte in the written file.
3. **Collect Live Machine Metadata:**
   - Capture UTC ISO-8601 timestamp for `UPDATED_AT` (e.g., `2026-12-20T03:45:00Z`).
   - Run `git rev-parse --short HEAD` and `git status --porcelain` to populate `GIT_HEAD_SHA` (append `(dirty)` if uncommitted changes exist).
4. **Update ONLY Machine Sections (`< 60` lines total):**
   - `UPDATED_AT`: UTC timestamp.
   - `GIT_HEAD_SHA`: short SHA + clean/dirty tag.
   - `ACTIVE_OBJECTIVE`: 1–3 bullets describing the exact active goal and current phase.
   - `LOCKED_DECISIONS`: settled architecture, file locks, wire contracts, or constraints not to revisit.
   - `GRAVEYARD`: failed approaches + concise root-cause reason so neither workers nor PromptPrism re-prescribe them. Once a scar has bitten twice or must outlive BATON pruning, graduate it in one command via `python scripts/repo_graph.py --graduate-adr "<title>" --why "..." --rule "..."` (auto-populates `touches:` from dirty git files).
   - `NEXT_VERIFY`: exact verification command (prefer `python scripts/bb_test.py ...`) to run immediately after re-hydration.
5. **Verify Preservation:**
   - Re-read `.blackbox/BATON.md` and confirm `@HITL_OVERRIDE` matches the prior file verbatim and every machine section is populated.
6. **Emit the Exact `/compact` Re-Hydration Command:**
   Output the following block verbatim for the user:

```text
Run `/compact`, then paste this re-hydration prompt:

Re-hydrate from `.blackbox/BATON.md`, `AGENTS.md`, and `.agents/founder_dna.md`. Obey `@HITL_OVERRIDE` verbatim, respect `LOCKED_DECISIONS`, do not repeat anything in `GRAVEYARD`, verify `GIT_HEAD_SHA` against `git rev-parse --short HEAD`, and run `NEXT_VERIFY` before making new edits.
```
