---
trigger: always_on
description: "PromptPrism v3 solo-first context hygiene and deterministic gate routing."
---

# Context Hygiene (PromptPrism v3)
- Done means the whole request works, not green checks. List what must be true, find everything involved, then test your list. Name what you left out.
- SOLO by default (zero helpers on Tier 0). Only explicit user requests (`[DUO]`, `[WATCHDOG]`, `[PRISM-LOOP]`) or workspace `loop_policy: auto_gated` invoke `arch-watchdog` / `diff-falsifier`.
- Ground once. When `scripts/repo_graph.py` exists, retrieve missing spans via `--context file::symbol`, `--slice file::start-end`, or `--skeleton file`.
- When `scripts/bb_test.py` / `scripts/prism_gate.py` exist, run `python scripts/bb_test.py --changed`, `python scripts/prism_gate.py --check`, and `--verify-couplings`. Slice failures via `--show 1 --max-lines 24`. `UNVERIFIED` (exit 3) is not a pass.
- Run `/baton` before `/compact`. Preserve `@HITL_OVERRIDE`. Leave visual QA to people unless requested.
