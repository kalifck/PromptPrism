<p align="center">
  <img src="assets/hero-banner.jpg" alt="PromptPrism — One raw human prompt beam refracted through live codebase context into five parallel engineering laser beams" width="100%" />
</p>

<h1 align="center">PromptPrism</h1>

<p align="center">
  <strong>Drop your raw, unordered idea in. One crystal pass against your live repo refracts it into a locked-in engineering spectrum — <em>before</em> your coding agents cook.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-38bdf8?style=for-the-badge" alt="MIT License" /></a>
  <img src="https://img.shields.io/badge/Antigravity_%7C_Claude_Code_%7C_OpenCode_%7C_Cursor-10b981?style=for-the-badge" alt="Multi-Harness Compatible" />
  <img src="https://img.shields.io/badge/Strictly_Read--Only-f59e0b?style=for-the-badge" alt="Strictly Read-Only" />
  <img src="https://img.shields.io/badge/Zero_Dependencies-a78bfa?style=for-the-badge" alt="Zero Dependencies" />
</p>

---

## Why PromptPrism?

Most "prompt enhancers" rewrite your message with fluffy buzzwords (*"write clean, scalable, production-ready code"*) **without reading a single line of your repository**. That creates a telephone game where builder agents hallucinate file paths, collide on shared files, and burn **50k–200k tokens** thrashing through broken retries.

**PromptPrism is the opposite.** It is a **strictly read-only, codebase-grounded Co-Commander** that sits *in front of* your orchestrator and parallel coding workers. It reads your real files, checks your real constraints, challenges weak compromises, and refracts a 1-sentence human wish into a dense, `< 600`-token `<PRISM_DIRECTIVE>` so your workers nail complex multi-file work on **Attempt 1**.

### The 5-Band Engineering Spectrum

| Band | Refraction Output | What It Prevents |
|---|---|---|
| 🔵 **Cyan** | **Disjoint File Locks** | Parallel workers overwriting each other or drifting out of scope |
| 🟢 **Emerald** | **Verified Wire Contracts** | Hallucinated API keys, wrong schema fields, or mismatched column indices |
| 🟡 **Amber** | **Top-4 Bug Pre-Flight** | Init/TDZ load-order crashes, fallback-priority clobbering, contract drift, dirty test fixtures |
| 🔴 **Coral** | **Mandatory `10× Leap Check`** | Settling for slow incremental workarounds when a cleaner architecture breaks the trade-off curve |
| 🟣 **Violet** | **`Mode 2b` Visual Eyeball Sign-Off** | Passing unit tests while shipping ugly proxy views, broken layouts, or overlapping HUDs |

---

## Chaos In → Parallel Precision Out

<p align="center">
  <img src="assets/refraction-diagram.jpg" alt="Scattered chaotic white sparks entering a crystal prism and emerging as five perfectly parallel neon beams" width="100%" />
</p>

```mermaid
flowchart LR
    H["Raw Human Prompt<br/>(unordered wish)"] --> G{"3-Gate Auto-Bypass"}
    G -- "1-2 clear files" --> D["Direct Edit<br/>(0 extra tokens!)"]
    G -- "3+ files / cross-layer<br/>ambiguous / visual" --> P["PromptPrism (Warm Read-Only)<br/>founder_dna.md + live Grep/Read"]
    P --> S["&lt;PRISM_DIRECTIVE&gt;<br/>Locks · Contracts · Top-4 · 10x Leap"]
    S --> W1["Worker 1<br/>(Backend / Core)"]
    S --> W2["Worker 2<br/>(UI / Frontend)"]
    W1 --> QA["Tests + Live QA"]
    W2 --> QA
    QA -- "QA Screenshot" --> V["Mode 2b Visual Sign-Off<br/>(Warm PromptPrism)"]
    V --> SHIP["Clean Commit & Push"]
```

---

## Real Example: Before vs. After

