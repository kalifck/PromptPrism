# The PromptPrism Thesis: Intent vs. Grounding & Context Quarantine

Why put a strictly **read-only** agent in front of your coding orchestrator instead of *"just writing clearer prompts"*?

Because **good software engineering requires two completely different kinds of information**, and humans and LLMs have opposite strengths on each axis.

---

## 1. The Two-Axis Split: Human Intent vs. Live Repo Grounding

Most prompting advice conflates two separate problems:

| Axis | What It Covers | Who Excels At It |
|---|---|---|
| **Axis A — Human Intent** *(WHAT & WHY)* | Product taste, user priorities, trade-offs, aesthetic bar, business ROI (*"no new dependencies"*, *"keep 60 FPS"*, *"cut the cluttered tab"*) | **100% Human.** No model can mind-read your goals or taste. |
| **Axis B — Repo Grounding** *(WHERE & WHAT BREAKS)* | Exact file paths, line-level coupling traps, LOC budgets, schema/DOM wire contracts, load-order/TDZ pitfalls, disjoint file locks for parallel workers | **100% Read-Only Frontier Agent.** |

It is not that a senior engineer *physically cannot* find hidden cross-file bugs by hand — it is that **no human can audit a 20,000+ line moving codebase in 15 seconds before typing a prompt**.

Writing a PromptPrism-grade prompt manually forces a human to spend 20–40 minutes grepping files just to phrase an instruction. PromptPrism decouples the two:
- **You** supply 5 seconds of raw intent (plus a permanent `<= 15`-line `.agents/founder_dna.md` taste cartridge).
- **PromptPrism** spends 15 seconds grounding that intent against live files before a single line of code is written.

---

## 2. Context Window Quarantine (Why the Orchestrator Stays Sharp)

In long agentic coding sessions, the silent killer is **exploration pollution**:

1. **Without Context Quarantine:** Your main Orchestrator greps 30 files, reads 10 full modules, checks git logs, and chases 3 dead ends before editing anything. That dumps **30k–80k tokens of dead exploration noise** straight into its working memory — which then gets **re-billed on every single subsequent tool call** (20 turns × 40k dead tokens = 800k wasted context tokens) and accelerates context rot and premature compaction.
2. **With PromptPrism (Read-Only Subagent Isolation):** PromptPrism absorbs **100% of the messy file-hunting inside its own isolated read-only context window** and returns only a **`< 600`-token `<PRISM_DIRECTIVE>`** (~25 lines of verified paths, invariants, file locks, and goals).

The Orchestrator receives a clean, concrete blueprint with zero dead reads and jumps **straight into surgical execution** — staying sharp across much longer sessions. And because you keep **one warm PromptPrism instance per session** (idle = `0` tokens), Turn 2+ audits reuse its already-warm mental map via tiny deltas.

---

## 3. The 4-Tier ROI Curve (Where the Jump Actually Happens)

Not every prompt benefits equally. PromptPrism follows a clear **diminishing-returns curve**:

| Human Input Tier | Direct to Coding Agent | Via PromptPrism | Net Gain |
|---|---|---|---|
| **1. Zero Intent** (*"make it better"*) | Guesses both goals and code → high drift | Refuses to guess; asks 1 sharp clarifying question | **Prevents wrong builds** |
| **2. Casual Goal / "Messy Prompt"** (*"add dark mode, fast search, crisp PDF export, kill the 5k scroll lag"*) | Band-aid fixes, missed CSS overrides, bloated deps, 3–6 retry loops | Audits real files, catches traps before Line 1, fires `10× Leap Check` → ships Attempt 1 | **Maximum Jump (5×–10×)** |
| **3. Structured Senior Spec** *(clear requirements, no manual file audit)* | Usually decent, but hits stale assumptions, wire drift, or worker collisions | Saves 30 min of manual grepping, locks exact contracts & disjoint file scopes | **Strong (2×–3×)** |
| **4. Exhaustive Line-by-Line Spec** *(human already audited every file)* | Already near-optimal | Marginal edge-case catch only — human already did the machine work | **Diminishing returns** |

### The Crucial Twist: Constraints Scale, Micromanagement Doesn't
- Adding **implementation micromanagement** upfront hits diminishing returns fast — and can actually *block* a `10× Leap` if you prescribe a suboptimal workaround.
- Adding **constraints and taste** upfront (*"zero npm deps"*, *"preserve exact DOM IDs"*, *"never break hot-reload order"*) has **high, lasting leverage** — because taste lives in your head, not in the code. That is why `.agents/founder_dna.md` (`<= 15` lines) captures permanent constraints once so every casual prompt inherits them automatically.

---

## 4. Asymmetric Model Routing & Plain-English Directives

PromptPrism's effectiveness scales with the reasoning quality of the model running the read-only gate — which creates a powerful **cost asymmetry**:

- **Best reasoning model at the read-only gate:** Spends a small number of output tokens (~25-line `<PRISM_DIRECTIVE>`) where deep cross-file reasoning actually prevents catastrophic mistakes.
- **Fast/cheaper models on execution workers:** Once grounded with exact file locks, exact wire contracts, and pre-flight bug warnings, faster workers reliably pass on Attempt 1.
- **100% Plain English + Real Code Identifiers:** PromptPrism deliberately avoids invented "token-saving" compression syntaxes or custom shorthand notations that models misparse at scale. It optimizes for **total effective cost per passing build** (input + output + reasoning + retries + human review), not raw prompt byte count.

---

## 5. Hand-in-Hand Verification: Machine Invariants + Human Eyes

Once fast, deterministic CLI gates pass (`python scripts/bb_test.py`, `bb_3d.py --check`, `repo_graph.py --verify-couplings` — **~15 tokens** of stdout), spinning up headless Playwright/browser loops and inspecting multiple mocked PNGs during interactive pairing often burns **5k–40k tokens** to approximate what the human can judge with 100× sharper taste in 5 seconds inside the real app.

PromptPrism therefore splits verification along the same **Two-Axis Split**:
- **Machine keeps (always automated):** Unit/integration tests, CSP/syntax checks, cross-language coupling asserts, and 3D physics/geometry invariants that humans cannot eyeball.
- **Human takes over (interactive default):** Trying live UI flows and judging layout, feel, and polish via a **3-bullet Human Smoke Checklist** handed back right after `PASS [...]`.
- **Autonomous `Mode 2b` browser QA (opt-in):** Reserved for unattended runs, explicit user visual-QA requests, or inspecting human-supplied screenshots.

---

## 6. When NOT to Use PromptPrism

Credible tools know their boundaries. PromptPrism's **3-Gate Auto-Bypass Router** explicitly skips invocation (`0` extra tokens) when:

- The task is a clear **1–2 file tweak** (typo, copy edit, obvious single-function fix).
- You already inspected the exact lines and know the exact 3-line diff.
- You are writing a throwaway 30-line script with no surrounding architecture.
- You are mid-edit inside a single already-locked file with no cross-module impact.

**Rule of thumb:** Skip PromptPrism for surgical tweaks; invoke it the moment a task spans **3+ files, cross-layer contracts, visual UI states, parallel workers, or a messy 1-sentence goal** where exploration noise or Attempt-1 bugs would otherwise burn your session.
