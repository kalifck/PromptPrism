---
trigger: always_on
description: "PromptPrism v2.4 solo context hygiene."
---

# Context Hygiene (PromptPrism v2.4)
- SOLO uses zero helpers, regardless of file count, failures or context pressure. Plan and review inline. Only an explicit user request such as [DUO] allows one isolated read-only helper per task. No history inheritance, nesting or replacements. Stay solo without isolation or when delegation is forbidden.
- Ground once. Retrieve missing spans via `python scripts/repo_graph.py --context file::symbol` or `--slice file::start-end`. Reuse unchanged evidence.
- Run `python scripts/bb_test.py --changed` and project gates. Slice failures with `--show 1 --max-lines 24`. Verify changed contracts with `--verify-couplings`.
- Run /baton before /compact. Preserve @HITL_OVERRIDE. Leave visual QA to people unless requested.
