<p align="center">
  <img src="assets/hero-banner.jpg" alt="PromptPrism — One raw human prompt beam refracted through live codebase context into five parallel engineering laser beams" width="100%" />
</p>

<h1 align="center">PromptPrism v2</h1>

<p align="center">
  <strong>Drop your raw, unordered idea in. One crystal pass against your live repo refracts it into a locked-in engineering spectrum — <em>before</em> your coding agents cook.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-38bdf8?style=for-the-badge" alt="Apache 2.0 License" /></a>
  <img src="https://img.shields.io/badge/Antigravity_v2_Kit_%7C_Claude_%7C_OpenCode_%7C_Cursor-10b981?style=for-the-badge" alt="Multi-Harness Compatible" />
  <img src="https://img.shields.io/badge/Strictly_Read--Only-f59e0b?style=for-the-badge" alt="Strictly Read-Only" />
  <img src="https://img.shields.io/badge/Zero_Dependencies_(Python_3.10%2B_stdlib)-a78bfa?style=for-the-badge" alt="Zero Dependencies" />
</p>

---

## Why PromptPrism v2?

Most "prompt enhancers" rewrite your message with fluffy buzzwords (*"write clean, scalable, production-ready code"*) **without reading a single line of your repository**. That creates a telephone game where builder agents hallucinate file paths, collide on shared helpers or `conftest.py`, dump 2,000-line test logs into context, and burn **50k–200k tokens** thrashing through broken retries.

**PromptPrism v2** is a portable, **zero-dependency Google Antigravity Workspace Customization kit** built around a strictly read-only **Codebase-Grounded Reality Compiler & Falsification Ratchet** (`@prompt-prism`), paired with a Flash context-firewall scout (`@scout-medic`), an active AST blast-radius & lock-check engine (`scripts/repo_graph.py`), a silent-pass blackbox test runner (`scripts/bb_test.py`), and a HITL post-compaction handoff skill (`/baton`).

### What's New in v2

| Component | Path | Purpose |
|---|---|---|
| **`@prompt-prism` v2** | `agents/antigravity/agents/prompt-prism.md` | Persona-free Reality Compiler & Falsification Ratchet (`inheritMcp: false` default, 3-tier memory load, AST `--impact`/`--lock-check`, side-effect-free scratch policy, Turn 2+ `git status`/`git diff --stat` disk-delta sensor, mechanical `0. PRISM ACK`, Hand-in-Hand HITL Smoke Handoff) |
| **AST Blast-Radius, Contracts & ADRs** | `scripts/repo_graph.py` | Pure stdlib Python `ast` + zero-dep JS/TS, C/C++ & Rust edge scanner with `mtime` cache (`.blackbox/graph_cache.json`), regex fallback on `SyntaxError`, `> 8` leaf fan-out collapse, executable `.agents/couplings.json` (`--verify-couplings`), gated `docs/adr/` + 1-command `--graduate-adr`, read-only `--outline`, `--lock-check`, `--write-map` (`< 12 KB`) |
| **Silent-Pass Multi-Kind Runner** | `scripts/bb_test.py` | Multi-kind blackbox wrapper (`--kind test\|typecheck\|lint\|build\|diff\|3d\|cmd` + `.agents/bb_test.json` profiles + `--changed` blast-radius test selection); archives full logs in `.blackbox/latest_raw.log` + indexed `.blackbox/latest_fail.json`; 1-line `PASS [...]` / `<= 3`-line `NO PASS`, shell-safe `--show 1`, adaptive `--max-lines` hints, Strike-2 auto-slice, smart diff collapse |
| **3D / G-Code Oracle *(opt-in)*** | `scripts/bb_3d.py` | Pure-stdlib pre-digester & physics oracle (`--with-3d`) for `.gcode` (incl. `G2/G3` arcs, pre-layer-0 primes, comment-free FullControl Z-bands & `dE/dL` percentiles), binary/ASCII `.stl`, and ISO-10303-21 `.step`: `<= 250`-tok `--summary`, stateful `--slice` (`STATE_IN`/`STATE_OUT`), `--check` (`BLOB`/`PLUNGE`/`CONE`/`OPEN_MESH`/`NAN`) |
| **Context ROI & Recall Telemetry** | `scripts/prism_gain.py` | Silent SQLite WAL ledger (`.blackbox/prism_metrics.db`, `PRISM_METRICS=0` opt-out) tracking per-kind net stdout compression, slice-capped 1-hop AST offload, `deep_recall` health, episode 1-shot recovery, and dual 500k window runway (`--markdown` / `--json` / `--roots`) |
| **Telemetry UI MCP App *(opt-in)*** | `plugins/prism-telemetry-ui/` | Optional local Antigravity MCP App (`--with-ui`) providing an `aux_pane` side-panel and `global` full-page dark/light dashboard over `prism_gain.py --json`; UI helpers use `_meta.ui.visibility: ["app"]` (0 schema bloat by default) |
| **Adversarial Bench & Grade Gate** | `scripts/prism_bench.py` | Red-team benchmark & A–F grading gate (`tests/test_adversarial_bench.py`) scoring every v2.1 module on token delta (with double-read penalty), CPU latency, KV prefix stability, silent-bug catch rate, and code weight |
| **`@scout-medic` Subagent** | `agents/antigravity/agents/scout-medic.md` | Isolated `flash` read-only context firewall (`inheritMcp: false`) for 5+ file scouting and `.blackbox/` triage returning `< 180`-token summaries |
| **`/baton` HITL Skill** | `agents/antigravity/skills/baton/SKILL.md` | Refreshes machine state in `.blackbox/BATON.md` (`UPDATED_AT`, `GIT_HEAD_SHA`, `ACTIVE_OBJECTIVE`, `LOCKED_DECISIONS`, `GRAVEYARD`, `NEXT_VERIFY`) without overwriting human `@HITL_OVERRIDE`, and prints the exact `/compact` re-hydration command |
| **Workspace Installer & Hooks** | `prism_init.py` | Cross-platform Python stdlib installer (`--target`, `--dry-run`, `--force-scripts`, `--install-global-rule`, `--with-ui`, `--with-hooks`, `--with-3d`); non-destructively preserves existing `AGENTS.md` and `.agents/founder_dna.md` |

