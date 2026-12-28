# PromptPrism v3 (`prism-loop`) workflow

## Tier 0 — SOLO by default (zero helpers)

SOLO is the default on routine edits (`TIER0_FAST_PATH`). The main assistant plans, implements, runs deterministic checks and reviews inline. Use `[SNIPER]` for a local fix, `[COOK]` for sequential changes and `[REDTEAM]` for inline critique.

1. Ground once in applicable `AGENTS.md` constraints, relevant `.agents/founder_dna.md` preferences and `.blackbox/BATON.md`. Respect `@HITL_OVERRIDE`. Reuse verified facts until inputs change.
2. Locate the owner with bounded packets:
   ```sh
   python scripts/repo_graph.py --context src/model.py::Model.render
   python scripts/repo_graph.py --slice src/model.py::20-48
   python scripts/repo_graph.py --skeleton src/model.py web/view.js --max-bytes 4800
   python scripts/repo_graph.py --impact src/model.py --json
   ```
3. Run the deterministic 0-token gate + impacted tests:
   ```sh
   python scripts/prism_gate.py --check --analyzers <touched_files...>
   python scripts/bb_test.py --changed
   python scripts/repo_graph.py --verify-couplings --check-refs
   ```
   Both tools compare against the branch point with `origin/main`, `main` or `master`, so committed work is still checked. Override with `--base <ref>` / `--changed-base <ref>`.

   | Exit | Meaning |
   |---|---|
   | 0 `PASS` | The checks ran and found nothing. |
   | 1 | A check failed. |
   | 3 `UNVERIFIED` | The tool could not check: no changes, unknown base ref, broken config, crashed analyzer, all tests skipped, or no test maps to the change. Never treat this as a pass. |

   If you deliberately remove tests, pass `--allow-test-removal` and say why in the commit.
4. Inspect failures with `python scripts/bb_test.py --show 1 --max-lines 24`. Run `/baton` before `/compact`.

## Tier 1 & Tier 2 — Opt-in Asymmetric Review Loop (`prism-loop`)

Only explicit user tags (`[DUO]`, `[WATCHDOG]`, `[PRISM-LOOP]`) or workspace `loop_policy: auto_gated` invoke read-only subagents. Neither agent has shell/write tools (`inheritMcp: false`, no history inheritance, no nesting).

1. **Pre-Flight Route & Stage-0 Packet (0 LLM tokens):**
   ```sh
   python scripts/prism_packet.py --route --phase pre <target_files...>
   python scripts/prism_packet.py --packet <target_files...> --max-bytes 12000
   ```
2. **Tier 1 (`arch-watchdog`):** Receives ONLY the goal + deterministic Stage-0 packet; outputs a `<= 350`-token `<ARCH_CONTRACT>` with machine-checkable `SCOPE:`, `LEAP_CHECK`, `INVARIANTS`, `PROOF_COMMANDS`, and `CONTRACT_AMEND` rules.
3. **Tier 2 (`diff-falsifier`, post-gate ONLY):** After `prism_gate` and `bb_test` pass, run `python scripts/bb_test.py --kind diff <files>` + `python scripts/prism_packet.py --callsites <files>`. Invoke `diff-falsifier` ONCE (`<= 200` tok output). Every `REJECT` requires either a verified `caller:line -> callee:line` contract mismatch or a `<= 10`-line failing repro executed via `bb_test.py`. Max 1 falsification round — zero ping-pong.
