# Project Technical Spine (`AGENTS.md`)

> **Sniper Spine Budget:** Keep this file `800–1,400` tokens (`< 8 KB`). Store only hard technical invariants, boundary contracts, `DO NOT` anti-prior laws, and exact verification commands. Product taste belongs in `.agents/founder_dna.md`; ephemeral session state belongs in `.blackbox/BATON.md`.

---

## 1. System Boundaries & Ownership
- **Core vs. Edge Direction:** `<core/>` modules MUST remain acyclic and MUST NEVER import UI, CLI, or transport adapters.
- **Cross-Language / Dark-Matter Couplings:** Any Python ↔ JS/TS, shader/buffer, SQL, or CLI wire contract MUST be declared in `.agents/couplings.json` so `scripts/repo_graph.py` surfaces it during pre-flight.
- **Protected Artifacts:** Never mutate committed fixtures in `<tests/fixtures/>` during test execution; write scratch/runtime logs only under `.blackbox/` (gitignored).

---

## 2. Boundary Types & Physical Units
- **Canonical Units & Coordinates:** Specify exact physical units and conventions here (e.g., lengths in `mm` float64, angles in `rad`, timestamps in UTC ISO-8601 `Z`, array strides in row-major `[N, C]` order).
- **Wire / Schema Contracts:**
  - `<API / IPC / file format #1>`: exact field names, nullable semantics, version tag, and backward-compatibility rule.
  - `<API / IPC / file format #2>`: exact column indices, enum literals, or binary byte order (`little-endian`).
- **Determinism & Precision:** State rounding tolerances, fixed RNG seeds, and float comparison epsilons (`abs <= 1e-6`).

---

## 3. Anti-Prior `DO NOT` Laws
- **DO NOT** introduce silent fallback defaults that override explicit user/session parameters (Top-4 Bug `b`).
- **DO NOT** rely on import-time side effects, global mutable singletons, or circular module initialization (Top-4 Bug `a`).
- **DO NOT** add third-party runtime dependencies without explicit approval in `.agents/founder_dna.md`.
- **DO NOT** weaken assertions, skip failing tests, or parse unverified test stdout instead of running `scripts/bb_test.py`.
- **DO NOT** overwrite human `@HITL_OVERRIDE` directives inside `.blackbox/BATON.md`.

---

## 4. Verification & Blackbox Commands
- **Primary Test Gate (Silent-Pass Wrapper):**
  - Full suite: `python scripts/bb_test.py` -> MUST output 1 line: `PASS [<summary> | <elapsed>s]`
  - Targeted failure slice: `python scripts/bb_test.py --show "<test_id>" --max-lines 40`
- **AST Blast-Radius & Lock Pre-Flight:**
  - Impact query: `python scripts/repo_graph.py --impact "<symbol_or_file>"`
  - Parallel lock check: `python scripts/repo_graph.py --lock-check <W1_files> -- <W2_files>`
  - Refresh module map: `python scripts/repo_graph.py --write-map`
- **Static Checks:** `<add lint / typecheck / build command here, e.g. ruff check .>`

---

## 5. PromptPrism v2.4 workflow

**SOLO by default.** Use zero helpers at every project size. Plan, inspect, edit, test and review inline. File count, failures, visual work and long context never trigger delegation. Only an explicit user request such as `[DUO]` permits one read-only helper per task, with fresh isolated context. If isolation is unavailable, stay solo. Send only the goal, relevant spans or diff, constraints and one question. No inherited thread, nested delegation, replacements or automatic follow-ups. A no-agent request always wins.

- Ground once in this file, relevant founder preferences and the active baton. Preserve `@HITL_OVERRIDE`. Reuse verified facts until the file changes. Use `python scripts/repo_graph.py --context file::symbol`, then `--slice file::start-end` only for missing lines. Avoid dumping whole files and logs.
- `[SNIPER]` uses DIRECT_SURGERY on the owning symbol. `[COOK]` handles larger changes sequentially. Lock shared signatures first. If WAVE0_ADD_ORACLE_THEN_EDIT appears, add a regression check. `[REDTEAM]` challenges the premise inline before editing.
- Check defaults, import order, wire keys, units and side effects. Verify with `python scripts/bb_test.py --changed`, the project gate and `--verify-couplings` for contract edits. Inspect one failure via `--show 1 --max-lines 24`. Review scoped diffs against the original goal. Hand off visual checks unless requested.
- Run `/baton` before `/compact`. Retain the goal, decisions, failed approaches, changed symbols and next check. Never copy raw transcripts.