### The 5-Band Engineering Spectrum

| Band | Refraction Output | What It Prevents |
|---|---|---|
| 🔵 **Cyan** | **Disjoint File & Chokepoint Locks** | Parallel workers overwriting each other or colliding on shared helpers / `conftest.py` (`WRITE: W1 \| READ-ONLY: W2`) |
| 🟢 **Emerald** | **Verified Wire & Dark-Matter Contracts** | Hallucinated API keys, unit/stride drift, or broken cross-language edges declared in `.agents/couplings.json` |
| 🟡 **Amber** | **Top-4 Bug Pre-Flight + Falsification Audit** | Init/TDZ load-order crashes, fallback-priority clobbering, contract drift, dirty test fixtures, and silent collateral edits |
| 🔴 **Coral** | **Mandatory `10× Leap Check`** | Settling for slow incremental workarounds when a cleaner architecture breaks the trade-off curve |
| 🟣 **Violet** | **HITL Smoke Handoff & Opt-In `Mode 2b`** | After green deterministic CLI tests, hands live UI checks to the human via a 3-bullet smoke checklist (skipping 20k-token headless browser QA unless requested or unattended) |

---

## Orthogonal 3-Tier Memory Architecture

PromptPrism v2 splits persistent context into **three orthogonal, strictly scoped files** so product taste, technical invariants, and ephemeral session state never pollute each other — and **never snowball** into stale dogma:

| Tier | File | Scope & Owner | What Belongs Here | Maintenance Rule |
|---|---|---|---|---|
| **Tier 1 — Product Taste** | `.agents/founder_dna.md` | Repo-scoped, **Human-curated** (`<= 15` lines) | Commercial ROI, user taste, protected local servers/paths, shell conventions, introspection pointers | Hand-pruned ONLY — never auto-appended |
| **Tier 2 — Technical Spine** | `AGENTS.md` | Repo-scoped, **Sniper Spine** (`800–1,400` tokens) | System boundaries, physical units/strides, wire types, anti-prior `DO NOT` laws, `bb_test.py` & `repo_graph.py` gates | Versioned with code (`templates/AGENTS.template.md`) |
| **Tier 3 — Session Baton** | `.blackbox/BATON.md` | Gitignored runtime handoff (**HITL + `/baton`**) | Human-locked `@HITL_OVERRIDE` + machine `UPDATED_AT`, `GIT_HEAD_SHA`, `ACTIVE_OBJECTIVE`, `LOCKED_DECISIONS`, `GRAVEYARD`, `NEXT_VERIFY` | Updated via `/baton`; `@HITL_OVERRIDE` is read-only for agents |