<details open>
<summary><strong>Click to compare raw human prompt vs. refracted <code>&lt;PRISM_DIRECTIVE&gt;</code></strong></summary>

#### Raw Human Prompt (1 sentence)
> *"the design preview looks completely different from the real viewer, fix it and make it stay fast"*

#### Refracted by PromptPrism (Grounded in live repo in ~15 seconds)
```text
[TO ORCHESTRATOR — PROMPTPRISM]:
- Verdict: PIVOT — Live code audit found 3 root causes: (1) preview skips 2D effect math & aliases
  coarse rows into a checkerboard; (2) WebGL stage drops per-vertex aux scalars & clamps segments=84;
  (3) Inspect handoff hardcodes default view mode, ignoring active effect metadata.
- Sharpest Catch / Pushback: Top-4 Bug (b) — persisted metadata fallback overrides live studio state
  if checked before designerState; reorder priority and never enable mipmaps on atan() polar textures.
- 10× Leap Check: Skip heavy JSON vertex grids (1.5 MB). Pack a 256×192 RGBA8 GPU data texture
  (0.5 ms NumPy, 196 KB) + 5-line fwidth-AA procedural shader -> 95% visual accuracy at 120 FPS.

<PRISM_DIRECTIVE target="ALL">
- Disjoint Locks: W1 owns backend field evaluator + regression test; W2 owns WebGL stage + lens UI.
- Wire Contract: Emit `field_texture: { width:256, height:192, rgba_b64, ranges }` + `recommended_lens`.
- Visual Assertion (Mode 2b): Screenshot must show crisp smooth patterns across Design & Plate clones
  with zero coarse checkerboard artifacts and zero HUD overlap.
- Workers MUST begin completion receipts with: `0. PRISM ACK: <confirmed each invariant>`
</PRISM_DIRECTIVE>
```

</details>

---

## Real Token Math: More or Fewer Tokens?

PromptPrism uses a **3-Gate Auto-Bypass Router** — it **rests on trivial edits** (`0` extra tokens) and pays for itself **5×–10× over** on complex multi-file tasks by eliminating failed retry loops and cutting exploratory reads per worker:

| Task Size | Direct (No PromptPrism) | Via Warm PromptPrism | Net Token Impact |
|---|---:|---:|---|
| **Trivial 1–2 file fix** | `3k – 8k` | *(Auto-Bypassed!)* | **`0` extra tokens** |
| **Medium 2–4 file feature** | `25k – 45k` *(often 1 retry)* | `22k – 35k` *(warm delta = `~2–4k`)* | **Break-even to `-25%` fewer** |
| **Hard multi-file / cross-layer PR** | `100k – 250k+` *(TDZ, wrong keys, retries)* | `45k – 85k` *(workers pass Attempt 1!)* | **`-40%` to `-65%` fewer tokens** |

- **Cold start (once per session):** `~5k–10k` tokens.
- **Warm reuse (Turn 2+, delta-only):** `~2k–4k` tokens (an idle subagent costs **`0` tokens**).

---

## Two-Layer Design — And Why There Is NO Auto-Compounding "Memory Ledger"

PromptPrism separates **portable intelligence** from **project taste**:

1. **Layer A — Portable Meta-Brain (`agents/*`):** 100% project- and OS-agnostic. Drop it into a Next.js SaaS, a Flutter app, a Rust CLI, or a CAD/hardware repo unchanged.
2. **Layer B — Curated Project Cartridge (`.agents/founder_dna.md`, `<= 15` lines):** Your domain taste, business ROI, live context pointers, and protected local paths.

> **Why no auto-appended "taste memory" file?**
> Auto-compounding rule files snowball into stale, contradicting dogma that fights future creativity and bloats every prompt. PromptPrism intentionally keeps `.agents/founder_dna.md` **under 15 hand-curated lines** and lets your linters and automated tests enforce mechanical rules.

---

