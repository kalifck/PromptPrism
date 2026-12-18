<p align="center">
  <img src="assets/hero-banner.jpg" alt="PromptPrism — One raw human prompt beam refracted through live codebase context into five parallel engineering laser beams" width="100%" />
</p>

<h1 align="center">PromptPrism</h1>

<p align="center">
  <strong>Drop your raw, unordered idea in. One crystal pass against your live repo refracts it into a locked-in engineering spectrum — <em>before</em> your coding agents cook.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-38bdf8?style=for-the-badge" alt="Apache 2.0 License" /></a>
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

## Real Example: "Yo, Cook Me a Full Meal"

You **never** have to write long, technical prompts. You type **1 casual sentence** — PromptPrism silently inspects your repo behind the scenes and hands your coding agents a bug-proof blueprint.

### 1. What YOU Type *(1 casual sentence)*
> **"yo cook me a full meal on this dashboard — add real dark mode, instant search, crisp PDF export, and fix the crazy lag when scrolling 5,000 items"**

### 2. What Ships on Attempt 1 *(Zero retries, zero bloat)*
- **Instant 60 FPS scroll & typing** across all `5,000` rows (virtualized visible window of ~30 DOM rows instead of 5,000).
- **Real dark mode with zero white flash** on page reload (every hardcoded light color fixed + pre-paint theme loader).
- **Crisp Print-to-PDF export** using browser-native `@media print` CSS (`0 KB` of extra npm packages).

