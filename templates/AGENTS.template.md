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

## 5. Subagent & Compaction Protocol
- **3-Gate Auto-Bypass & Warm Cache:** Handle clear 1–2 file fixes directly. Pin **1 warm `@prompt-prism`** per session via `send_message` on 3+ file, cross-layer, visual, or ambiguous tasks (re-spawn ONLY on restart, model change, user cancel, or `>50%` context bloat). Reuse idle workers via `send_message` for warm same-file follow-ups; spawn fresh for parallel lanes, unrelated modules, or clean-slate pivots.
- **Mandatory Worker Receipt Line 1:** Every worker completing a `<PRISM_DIRECTIVE>` MUST open its receipt with:
  `0. PRISM ACK: <verified file::symbol> | <exact 1-line bb_test.py PASS output>`
- **Context Firewall (`@scout-medic`):** Delegate 5+ file codebase scouting or `.blackbox/` failure triage to `@scout-medic` (`flash` model, `< 180`-token summaries).
- **Compaction Handoff (`/baton`):** Before `/compact`, run `/baton` to update `.blackbox/BATON.md` (preserving `@HITL_OVERRIDE`), then re-hydrate from `BATON.md` + `AGENTS.md` + `founder_dna.md`.