Optional global rule (`--install-global-rule`): writes a `< 180`-token `always_on` micro-rule to `~/.gemini/config/rules/context-hygiene.md` without touching `~/.gemini/AGENTS.md`.

---

## How Orchestrator + `@prompt-prism` + `@scout-medic` Collaborate

<p align="center">
  <img src="assets/refraction-diagram.jpg" alt="Scattered chaotic white sparks entering a crystal prism and emerging as five perfectly parallel neon beams" width="100%" />
</p>

```mermaid
flowchart LR
    H["Raw Human Prompt"] --> G{"3-Gate Auto-Bypass"}
    G -- "1-2 clear files" --> D["Direct Edit (0 extra tokens)"]
    G -- "5+ file scout / log triage" --> SM["@scout-medic (Flash Firewall)<br/>repo_graph / bb_test --show<br/>&lt; 180-token summary"]
    SM --> O["Main Orchestrator"]
    G -- "3+ files / cross-layer / visual" --> P["@prompt-prism (Warm Read-Only)<br/>3-Tier Memory + repo_graph.py<br/>--impact &amp; --lock-check"]
    P --> S["&lt;PRISM_DIRECTIVE&gt;<br/>Locks · Contracts · Top-4 · 10x Leap"]
    S --> W1["Worker W1"]
    S --> W2["Worker W2"]
    W1 --> T["python scripts/bb_test.py<br/>1-line PASS / &lt;= 3-line NO PASS"]
    W2 --> T
    T -- "0. PRISM ACK + git diff" --> P2["@prompt-prism Mode 2 / 2b<br/>Disk-Delta Sensor + Falsification"]
    P2 -- "Before /compact" --> B["/baton -&gt; .blackbox/BATON.md"]
```

1. **Routine 1–2 file tweaks:** Orchestrator edits directly (**0** extra subagent tokens).
2. **Broad exploration (5+ files) or `.blackbox/` failure triage:** Orchestrator delegates to **`@scout-medic`** (`model: flash`, `inheritMcp: false`), keeping raw search output and stack traces quarantined outside the main window and returning a `< 180`-token summary.
3. **Mode 1 Pre-Code Crucible (3+ files, cross-layer, parallel workers, visual):** Orchestrator spawns **`@prompt-prism`** once (reused warm via `send_message` on Turn 2+). PromptPrism loads the 3-tier memory (`founder_dna.md`, `AGENTS.md`, `BATON.md`), queries `repo_graph.py --impact` and `--lock-check`, checks `.agents/couplings.json`, runs the `10× Leap Check` + Top-4 Bug Pre-Flight, and emits a `< 600`-token `<PRISM_DIRECTIVE>` locking shared chokepoints (`WRITE: W1 | READ-ONLY: W2`).
4. **Execution & Silent-Pass Verification:** Workers paste `<PRISM_DIRECTIVE>` at Line 1, run `python scripts/bb_test.py` (1-line `PASS [...]` or `<= 3`-line `NO PASS` with `--show`), and open completion receipts with:
   `0. PRISM ACK: <verified file::symbol> | <exact 1-line bb_test.py PASS output>`
5. **Mode 2 Falsification Ratchet & Hand-in-Hand HITL Sign-Off:** Warm `@prompt-prism` runs the Disk-Delta Sensor (`git status --porcelain` + `git diff --stat`) and assumes a contract/unit/lock defect exists until disproven against `AGENTS.md` and `couplings.json`. For interactive UI work after green deterministic tests, hand off a 3-bullet Human Smoke Checklist instead of burning tokens on headless browser QA — reserve `Mode 2b` screenshot inspection via `view_file` for explicit visual-QA requests, unattended runs, or human-supplied screenshots.
6. **Clean Compaction:** Run `/baton` before `/compact` so `.blackbox/BATON.md` freezes settled decisions and `GRAVEYARD` dead-ends without overwriting `@HITL_OVERRIDE`.

---

## Quickstart — Installing PromptPrism v2

### Recommended: 1-Command Workspace Installer (`prism_init.py`)
Pure Python 3.10+ standard library — works identically on Windows, macOS, and Linux:

```bash
# Preview every action with zero filesystem writes
python prism_init.py --target /path/to/your-workspace --dry-run

# Install agents, /baton skill, repo_graph.py, bb_test.py, and missing scaffolds
python prism_init.py --target /path/to/your-workspace

# Optional: also install the < 180-token global micro-rule to ~/.gemini/config/rules/context-hygiene.md
python prism_init.py --target /path/to/your-workspace --install-global-rule

# Optional: opt-in to the local Antigravity MCP App Telemetry Dashboard (aux_pane + global views)
python prism_init.py --target /path/to/your-workspace --with-ui

# Optional: opt-in PreToolUse guards for Claude Code, Cursor & OpenCode
# (Note: Google Antigravity and Codex CLI do not execute Claude/OpenCode hooks; they rely on context-hygiene.md)
python prism_init.py --target /path/to/your-workspace --with-hooks

# Optional: opt-in 3D / G-Code / STL / STEP pre-digester + physics oracle (scripts/bb_3d.py)
python prism_init.py --target /path/to/your-workspace --with-3d

# Optional: overwrite customized scripts/repo_graph.py, scripts/bb_test.py & scripts/prism_gain.py with latest kit versions
python prism_init.py --target /path/to/your-workspace --force-scripts
```

**Non-destructive & zero-bloat guarantees:**
- Creates `.agents/founder_dna.md`, `.agents/couplings.json`, `.blackbox/BATON.md`, and appends `.blackbox/` to `.gitignore` **only if missing**.
- **Never** overwrites an existing project `AGENTS.md`, `.agents/founder_dna.md`, or `~/.gemini/AGENTS.md` (pass `--init-agents` only if you want to create a starter `AGENTS.md` when none exists).
- **Opt-in MCP UI:** Without `--with-ui`, no `mcp_config.json` or UI plugin is installed — CLI-only workspaces pay **0** MCP schema tokens. When `--with-ui` is enabled, `.agents/plugins/prism-telemetry-ui/` exposes `aux_pane` and `global` entrypoints ("Prism Telemetry"), keeps data-fetch/export helpers hidden from the model via `_meta.ui.visibility: ["app"]`, and returns compact plain-text fallback summaries if invoked from Antigravity CLI.

### Everyday Kit Commands (Inside Any Installed Workspace)

```bash
# 1. Inspect AST signatures, 1-hop consumers, collapsed leaf pools, and couplings.json (< 35 lines)
python scripts/repo_graph.py --impact "core/schema.py"

# 2. Check parallel worker scopes for overlaps and shared 1-hop helper/conftest.py chokepoints
python scripts/repo_graph.py --lock-check services/billing.py -- services/shipping.py

# 3. Generate .agents/rules/module-map.md (trigger: model_decision, < 12,000 bytes)
python scripts/repo_graph.py --write-map

# 4. Run tests through the silent-pass blackbox wrapper (1-line PASS / <= 3-line NO PASS)
python scripts/bb_test.py --changed                 # Fast inner-loop: only tests in git blast radius
python scripts/bb_test.py                           # Full suite sign-off
python scripts/bb_test.py --show 1 --max-lines 40

# 4b. Graduate a repeated BATON GRAVEYARD scar into a gated <= 15-line ADR (auto-fills touches:)
python scripts/repo_graph.py --graduate-adr "Float32 stride is 8" --why "..." --rule "..."

# 5. Inspect Context ROI & Recall Telemetry (human/README analytics; silent WAL ledger)
python scripts/prism_gain.py --days 7 --window 500000
python scripts/prism_gain.py --serve                # Live interactive browser panel (OpenCode/T3/Claude/Codex/any harness!)
python scripts/prism_gain.py --open                 # One-shot self-contained HTML snapshot in browser
python scripts/prism_gain.py --html                 # Write .blackbox/telemetry_dashboard.html (offline / CI artifact)
python scripts/prism_gain.py --markdown             # Aggregate-only README table + Shields.io badges
python scripts/prism_gain.py --roots repoA repoB    # Multi-workspace rollup scorecard
python scripts/prism_gain.py --json                 # Machine-readable JSON export
python scripts/prism_gain.py --reset --yes          # Clear ledger cleanly (opt-out via PRISM_METRICS=0)
```