<details>
<summary><strong>🔮 Peek Under the Hood: What PromptPrism silently sent to your coding agents (~15 sec, auto-generated — you don't write this!)</strong></summary>

```text
[TO ORCHESTRATOR — PROMPTPRISM]:
- Verdict: TWEAK — Live repo audit caught 3 bugs before writing a single line:
  (1) `styles.css` defines `:root` tokens, but `.header`, `.row`, and `input` hardcode `#ffffff` /
      `#111827`, so toggling a dark class leaves half the screen blinding white;
  (2) `app.js:renderList()` runs `container.innerHTML += ...` inside a 5,000-row loop on every
      keystroke (reparses the DOM 5,000× per keypress — that's the lag!);
  (3) `localStorage.getItem('theme')` runs on `DOMContentLoaded` (white flash on dark reload), and
      `#exportBtn` is an `alert()` stub.
- Sharpest Catch / Pushback: Top-4 Bug (a) — load theme in an inline `<head>` script BEFORE
  `styles.css` paints, and reset `scrollTop = 0` when search filters shrink the list.
- 10× Leap Check: Skip installing a 10 MB PDF library or npm bundler. Use virtualized visible-window
  rendering (~30 DOM nodes instead of 5,000) + browser-native `@media print` CSS (`window.print()`)
  -> 60 FPS scroll, instant search, crisp PDF export, 0 KB of dependencies!

<PRISM_DIRECTIVE target="ALL">
- Disjoint Locks: W1 owns `styles.css` + `index.html` (pre-paint theme script, full CSS tokens,
  `@media print` sheet); W2 owns `app.js` (30-row virtualizer, debounced search, `window.print()`).
- Wire Contract: Preserve exact DOM IDs `#searchInput`, `#themeToggle`, `#exportBtn`, `#listContainer`.
- Visual Assertion (Mode 2b): Screenshot in Dark Mode must show crisp contrast on header, inputs,
  and rows with zero white strips, smooth scroll on 5,000 rows, and clean print layout.
- Workers MUST begin completion receipts with: `0. PRISM ACK: <confirmed each invariant>`
</PRISM_DIRECTIVE>
```

</details>

---

## Try It Live in 30 Seconds (Zero-Setup Demo Included!)

Want to see PromptPrism catch real traps on your own machine **without touching your main repo**?
This repo ships with [`examples/demo-dashboard/`](examples/demo-dashboard/) — a tiny zero-dependency 5,000-row dashboard (`index.html`, `styles.css`, `app.js`) with those exact 3 realistic bugs planted inside:

1. Clone this repo and open `examples/demo-dashboard/index.html` in your browser (notice the typing lag, broken dark mode, and fake export button).
2. Install PromptPrism (below) and drop this exact prompt into your AI coding agent:
   > **"Run PromptPrism on `examples/demo-dashboard`: yo cook me a full meal — add real dark mode, instant search, crisp PDF export, and kill the scroll lag!"**
3. Watch PromptPrism read the real files, spot all 3 traps, fire the `10× Leap Check`, and hand your builder a surgical blueprint that nails it on **Attempt 1**!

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

### Why It Works (The 4-Part Thesis)
- **Intent vs. Grounding:** Humans own *intent & taste* (5 sec); a read-only frontier agent owns *live repo grounding* (15 sec). Even a senior dev can't audit 20k+ LOC at prompt-typing speed.
- **Context Window Quarantine:** PromptPrism absorbs 100% of the messy *"grep 30 files until you find the trap"* exploration inside its own isolated context and returns only a `< 600`-token `<PRISM_DIRECTIVE>` — keeping your Orchestrator's context spotless so it jumps straight into surgical edits without re-billing 40k tokens of dead exploration noise on every turn.
- **Diminishing-Returns Curve:** Biggest jump is **casual 1-line goals → grounded specs (5×–10×)**; structured specs still get **2×–3×** (zero manual grepping); hand-audited line-by-line specs hit diminishing returns.
- **Asymmetric Model Routing & Plain English:** Put your smartest reasoning model strictly at the read-only gate (~25 lines out, zero invented token-compression syntax), and let faster/cheaper workers nail Attempt 1.

Read the full engineering breakdown (including **When NOT to Use PromptPrism**) in [`docs/THESIS.md`](docs/THESIS.md).

---

## Two-Layer Design — And Why There Is NO Auto-Compounding "Memory Ledger"

PromptPrism separates **portable intelligence** from **project taste**:

1. **Layer A — Portable Meta-Brain (`agents/*`):** 100% project- and OS-agnostic. Drop it into a Next.js SaaS, a Flutter app, a Rust CLI, or a CAD/hardware repo unchanged.
2. **Layer B — Curated Project Cartridge (`.agents/founder_dna.md`, `<= 15` lines):** Your domain taste, business ROI, live context pointers, and protected local paths.

> **Why no auto-appended "taste memory" file?**
> Auto-compounding rule files snowball into stale, contradicting dogma that fights future creativity and bloats every prompt. PromptPrism intentionally keeps `.agents/founder_dna.md` **under 15 hand-curated lines** and lets your linters and automated tests enforce mechanical rules.

---

## 60-Second Quickstart (True 1-Line Zero-Clone Install)

Run **one command** inside any project directory — zero cloning, zero dependencies:

### macOS / Linux / WSL
```bash
# Install for Antigravity + Claude Code + OpenCode + starter founder_dna.md
curl -fsSL https://raw.githubusercontent.com/kalifck/PromptPrism/main/scripts/install.sh | bash -s -- --all --init-dna

# Or install @prism globally for OpenCode / T3 Code across EVERY project
curl -fsSL https://raw.githubusercontent.com/kalifck/PromptPrism/main/scripts/install.sh | bash -s -- --opencode-global
```

### Windows (PowerShell 5.1+ / 7+)
```powershell
# Install for Antigravity + Claude Code + OpenCode + starter founder_dna.md
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalifck/PromptPrism/main/scripts/install.ps1))) -All -InitDna

# Or install @prism globally for OpenCode / T3 Code across EVERY project
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalifck/PromptPrism/main/scripts/install.ps1))) -OpenCodeGlobal
```

<details>
<summary><strong>Offline / cloned install & individual harness flags</strong></summary>

```bash
git clone https://github.com/kalifck/PromptPrism.git
./PromptPrism/scripts/install.sh --target /path/to/your-repo --all --init-dna
# Windows: .\PromptPrism\scripts\install.ps1 -Target C:\path\to\your-repo -All -InitDna
```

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
├── examples/
│   └── demo-dashboard/       # 30-second zero-setup runnable demo sandbox
├── templates/
│   ├── founder_dna.example.md
│   └── examples/             # SaaS Web & Hardware/CAD cartridges
├── docs/
│   ├── PROTOCOL.md           # Complete v1.0 protocol & 3-Gate router
│   └── THESIS.md             # Intent vs. Grounding, Context Quarantine & ROI curve
├── scripts/
│   ├── install.ps1           # Windows PowerShell installer (local + zero-clone remote)
│   └── install.sh            # macOS / Linux / WSL installer (local + zero-clone remote)
├── llms.txt                  # AI-agent discovery & self-install index
├── LICENSE                   # Apache License 2.0
└── NOTICE                    # Attribution & brand notice
```

---

## License & Credits

Licensed under the **[Apache License 2.0](LICENSE)** © 2026 [kalifck](https://github.com/kalifck).
Free for personal and commercial use with zero friction — derivatives must retain the attribution in [`NOTICE`](NOTICE) (and the **PromptPrism** name/brand remains protected under Section 6).
