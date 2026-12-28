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

**Done means the whole request works, not that the checks are green.**

1. **Before editing, list what must be true at the end:** what was asked, what must keep working, and what the person would expect without saying it.
2. **Look before you choose where to edit.** Find what causes or controls the behavior, and everything that depends on it or does the same thing: callers, other screens, saved data, settings, docs. Search; do not guess.
3. **Do all of it.** If you leave something out because it is risky or was not asked for, say so.
4. **Before finishing, try to prove yourself wrong.** Go through the list from step 1 and try a case you have not tried yet. Then run `python scripts/bb_test.py --changed` and `python scripts/prism_gate.py --check`, and read every warning. PASS means no known problem in what you changed. It cannot see what you forgot.

- SOLO by default (Tier 0): no helpers. Only an explicit user request (`[DUO]`, `[WATCHDOG]`, `[PRISM-LOOP]`) or workspace `loop_policy: auto_gated` starts read-only `arch-watchdog` or `diff-falsifier`. A no-agent request always wins.
- Preserve `@HITL_OVERRIDE`. Run `/baton` before `/compact`. Leave visual checks to people unless requested.
