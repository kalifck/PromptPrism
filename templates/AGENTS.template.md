# Project Technical Spine (`AGENTS.md`)

> **Sniper Spine Budget:** Keep this file `800–1,400` tokens (`< 8 KB`). Store only hard technical invariants, boundary contracts, `DO NOT` anti-prior laws, and exact verification commands. Product taste belongs in `.agents/founder_dna.md`; ephemeral session state belongs in `.blackbox/BATON.md`.

---

## 1. System Boundaries & Ownership
- **Core vs. Edge Direction:** `<core/>` modules MUST remain acyclic and MUST NEVER import UI, CLI, or transport adapters.
- **Cross-Language / Dark-Matter Couplings:** Declare every Python ↔ JS/TS, shader/buffer, SQL, or CLI wire contract in `.agents/couplings.json` so `scripts/repo_graph.py` surfaces and verifies it.
- **Protected Artifacts:** Never mutate committed fixtures in `<tests/fixtures/>` during tests; write runtime logs only under `.blackbox/` (gitignored).

---

## 2. Boundary Types & Physical Units
- **Canonical Units & Coordinates:** Specify exact units and conventions here (e.g., lengths in `mm` float64, angles in `rad`, timestamps in UTC ISO-8601 `Z`, row-major `[N, C]` strides).
- **Wire / Schema Contracts:**
  - `<API / IPC / file format #1>`: exact field names, nullable semantics, version tag, and backward-compatibility rule.
  - `<API / IPC / file format #2>`: exact column indices, enum literals, or binary byte order (`little-endian`).
- **Determinism & Precision:** State rounding tolerances, fixed RNG seeds, and float epsilons (`abs <= 1e-6`).

---

## 3. Anti-Prior `DO NOT` Laws
- **DO NOT** introduce silent fallback defaults that override explicit user/session parameters (Top-4 Bug `b`).
- **DO NOT** rely on import-time side effects, global mutable singletons, or circular module initialization (Top-4 Bug `a`).
- **DO NOT** add third-party runtime dependencies without explicit approval in `.agents/founder_dna.md`.
- **DO NOT** weaken assertions, skip failing tests, or bypass `scripts/bb_test.py`.
- **DO NOT** overwrite human `@HITL_OVERRIDE` directives inside `.blackbox/BATON.md`.

---

## 4. Verification & Blackbox Commands
- **Primary Test & Gate Suite (Silent-Pass Wrappers):**
  - Changed-only pass: `python scripts/bb_test.py --changed` -> 1-line `PASS [<summary> | <elapsed>s]`
  - Diff-scoped deterministic gate: `python scripts/prism_gate.py --check --analyzers <files...>`
  - Full suite: `python scripts/bb_test.py`
  - `UNVERIFIED` (exit 3) means nothing was proven. Report it; never call it a pass.
  - Failure slice: `python scripts/bb_test.py --show "<test_id>" --max-lines 40`
- **AST Blast-Radius, Stage-0 Packet & Couplings Pre-Flight:**
  - Route check: `python scripts/prism_packet.py --route --phase pre <files...>`
  - Impact / Skeleton: `python scripts/repo_graph.py --impact "<symbol_or_file>"` | `--skeleton <files...>`
  - Cross-file contracts: `python scripts/repo_graph.py --verify-couplings --check-refs`
- **Static Checks:** `<add lint / typecheck / build command here, e.g. ruff check, ty check, biome lint>`

---

## 5. PromptPrism v3 workflow

**SOLO by default.** Use zero helpers on Tier 0 (`FAST_PATH`). Plan, inspect, edit, test and review inline. Only an explicit user request (`[DUO]`, `[WATCHDOG]`, `[PRISM-LOOP]`) or workspace `loop_policy: auto_gated` invokes structurally read-only `arch-watchdog` (Tier 1/2) or single-pass proof-gated `diff-falsifier` (Tier 2 post-gate). No inherited thread, nested delegation, or automatic ping-pong loops. A no-agent request always wins.

- Ground once in this file, relevant founder preferences and the active baton. Preserve `@HITL_OVERRIDE`. Reuse verified facts until the file changes. Use `python scripts/repo_graph.py --context file::symbol`, `--slice file::start-end`, or `--skeleton file`. Avoid dumping whole files and logs.
- `[SNIPER]` uses DIRECT_SURGERY on the owning symbol. `[COOK]` handles sequential changes. Lock shared signatures first (`WAVE0_ADD_ORACLE_THEN_EDIT` adds a regression check first). `[REDTEAM]` challenges the premise inline before editing; `[WATCHDOG]` / `[PRISM-LOOP]` runs the deterministic Stage-0 packet (`prism_packet.py --packet`) before edits.
- Check defaults, import order, wire keys, units and side effects. Verify with `python scripts/prism_gate.py --check --analyzers`, `python scripts/bb_test.py --changed`, the project gate and `--verify-couplings` for contract edits. Inspect one failure via `--show 1 --max-lines 24`. Hand off visual checks unless requested.
- Run `/baton` before `/compact`. Retain the goal, decisions, failed approaches, changed symbols and next check. Never copy raw transcripts.