## 60-Second Quickstart

Clone once and install into **any** repository (or globally for OpenCode/T3 Code):

```bash
git clone https://github.com/kalifck/PromptPrism.git
```

### Windows (PowerShell 5.1+ / 7+)
```powershell
# Install for Antigravity + Claude Code + OpenCode + starter founder_dna.md into your project
.\PromptPrism\scripts\install.ps1 -Target C:\path\to\your-repo -All -InitDna

# Or install @prism globally for OpenCode / T3 Code across EVERY project
.\PromptPrism\scripts\install.ps1 -OpenCodeGlobal
```

### macOS / Linux / WSL
```bash
# Install for Antigravity + Claude Code + OpenCode + starter founder_dna.md into your project
./PromptPrism/scripts/install.sh --target /path/to/your-repo --all --init-dna

# Or install @prism globally for OpenCode / T3 Code across EVERY project
./PromptPrism/scripts/install.sh --opencode-global
```

<details>
<summary><strong>Individual harness flags & installed paths</strong></summary>

| Harness | Flag (`install.sh` / `install.ps1`) | Installed Path |
|---|---|---|
| **Google Antigravity IDE** | `--antigravity` / `-Antigravity` | `.agents/plugins/prompt-prism/{plugin.json,agents/prompt-prism.md}` |
| **Claude Code** | `--claude` / `-Claude` | `.claude/agents/prompt-prism.md` |
| **OpenCode / T3 Code (Repo)** | `--opencode` / `-OpenCode` | `.opencode/agents/prism.md` |
| **OpenCode / T3 Code (Global)** | `--opencode-global` / `-OpenCodeGlobal` | `~/.config/opencode/agents/prism.md` |
| **Cursor / Codex** | `--cursor` / `-Cursor` | `.cursor/rules/prompt-prism.mdc` |
| **Starter Project Cartridge** | `--init-dna` / `-InitDna` | `.agents/founder_dna.md` *(never overwrites existing)* |

</details>

---

## How to Use It Daily

1. **Customize `.agents/founder_dna.md` (2 minutes, `<= 15` lines):** Fill in your project's context doc, user/business ROI, and protected local paths (see [`templates/examples/`](templates/examples/) for SaaS and Hardware examples).
2. **Spawn ONCE Per Session, Reuse Warm Forever:**
   - **Antigravity:** *"Run `prompt-prism` on this goal before coding"* → orchestrator reuses the same `conversationId` via `send_message` on Turn 2+.
   - **Claude Code:** *"Ask `prompt-prism` for a Mode 1 crucible"* → resume the same `agentId` on follow-ups.
   - **OpenCode / T3 Code:** Start with `@prism <your raw idea>` → on follow-ups, resume the same child session cleanly.
3. **Use `Mode 2b` Visual Sign-Off on UI PRs:** After browser QA takes a screenshot, pass the image path back to your warm PromptPrism instance — it inspects the real pixels with `view_file`/`Read` and catches visual/layout bugs *before* you commit.

Read the full multi-harness specification in [`docs/PROTOCOL.md`](docs/PROTOCOL.md).

---

## Repository Layout

```text
PromptPrism/
├── assets/                   # Optical hero & refraction visuals
├── agents/
│   ├── antigravity/          # Native Antigravity plugin + subagent
│   ├── claude-code/          # Claude Code subagent
│   ├── opencode/             # OpenCode / T3 Code @prism subagent
│   └── cursor-codex/         # Cursor / Codex portable rule
├── templates/
│   ├── founder_dna.example.md
│   └── examples/             # SaaS Web & Hardware/CAD cartridges
├── docs/PROTOCOL.md          # Complete v1.0 protocol & 3-Gate router
└── scripts/
    ├── install.ps1           # Windows PowerShell installer
    └── install.sh            # macOS / Linux / WSL installer
```

---

## License

MIT © 2026 [kalifck](https://github.com/kalifck)
