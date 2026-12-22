# PromptPrism v2.0 — Orchestrator ↔ `@prompt-prism` ↔ `@scout-medic` Protocol

> **Identity:** **PromptPrism v2** = Portable, zero-dependency Google Antigravity Workspace Customization kit anchored by a strictly read-only **Codebase-Grounded Reality Compiler & Falsification Ratchet** (`@prompt-prism`), an isolated Flash context-firewall scout (`@scout-medic`), an active AST blast-radius & lock-check engine (`scripts/repo_graph.py`), a silent-pass blackbox test runner (`scripts/bb_test.py`), and a HITL `/baton` compaction handoff skill.

---

## 1. Orthogonal 3-Tier Memory Architecture (Zero Rule Snowballing)

| Layer / Tier | Location | Role | Maintenance Rule |
|---|---|---|---|
| **Portable Kit** | `.agents/agents/{prompt-prism,scout-medic}.md`, `.agents/skills/baton/SKILL.md`, `scripts/{repo_graph,bb_test}.py` | 100% project- and OS-agnostic reality compiler, context firewall, AST lock checker, silent-pass test runner, and compaction handoff. | Installed & updated deterministically via `prism_init.py`. |
| **Tier 1 — Founder DNA** | `.agents/founder_dna.md` *(per repo, `<= 15` lines)* | Commercial priorities, product taste, protected local paths/servers, shell conventions, and live introspection pointers. | **Curated & hand-pruned ONLY.** NEVER auto-append one-off preferences. |
| **Tier 2 — Technical Spine** | `AGENTS.md` *(per repo, `800–1,400` tokens)* | System boundaries, physical units/strides, wire types, anti-prior `DO NOT` laws, and exact verification commands. | Versioned alongside code; never overwritten by `prism_init.py`. |
| **Tier 3 — Session Baton** | `.blackbox/BATON.md` *(gitignored runtime file)* | Human-locked `@HITL_OVERRIDE` + machine `UPDATED_AT`, `GIT_HEAD_SHA`, `ACTIVE_OBJECTIVE`, `LOCKED_DECISIONS`, `GRAVEYARD`, `NEXT_VERIFY`. | Updated via `/baton`; `@HITL_OVERRIDE` is strictly read-only for agents. |

Cross-language, binary/buffer, IPC, or CLI edges invisible to Python AST imports live in `.agents/couplings.json` and are overlaid automatically by `scripts/repo_graph.py`.

---

## 2. The 5-Stage v2 Refraction & Falsification Workflow

```text
[HUMAN] --> Short, raw, or unordered goal
   |
   v
[MAIN ORCHESTRATOR — 3-Gate Auto-Bypass Router]
   |  * Clear 1-2 file tweak?             --> BYPASS (0 extra tokens)
   |  * 5+ file scouting or log triage?   --> Delegate to @scout-medic (flash, < 180 tokens)
   |  * 3+ files / cross-layer / visual?  --> Wake warm @prompt-prism
   v
[@prompt-prism — Clean Read-Only Context (inheritMcp: false)]
   |  1. Cold start ONCE (< 1,500 tokens):
   |     - Load 3-tier memory (founder_dna.md, AGENTS.md, .blackbox/BATON.md; check GIT_HEAD_SHA)
   |     - Query `python scripts/repo_graph.py --impact "<symbol_or_file>"`
   |     - On multi-worker plans: `python scripts/repo_graph.py --lock-check <W1> -- <W2>`
   |     - Any scratch check: <= 15 lines, PYTHONDONTWRITEBYTECODE=1, < 5s timeout, side-effect-free
   |  2. Runs 10x Leap Check + Top-4 Universal Bug Pre-Flight + locks shared chokepoints
   |     (`WRITE: W1 | READ-ONLY: W2`).
   |  3. Emits Verdict + Sharpest Catch + 10x Leap Check + compact <= 600-token `<PRISM_DIRECTIVE>`.
   v
[PARALLEL WORKERS]
   |  4. Paste `<PRISM_DIRECTIVE>` VERBATIM at Line 1 -> Implement -> `python scripts/bb_test.py`
   |     -> Open completion receipt with:
   |        `0. PRISM ACK: <verified file::symbol> | <exact 1-line bb_test.py PASS output>`
   v
[WARM @prompt-prism — Mode 2 Falsification / Mode 2b Visual Sign-Off]
   |  5. Run Disk-Delta Sensor (`git status --porcelain` + `git diff --stat`), assume a unit/stride/
   |     lock/contract defect exists until disproven against AGENTS.md + couplings.json, and inspect
   |     QA screenshots via `view_file` when visual.
   v
[COMPACTION HANDOFF — /baton -> /compact]
      Update machine sections in `.blackbox/BATON.md` (preserving `@HITL_OVERRIDE`), run `/compact`,
      and re-hydrate cleanly from `BATON.md` + `AGENTS.md` + `founder_dna.md`.
```

---

## 3. Single-Instance Warm Persistence & Cache Reuse Rule (Cross-Harness)

