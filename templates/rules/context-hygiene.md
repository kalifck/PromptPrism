---
trigger: always_on
description: "PromptPrism v2 global context hygiene micro-rule."
---

# Context Hygiene (PromptPrism v2)
- Wrap raw `pytest`/`mypy`/`ruff`/`tsc`/`npm test` via `python scripts/bb_test.py [--kind ...]` when present (1-line `PASS`; recall failures via `--show 1`).
- Query `python scripts/repo_graph.py --impact` and `--lock-check` before broad grepping on multi-file edits.
- Delegate 5+ file scouting or `.blackbox/` log triage to `@scout-medic`.
- Pin **1 warm `@prompt-prism`** per session via `send_message` on 3+ file, cross-layer, or visual tasks (bypass 1–2 file tweaks); re-spawn ONLY on restart, model change, user cancel, or `>50%` context bloat.
- Reuse idle workers via `send_message` for warm same-file follow-ups; spawn fresh for parallel worktrees, unrelated new modules, or clean-slate pivots.
- Run `/baton` before `/compact` and obey `@HITL_OVERRIDE` in `.blackbox/BATON.md`.
