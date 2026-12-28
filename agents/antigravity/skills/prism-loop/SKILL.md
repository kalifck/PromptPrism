---
name: prism-loop
description: >-
  Run PromptPrism v3 single-stack deterministic gate and asymmetric review loop
  (Stage-0 data-shape packet, arch-watchdog, diff-scoped analyzers, and Tier-2
  proof-gated diff-falsifier). Activate on [WATCHDOG], [PRISM-LOOP], or Tier 1/2 tasks.
---

# `prism-loop` — Single-Stack Asymmetric Engineering Loop (PromptPrism v3)

Keep **Tier 0 (`FAST_PATH`) 100% SOLO** (zero subagents). Escalate only when explicit user tags (`[WATCHDOG]`, `[PRISM-LOOP]`) or workspace `loop_policy: auto_gated` match deterministic route criteria.

## Step 1 — Deterministic Pre-Flight Route (0 LLM Tokens)
Run on the exact task files (never unscoped on dirty WIP trees):
```powershell
python scripts/prism_packet.py --route --phase pre <target_files...>
```
- **`TIER0_FAST_PATH` (`subagents<=0`):** Implement inline in the warm context, then run Step 4 deterministic gates. Done.
- **`TIER1_WATCHDOG` (`subagents<=1`) / `TIER2_LOOP` (`subagents<=2`):** Proceed to Step 2 if authorized by `[WATCHDOG]`/`[PRISM-LOOP]` or `loop_policy: auto_gated` (otherwise advise the user and stay SOLO).

## Step 2 — Deterministic Stage-0 Packet & `arch-watchdog`
1. Generate the body-blind, data-shape-aware Stage-0 packet (`<= 3,000` tokens):
   ```powershell
   python scripts/prism_packet.py --packet <target_files...> --max-bytes 12000
   ```
2. Invoke `arch-watchdog` (isolated read-only subagent; pass a stronger reasoning model such as Neon Medium/High when building with Helium, or skip redundant upfront Watchdog if you are already Neon XHigh on a clear Tier 1 edit) with ONLY the user goal + Stage-0 packet.
3. Lock the returned `<ARCH_CONTRACT>` (`SCOPE:`, `LEAP_CHECK`, `INVARIANTS`, `PROOF_COMMANDS`, `CONTRACT_AMEND`).

## Step 3 — Contract-Bounded Implementation
- Edit strictly inside `SCOPE:` (tests are auto-exempt).
- **Auto-Approved `CONTRACT_AMEND` (0 tokens):** Extracting a new same-layer helper module to avoid monolith bloat (`> +25 LOC`) or updating 1-hop callers already listed in Stage-0.
- **Escalated `CONTRACT_AMEND`:** Touching an out-of-neighborhood file or changing a `critical` coupling contract requires a short (`<= 200` tok) delta ping to `arch-watchdog`.

## Step 4 — Deterministic 0-Token Gate Floor (Mandatory on ALL Tiers)
```powershell
python scripts/prism_gate.py --check --analyzers --scope <file1> --scope <file2> <touched_files...>
python scripts/bb_test.py --changed
```
- Optional analyzer profiles: `--profile pyrefly` (uses `--output-format json` + `--python-interpreter-path`) or `--profile ts-check` (runs `tsgo`/`tsc -p` when `tsconfig.json` exists).
- Slice any failure via `python scripts/bb_test.py --show 1 --max-lines 24`. Never proceed to Step 5 until deterministic gates pass.

## Step 5 — Single-Pass Proof-Gated `diff-falsifier` (Tier 2 ONLY)
1. Gather bounded diff + grounded call-sites:
   ```powershell
   python scripts/bb_test.py --kind diff <touched_files...>
   python scripts/prism_packet.py --callsites <touched_files...> --max-lines 20
   ```
2. Invoke `diff-falsifier` ONCE with ONLY `<ARCH_CONTRACT>` + diff + callsites (`<= 4k` tokens).
3. If `VERDICT: REJECT`:
   - For any repro snippet, execute it via `bb_test.py` and log the verbatim `PASS`/`NO PASS` output (never discard silently). If the repro passes (bug disproved) or lacks proof, ignore the claim.
   - Fix confirmed bugs, re-run Step 4, and **stop** (max **1** falsification round — zero ping-pong).