> **Hard Rule — Pin 1 Warm `@prompt-prism` Per Session:** An idle subagent costs `0` tokens and preserves its KV/prefix cache of 3-tier memory, AST graphs, and reference assets. NEVER kill it between turns or spawn duplicates on follow-ups. **Re-spawn `@prompt-prism` ONLY on:** (1) server/session restart, (2) model change, (3) explicit user cancel, or (4) context bloat `>50%` (cluttered with superseded plans). On Turn 2+, it stays warm, runs the Disk-Delta Sensor (`git status --porcelain` + `git diff --stat`), and inspects delta-only.

> **Host vs. Harness Note:** Multi-provider GUI hosts like **T3 Code** can run Antigravity, Claude Code, OpenCode, or Codex CLI backends. Use the row below matching the active **agent harness** in your session. Opt-in `--with-hooks` (`PreToolUse` guards) execute on **Claude Code, Cursor, and OpenCode** only; **Antigravity and Codex CLI** rely on `context-hygiene.md` / `AGENTS.md`.

| Agent Harness | Installed File Path | First Call (Cold Start) | Every Follow-Up (Warm Reuse) |
|---|---|---|---|
| **Antigravity (v2 Kit)** | `.agents/agents/prompt-prism.md` *(+ `scout-medic.md`, `.agents/skills/baton/SKILL.md`)* | `invoke_subagent(TypeName="prompt-prism", ...)` → save `conversationId` | `send_message(Recipient=<conversationId>, Message=...)` *(call `manage_subagents(Action="list")` after `/compact` to recover ID)* |
| **Claude Code** | `.claude/agents/prompt-prism.md` | `Task(subagent_type="prompt-prism", ...)` → save `agentId` | `resume=<agentId>` or `SendMessage` to the same `agentId` |
| **OpenCode** | `.opencode/agents/prism.md` *(or global `~/.config/opencode/agents/prism.md`)* | Spawn via `@prism` or `subagent` tool → save `sessionID` | Pass saved `sessionID` back to resume the exact child session |
| **Cursor / Codex CLI** | `.cursor/rules/prompt-prism.mdc` *(+ `AGENTS.md`)* | Reference rule on complex/multi-file tasks | Keep pre-code checklist active in same session |

**Worker Cache Heuristic (Without Overdoing It):**
- **Reuse warm (`send_message`):** Follow-ups touching the **same files** within the warm cache window (polish rounds, immediate Wave 2 extensions on a file that worker just authored, or sequential edits in a shared core module).
- **Spawn fresh:** Parallel worktrees/branches, unrelated new plugins/modules (avoids cross-contamination & dead cached tokens), clean-slate architectural pivots (avoids sunk-cost bias), or workers idle past cache TTL / `>50%` full.

---

## 4. 3-Gate Auto-Bypass Router & 5 Operating Modes

- **BYPASS (`0` Extra Tokens):** Routine 1–2 file fixes, typos, doc refreshes, or clear single-layer tweaks.
- **CONTEXT FIREWALL (`@scout-medic`):** Any broad 5+ file scouting pass or `.blackbox/` failure triage (`bb_test.py --show`) — returns `< 180` tokens.
- **CALL `@prompt-prism` (`Mode 1–4`):**
  1. **`Mode 1` — Wish → Reality Pre-Code Crucible:** Multi-file (`3+`), cross-layer, new architecture, or ambiguous high-level goals.
  2. **`Mode 2` — Falsification Ratchet Chair:** Disk-Delta Sensor + adversarial diff audit against `AGENTS.md`, `.agents/couplings.json`, and mechanical `0. PRISM ACK`.
  3. **`Mode 2b` — Visual Eyeball Sign-Off (Opt-In / Unattended / Human-Supplied Screenshot):** Disk-Delta Sensor + fast screenshot audit (`view_file`/`Read`) when explicitly requested, on unattended runs, or when the human shares a screenshot. In interactive sessions after green deterministic CLI tests (`bb_test.py`, `bb_3d.py`, `--verify-couplings`), default to a **3-bullet Human Smoke Checklist** instead of burning tokens on headless browser loops.
  4. **`Mode 3` — 2-Strike Rescue:** Disk-Delta Sensor + drop sunk-cost assumptions + inspect `repo_graph.py` (dirty-file resilient) / `bb_test.py --show` / `BATON.md` `GRAVEYARD` for the cleanest surgical pivot.
  5. **`Mode 4` — Brainstorm Partner:** Debate tradeoffs across 1–2 turns (`send_message`) until aligned.

---

## 5. Orchestrator 4-Line Call Payload (`< 200` Tokens)

1. **Mission & Mode:** `Mode 1 Pre-Code Crucible` | `Mode 2 Falsification Ratchet` | `Mode 2b Visual Sign-Off` | `Mode 3 2-Strike Rescue` | `Mode 4 Brainstorm`.
2. **Proposed Plan & File Locks:** Target workers, exclusive write locks, and `repo_graph.py --lock-check` targets.
3. **Specific Fork / Doubt:** Exact product, UX, performance, or architectural tension to stress-test.
4. **Prior Receipt / Screenshot Path (Round `k > 1`, `Mode 2b`, or Rescue only):** Worker `0. PRISM ACK` receipt + screenshot path or `bb_test.py --show` slice.
