---
trigger: always_on
description: "PromptPrism v2 global context hygiene micro-rule."
---

# Context Hygiene (PromptPrism v2)
- Wrap `pytest`/`mypy`/`ruff`/`tsc`/`npm test` via `python scripts/bb_test.py [--kind ...]` (1-line `PASS`; `--show 1` on fail).
- Large `.gcode`/`.stl`/`.step`: `python scripts/bb_3d.py --summary <file>` before reading.
- Run `python scripts/repo_graph.py --impact` / `--lock-check` before broad grepping on multi-file edits.
- Delegate 5+ file scouting or `.blackbox/` triage to `@scout-medic`.
- Pin **1 warm `@prompt-prism`** (`send_message`) on 3+ file, cross-layer, or visual tasks (bypass 1–2 file tweaks); re-spawn ONLY on restart, model change, cancel, or `>50%` bloat.
- Reuse idle workers on same-file follow-ups; spawn fresh for worktrees, new modules, or pivots.
- After green `bb_test.py`, hand live UI checks to the human (3-bullet smoke list); skip browser QA unless asked.
- Run `/baton` before `/compact`; obey `@HITL_OVERRIDE` in `.blackbox/BATON.md`.