> **Telemetry Design Note:** `bb_test.py` and `repo_graph.py` log strictly append-only rows to `.blackbox/prism_metrics.db` (`WAL` + `synchronous=NORMAL` + `300ms` busy timeout, zero stdout noise, opt-out via `PRISM_METRICS=0`). `prism_gain.py` is intentionally kept out of agent prompts (`prompt-prism.md`, `AGENTS.template.md`, `context-hygiene.md`) so active sessions pay zero prompt tokens and agents cannot poll or game their own scoreboard. It reports both **Hard Measured Runway** (`bb_test` raw minus emitted minus `--show` recall spend) and **Estimated Effective Runway** (Hard Measured plus 10-minute deduplicated, canary-capped 1-hop AST offload).

<details>
<summary><strong>Zero-clone remote installers & multi-harness flags (Antigravity, Claude Code, OpenCode, Cursor / Codex)</strong></summary>

> **Host vs. Harness Taxonomy:** Multi-provider GUI hosts like **T3 Code** (or VS Code / terminal) can run *any* underlying harness (Antigravity, Claude Code, OpenCode, Codex CLI). Install the files matching the **agent harness** your thread runs on. Note that `--with-hooks` (`PreToolUse` guards) executes on **Claude Code, Cursor, and OpenCode** only — **Google Antigravity and Codex CLI** do not run Claude/OpenCode hooks and instead rely on `context-hygiene.md` and `AGENTS.md`.

```bash
# macOS / Linux / WSL
curl -fsSL https://raw.githubusercontent.com/kalifck/PromptPrism/main/scripts/install.sh | bash -s -- --all --init-dna
```

```powershell
# Windows PowerShell (5.1+ / 7+)
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalifck/PromptPrism/main/scripts/install.ps1))) -All -InitDna
```

| Agent Harness *(run directly or inside a multi-provider host like T3 Code)* | Target Path | Executes `--with-hooks`? |
|---|---|---|
| **Google Antigravity (v2 Workspace Kit via `prism_init.py`)** | `.agents/agents/{prompt-prism,scout-medic}.md`, `.agents/skills/baton/SKILL.md`, `scripts/{repo_graph,bb_test,prism_gain}.py` | No (uses `context-hygiene.md`) |
| **Google Antigravity (Plugin bundle)** | `.agents/plugins/prompt-prism/{plugin.json,agents/prompt-prism.md}` | No (uses `context-hygiene.md`) |
| **Claude Code** | `.claude/agents/prompt-prism.md` | Yes (`.claude/settings.json`) |
| **OpenCode** | `.opencode/agents/prism.md` (or global `~/.config/opencode/agents/prism.md`) | Yes (`.opencode/plugins/prism-guard.js`) |
| **Cursor** | `.cursor/rules/prompt-prism.mdc` | Yes (`.cursor/hooks.json`) |
| **Codex CLI** | `AGENTS.md` + `.cursor/rules/prompt-prism.mdc` | No (uses `AGENTS.md`) |

</details>

---

## Real Example & 30-Second Zero-Setup Demo

This repository still ships [`examples/demo-dashboard/`](examples/demo-dashboard/) — a tiny zero-dependency 5,000-row dashboard (`index.html`, `styles.css`, `app.js`) with 3 planted real-world bugs (broken dark-mode overrides, O(N²) `innerHTML +=` scroll lag, and a stubbed export button):

1. Open `examples/demo-dashboard/index.html` in your browser.
2. Prompt your AI agent:
   > **"Run PromptPrism on `examples/demo-dashboard`: yo cook me a full meal — add real dark mode, instant search, crisp PDF export, and kill the scroll lag!"**
3. Watch PromptPrism read the real files, catch all 3 traps, fire the `10× Leap Check` (30-row virtualizer + browser `@media print`, 0 KB deps), and emit a tight `<PRISM_DIRECTIVE>` that ships cleanly on Attempt 1.

---

## Real Token Math: More or Fewer Tokens?

PromptPrism uses a **3-Gate Auto-Bypass Router** — it **rests on trivial edits** (`0` extra tokens) and pays for itself **5×–10× over** on complex multi-file tasks by cutting exploratory reads, silencing noisy test logs (`bb_test.py`), and eliminating retry loops:

