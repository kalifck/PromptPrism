# The PromptPrism Thesis: Intent vs. Grounding & Context Quarantine

PromptPrism has two parts:

1. **Deterministic checks (default).** The main agent works alone and local Python tools check its work. No model is involved.
2. **Read-only helpers (opt-in).** On request, one isolated agent grounds a plan or attacks a diff.

This document explains why the second part exists. The benefits below are **hypotheses**. They have not been tested with and without PromptPrism, so treat them as reasons to try it, not as results.

---

## 1. The Two-Axis Split: Human Intent vs. Live Repo Grounding

Most prompting advice conflates two separate problems:

| Axis | What It Covers | Who Excels At It |
|---|---|---|
| **Axis A — Human Intent** *(WHAT & WHY)* | Product taste, user priorities, trade-offs, aesthetic bar, business ROI (*"no new dependencies"*, *"keep 60 FPS"*, *"cut the cluttered tab"*) | **Human.** No model can read your goals or taste from the code. |
| **Axis B — Repo Grounding** *(WHERE & WHAT BREAKS)* | Exact file paths, line-level coupling traps, LOC budgets, schema/DOM wire contracts, load-order/TDZ pitfalls, disjoint file locks for parallel workers | **Tools first**, then a read-only agent. |

It is not that a senior engineer *physically cannot* find hidden cross-file bugs by hand — it is that **no human can audit a 20,000+ line moving codebase in 15 seconds before typing a prompt**.

PromptPrism separates the two:
- **You** supply the intent, plus a permanent `<= 15`-line `.agents/founder_dna.md` for lasting preferences.
- **The tools** look up callers, contracts and constraints in the live files.

---

## 2. Context Window Quarantine (opt-in)

Exploration costs context: files read while searching stay in the conversation and are sent again on later turns. An isolated helper can do that reading and return a short answer.

Isolation has a price too. The helper starts cold, must re-read what the main agent already knows, and can drop a detail that matters. For most tasks the bounded lookups in `repo_graph.py` are cheaper than a second agent. That is why **SOLO is the default** and helpers run only when you ask.

---

## 3. Where grounding should help most

| Your input | Expected benefit of grounding |
|---|---|
| **No intent** (*"make it better"*) | Asks one question instead of guessing. |
| **Casual goal** (*"add dark mode, fast search"*) | Probably the largest: the repo holds constraints you did not mention. |
| **Structured spec** | Moderate: catches stale assumptions and contract drift. |
| **Line-by-line spec** | Small: you already did the work. |

### The Crucial Twist: Constraints Scale, Micromanagement Doesn't
- Adding **implementation micromanagement** upfront hits diminishing returns fast — and can actually *block* a `10× Leap` if you prescribe a suboptimal workaround.
- Adding **constraints and taste** upfront (*"zero npm deps"*, *"preserve exact DOM IDs"*, *"never break hot-reload order"*) has **high, lasting leverage** — because taste lives in your head, not in the code. That is why `.agents/founder_dna.md` (`<= 15` lines) captures permanent constraints once so every casual prompt inherits them automatically.

---

## 4. Asymmetric Model Routing & Plain-English Directives

PromptPrism's effectiveness scales with the reasoning quality of the model running the read-only gate — which creates a powerful **cost asymmetry**:

- **Best reasoning model at the read-only gate:** Spends a small number of output tokens (~25-line `<PRISM_DIRECTIVE>`) where deep cross-file reasoning actually prevents catastrophic mistakes.
- **Fast/cheaper models on execution workers:** Once grounded with exact file locks, exact wire contracts, and pre-flight bug warnings, faster workers should need fewer retries.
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

Credible tools know their boundaries. Skip the helpers (the deterministic checks still apply) when:

- The task is a clear **1–2 file tweak** (typo, copy edit, obvious single-function fix).
- You already inspected the exact lines and know the exact 3-line diff.
- You are writing a throwaway 30-line script with no surrounding architecture.
- You are mid-edit inside a single already-locked file with no cross-module impact.

**Rule of thumb:** Skip PromptPrism for surgical tweaks; invoke it the moment a task spans **3+ files, cross-layer contracts, visual UI states, parallel workers, or a messy 1-sentence goal** where exploration noise or Attempt-1 bugs would otherwise burn your session.
