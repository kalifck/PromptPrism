---
trigger: always_on
description: "PromptPrism v2 global context hygiene micro-rule."
---

# Context Hygiene (PromptPrism v2)
- Run tests via `python scripts/bb_test.py` when present (1-line `PASS`; inspect failures with `--show "<id>" --max-lines 40`).
- Query `python scripts/repo_graph.py --impact` and `--lock-check` before broad grepping on multi-file edits.
- Delegate 5+ file scouting or `.blackbox/` log triage to `@scout-medic`.
- Invoke `@prompt-prism` (spawn once, reuse warm) on 3+ file, cross-layer, or visual tasks; bypass on 1–2 file tweaks.
- Run `/baton` before `/compact` and obey `@HITL_OVERRIDE` in `.blackbox/BATON.md`.