| Task Size | Direct (No PromptPrism) | Via Warm PromptPrism v2 | Net Token Impact |
|---|---:|---:|---|
| **Trivial 1–2 file fix** | `3k – 8k` | *(Auto-Bypassed!)* | **`0` extra tokens** |
| **Medium 2–4 file feature** | `25k – 45k` *(often 1 retry)* | `18k – 30k` *(warm delta + silent `bb_test`)* | **`-20%` to `-35%` fewer** |
| **Hard multi-file / cross-layer PR** | `100k – 250k+` *(collisions, raw tracebacks, retries)* | `40k – 75k` *(AST lock-check + Attempt 1 PASS)* | **`-45%` to `-70%` fewer tokens** |

Read the full protocol in [`docs/PROTOCOL.md`](docs/PROTOCOL.md) and the engineering thesis in [`docs/THESIS.md`](docs/THESIS.md).

---

## Repository Layout

```text
PromptPrism/
├── prism_init.py                           # Zero-dependency cross-platform workspace installer
├── agents/
│   ├── antigravity/
│   │   ├── plugin.json                     # Antigravity plugin manifest (v2.0.0)
│   │   ├── agents/
│   │   │   ├── prompt-prism.md             # PromptPrism v2 Reality Compiler & Falsification Ratchet
│   │   │   └── scout-medic.md              # Flash read-only context-firewall subagent (< 180 tokens)
│   │   └── skills/
│   │       └── baton/SKILL.md              # /baton HITL post-compaction handoff skill
│   ├── claude-code/                        # Claude Code subagent
│   ├── opencode/                           # OpenCode @prism subagent
│   └── cursor-codex/                       # Cursor / Codex portable rule
├── plugins/
│   └── prism-telemetry-ui/                 # Optional MCP App plugin (opt-in via `prism_init.py --with-ui`)
│       ├── plugin.json                     # Antigravity plugin manifest
│       ├── mcp_config.json                 # Stdio MCP config using ${PLUGIN_ROOT}
│       ├── server.py                       # Zero-dep Python stdlib MCP stdio server
│       ├── ui/dashboard.html               # Bundled single-file dark/light MCP App HTML
│       └── ui_src/                         # Auditable JS/HTML source + esbuild bundler
├── scripts/
│   ├── repo_graph.py                       # Active AST blast-radius, lock-check, couplings, ADRs & --outline
│   ├── bb_test.py                          # Silent-pass multi-kind blackbox wrapper + numeric --show + strike-2
│   ├── bb_3d.py                            # Opt-in (--with-3d) G-code / STL / STEP pre-digester + physics oracle
│   ├── prism_gain.py                       # SQLite WAL Context ROI & recall telemetry scorecard
│   ├── prism_bench.py                      # Skeptical red-team benchmark & A–F grading gate
│   ├── install.ps1                         # Windows PowerShell remote/local installer
│   └── install.sh                          # macOS / Linux / WSL remote/local installer
├── templates/
│   ├── AGENTS.template.md                  # 5-section Sniper Spine (800–1,400 tokens)
│   ├── BATON.template.md                   # HITL @HITL_OVERRIDE + machine baton template
│   ├── adr.template.md                     # <= 15-line gated ADR template (docs/adr/)
│   ├── couplings.template.json             # Executable cross-language coupling overlay
│   ├── founder_dna.template.md             # Tier-1 curated Founder DNA cartridge (<= 15 lines)
│   ├── founder_dna.example.md              # Legacy v1 alias preserved for remote installers
│   ├── hooks/                              # Opt-in (--with-hooks) Claude/Cursor/OpenCode PreToolUse guards
│   ├── rules/context-hygiene.md            # Optional global always_on micro-rule (< 180 tokens)
│   └── examples/                           # SaaS Web & Hardware/CAD cartridges
├── tests/                                  # Self-tests (run via `python scripts/bb_test.py`)
├── examples/demo-dashboard/                # 30-second zero-setup runnable demo sandbox
├── docs/
│   ├── PROTOCOL.md                         # Complete v2.0 protocol, 3-tier memory & collaboration flow
│   └── THESIS.md                           # Intent vs. Grounding, Context Quarantine & ROI curve
├── assets/                                 # Optical hero & refraction visuals
├── llms.txt                                # AI-agent discovery & self-install index
├── LICENSE                                 # Apache License 2.0
└── NOTICE                                  # Attribution & brand notice
```

---

## License & Credits

Licensed under the **[Apache License 2.0](LICENSE)** © 2026 [kalifck](https://github.com/kalifck).
Free for personal and commercial use with zero friction — derivatives must retain the attribution in [`NOTICE`](NOTICE) (and the **PromptPrism** name/brand remains protected under Section 6).
