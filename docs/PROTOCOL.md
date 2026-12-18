# PromptPrism v1.0 — Orchestrator ↔ Co-Commander Protocol

> **Identity:** **PromptPrism** = Portable, strictly read-only **Codebase-Grounded Reality Compiler** across **Google Antigravity**, **Claude Code**, **OpenCode / T3 Code**, and **Cursor / Codex**.

---

## 1. Two-Layer Portable Architecture (Zero Project Leaks, Zero Rule Snowballing)

| Layer | Location | Role | Maintenance Rule |
|---|---|---|---|
| **Layer A — Portable Meta-Brain** | `agents/antigravity/` · `agents/claude-code/` · `agents/opencode/` · `agents/cursor-codex/` | 100% project- and OS-agnostic read-only Reality Compiler: Ground-First grounding, `10× Leap Check`, Top-4 Universal Bug Pre-Flight, `Mode 2b` Visual Sign-Off, disjoint locks, `<PRISM_DIRECTIVE>` + `0. PRISM ACK:`. | Drop into **any** repository unchanged. |
| **Layer B — Curated Project Cartridge** | `.agents/founder_dna.md` *(per repo, `<= 15` lines)* | Repo-specific context/introspection pointers, shell conventions, user/business ROI, domain taste, and protected local items. Never duplicate mechanical rules already enforced by linters or tests. | **Curated & hand-pruned ONLY.** NEVER auto-append one-off preferences — prevents snowballing dogma and context bloat. |

---

## 2. The 4-Stage Refraction Workflow

```text
[HUMAN] --> Short, raw, or unordered idea ("Make design preview match real output at 60 FPS")
   |
   v
[MAIN ORCHESTRATOR — 3-Gate Auto-Bypass Router]
   |  * Clear 1-2 file tweak?  --> BYPASS PromptPrism (0 extra tokens!)
   |  * 3+ files / cross-layer / ambiguous / visual / 2-strike stall? --> Wake warm PromptPrism
   v
[PROMPTPRISM — Clean Isolated Read-Only Context]
   |  1. Cold start ONCE: `.agents/founder_dna.md` + context doc + live Grep/Read/scratch check.
   |     Warm Turn 2+: delta-only (~2-4k tokens; idle costs 0 tokens!).
   |  2. Runs `10x Leap Check` + Top-4 Universal Bug Pre-Flight (init/TDZ order, fallback clobber,
   |     cross-layer contract drift, test side-effects & hygiene).
   |  3. Emits Verdict + Sharpest Catch + 10x Leap Check + compact `<= 600`-token `<PRISM_DIRECTIVE>`
   |     (incl. 1 concrete visual assertion for UI/visual PRs).
   v
[PARALLEL WORKERS / WORKTREE]
   |  4. Paste `<PRISM_DIRECTIVE>` VERBATIM at Line 1 -> Implement -> Tests + Live QA
   |     -> Begin completion receipt with `0. PRISM ACK: [...]`.
   v
[OPTIONAL MODE 2b — Visual Eyeball Sign-Off (Major UI/Visual PRs)]
      Pass final QA screenshot path + compact table to warm PromptPrism (`view_file`/`Read`) before commit!
```

---

## 3. Single-Instance Warm Persistence Rule (Cross-Harness)

> **Hard Rule — Spawn PromptPrism AT MOST ONCE Per Session:** An idle subagent costs `0` tokens. NEVER kill it between turns and NEVER spawn a duplicate instance on follow-ups. On Turn 2+, it stays warm and reads delta-only.

| Harness | Installed File Path | First Call (Cold Start) | Every Follow-Up (Warm Reuse) |
|---|---|---|---|
| **Antigravity IDE** | `.agents/plugins/prompt-prism/agents/prompt-prism.md` | `invoke_subagent(TypeName="prompt-prism", ...)` → save `conversationId` | `send_message(Recipient=<conversationId>, Message=...)` *(call `manage_subagents(Action="list")` after `/compact` to recover ID)* |
| **Claude Code** | `.claude/agents/prompt-prism.md` | `Task(subagent_type="prompt-prism", ...)` → save `agentId` | `resume=<agentId>` or `SendMessage` to the same `agentId` |
| **OpenCode / T3 Code** | `.opencode/agents/prism.md` *(or global `~/.config/opencode/agents/prism.md`)* | Spawn via `@prism` or `task` tool → save `task_id` / `session_id` | Pass saved `task_id` / `session_id` back to resume the exact child session *(say `"ask PromptPrism to expand on X"` instead of typing `@prism` again on Turn 2)* |
| **Cursor / Codex** | `.cursor/rules/prompt-prism.mdc` | Reference rule on complex/multi-file tasks | Keep pre-code checklist active in same session |

---

## 4. 3-Gate Auto-Bypass Router (When to Call vs. Skip)

- **BYPASS (`0` Extra Tokens):** Routine 1–2 file fixes, typos, doc refreshes, or clear single-layer tweaks. *(In harnesses with built-in Plan Mode, also skip PromptPrism on routine medium tasks where Plan Mode alone suffices — invoke PromptPrism when you want adversarial founder taste, a `10× Leap Check`, multi-PR warm memory, or cross-harness parity.)*
- **CALL (`Mode 1–4`):**
  1. **`Mode 1` — Wish → Reality Pre-Code Crucible:** Multi-file (`3+`), cross-layer, brand-new architecture/products, or ambiguous high-level goals.
  2. **`Mode 2` — Ratchet Chair:** Multi-round iterative quality ratchets.
  3. **`Mode 2b` — Visual Eyeball Sign-Off:** Fast screenshot audit (`view_file`/`Read`) on major UI/visual PRs before commit.
  4. **`Mode 3` — 2-Strike Rescue:** Any worker stalled after 2 failed verification attempts.
  5. **`Mode 4` — Brainstorm Partner:** Anytime the human operator wants to debate tradeoffs before coding.

---

## 5. Orchestrator 4-Line Call Payload (`< 200` Tokens)

1. **Mission & Mode:** `Mode 1 Pre-Code Crucible` | `Mode 2 Ratchet` | `Mode 2b Visual Sign-Off` | `Mode 3 2-Strike Rescue` | `Mode 4 Brainstorm`.
2. **Proposed Plan & File Locks:** Target workers, exclusive write locks, and shared helpers to call.
3. **Specific Fork / Doubt:** Exact product, UX, performance, or architectural tension to stress-test.
4. **Prior Receipt / Screenshot Path (Round `k > 1`, `Mode 2b`, or Rescue only):** Compact receipt + screenshot path if visual.
