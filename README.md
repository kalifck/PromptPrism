<p align="center">
  <img src="assets/hero-banner.jpg" alt="PromptPrism — One raw human prompt beam refracted through live codebase context into five parallel engineering laser beams" width="100%" />
</p>

<h1 align="center">PromptPrism v2.4</h1>

<p align="center">
  <strong>Plan, edit and review in one conversation. Bring in only the code you need.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-38bdf8?style=for-the-badge" alt="Apache 2.0 License" /></a>
  <img src="https://img.shields.io/badge/Antigravity_v2_Kit_%7C_Claude_%7C_OpenCode_%7C_Cursor-10b981?style=for-the-badge" alt="Multi-Harness Compatible" />
  <img src="https://img.shields.io/badge/Strictly_Read--Only-f59e0b?style=for-the-badge" alt="Strictly Read-Only" />
  <img src="https://img.shields.io/badge/Zero_Dependencies_(Python_3.10%2B_stdlib)-a78bfa?style=for-the-badge" alt="Zero Dependencies" />
</p>

---

## Solo by default

The main assistant handles every task with **zero helpers**, including large refactors, debugging and review. File counts, failures and a long conversation never trigger delegation. The local Python tools can index a large repository without sending its contents to a model.

| Request | What happens |
|---|---|
| Ordinary request or `[SNIPER]` | Inspect the owning symbol, edit and run a focused check. |
| `[COOK]` | Settle shared contracts first, then implement and verify sequentially. |
| `[REDTEAM]` | Challenge the proposal inline before editing. |
| Explicit helper request such as `[DUO]` | Allow at most one read-only helper for the entire task. Send one question, relevant snippets and constraints in fresh context. Stay solo if isolation is unavailable. |

A no-helper instruction always wins. These are instructions for the host assistant. PromptPrism has no control over provider billing or delegation by other plugins.

### Local tools

| Component | Path | Purpose |
|---|---|---|
| **AST Blast-Radius, Contracts & ADRs** | `scripts/repo_graph.py` | Pure stdlib Python `ast` + zero-dep JS/TS, C/C++ & Rust edge scanner with `mtime` cache (`.blackbox/graph_cache.json`), regex fallback on `SyntaxError`, `> 8` leaf fan-out collapse, executable `.agents/couplings.json` (`--verify-couplings`), gated `docs/adr/` + 1-command `--graduate-adr`, read-only `--outline`, `--lock-check`, `--write-map` (`< 12 KB`) |
| **Silent-Pass Multi-Kind Runner** | `scripts/bb_test.py` | Multi-kind blackbox wrapper (`--kind test\|typecheck\|lint\|build\|diff\|3d\|cmd` + `.agents/bb_test.json` profiles + `--changed` blast-radius test selection); archives full logs in `.blackbox/latest_raw.log` + indexed `.blackbox/latest_fail.json`; 1-line `PASS [...]` / `<= 3`-line `NO PASS`, shell-safe `--show 1`, adaptive `--max-lines` hints, Strike-2 auto-slice, smart diff collapse |
| **3D / G-Code Oracle *(opt-in)*** | `scripts/bb_3d.py` | Pure-stdlib pre-digester & physics oracle (`--with-3d`) for `.gcode` (incl. `G2/G3` arcs, pre-layer-0 primes, comment-free FullControl Z-bands & `dE/dL` percentiles), binary/ASCII `.stl`, and ISO-10303-21 `.step`: `<= 250`-tok `--summary`, stateful `--slice` (`STATE_IN`/`STATE_OUT`), `--check` (`BLOB`/`PLUNGE`/`CONE`/`OPEN_MESH`/`NAN`) |
| **Context ROI & Recall Telemetry** | `scripts/prism_gain.py` | Silent SQLite WAL ledger (`.blackbox/prism_metrics.db`, `PRISM_METRICS=0` opt-out) tracking per-kind net stdout compression, slice-capped 1-hop AST offload, `deep_recall` health, episode 1-shot recovery, and dual 500k window runway (`--markdown` / `--json` / `--roots`) |
| **Telemetry UI MCP App *(opt-in)*** | `plugins/prism-telemetry-ui/` | Optional local Antigravity MCP App (`--with-ui`) providing an `aux_pane` side-panel and `global` full-page dark/light dashboard over `prism_gain.py --json`; UI helpers use `_meta.ui.visibility: ["app"]` (0 schema bloat by default) |
| **Adversarial Bench & Grade Gate** | `scripts/prism_bench.py` | Red-team benchmark & A–F grading gate (`tests/test_adversarial_bench.py`) scoring every v2.1 module on token delta (with double-read penalty), CPU latency, KV prefix stability, silent-bug catch rate, and code weight |
| **`/baton` HITL Skill** | `agents/antigravity/skills/baton/SKILL.md` | Refreshes machine state in `.blackbox/BATON.md` (`UPDATED_AT`, `GIT_HEAD_SHA`, `ACTIVE_OBJECTIVE`, `LOCKED_DECISIONS`, `GRAVEYARD`, `NEXT_VERIFY`) without overwriting human `@HITL_OVERRIDE`, and prints the exact `/compact` re-hydration command |
| **Workspace Installer & Hooks** | `prism_init.py` | Cross-platform Python stdlib installer (`--target`, `--dry-run`, `--force-scripts`, `--install-global-rule`, `--with-ui`, `--with-hooks`, `--with-3d`); non-destructively preserves existing `AGENTS.md` and `.agents/founder_dna.md` |

## Orthogonal 3-Tier Memory Architecture

PromptPrism v2 splits persistent context into **three orthogonal, strictly scoped files** so product taste, technical invariants, and ephemeral session state never pollute each other — and **never snowball** into stale dogma:

| Tier | File | Scope & Owner | What Belongs Here | Maintenance Rule |
|---|---|---|---|---|
| **Tier 1 — Product Taste** | `.agents/founder_dna.md` | Repo-scoped, **Human-curated** (`<= 15` lines) | Commercial ROI, user taste, protected local servers/paths, shell conventions, introspection pointers | Hand-pruned ONLY — never auto-appended |
| **Tier 2 — Technical Spine** | `AGENTS.md` | Repo-scoped, **Sniper Spine** (`800–1,400` tokens) | System boundaries, physical units/strides, wire types, anti-prior `DO NOT` laws, `bb_test.py` & `repo_graph.py` gates | Versioned with code (`templates/AGENTS.template.md`) |
| **Tier 3 — Session Baton** | `.blackbox/BATON.md` | Gitignored runtime handoff (**HITL + `/baton`**) | Human-locked `@HITL_OVERRIDE` + machine `UPDATED_AT`, `GIT_HEAD_SHA`, `ACTIVE_OBJECTIVE`, `LOCKED_DECISIONS`, `GRAVEYARD`, `NEXT_VERIFY` | Updated via `/baton`; `@HITL_OVERRIDE` is read-only for agents |

Optional global rule (`--install-global-rule`): writes a `< 180`-token `always_on` micro-rule to `~/.gemini/config/rules/context-hygiene.md` without touching `~/.gemini/AGENTS.md`.

---

## Update an existing workspace

From a current PromptPrism checkout, preview the migration. Remove `--dry-run` to apply it.

```sh
python prism_init.py --target /path/to/project --migrate-solo --force-scripts --dry-run
```

- `--migrate-solo` creates a missing `AGENTS.md` or replaces recognized legacy routing rules. It saves the original in `.blackbox/` and preserves human overrides. Check custom instructions and any separately installed provider prompts for older delegation rules.
- `--force-scripts` replaces the installed Python tools. Keep your customizations before using it. Add `--with-3d` for the optional print tools.
- If you use the Gemini global rule, add `--install-global-rule` to replace it across workspaces. Check for local customizations first.
- Start a fresh session to reload instructions. Use [the workflow guide](docs/PROTOCOL.md) for scoped context and failure triage.

## Quickstart — Installing PromptPrism v2

### Recommended: 1-Command Workspace Installer (`prism_init.py`)
Pure Python 3.10+ standard library — works identically on Windows, macOS, and Linux:

```bash
# Preview every action with zero filesystem writes
python prism_init.py --target /path/to/your-workspace --dry-run

# Install agents, /baton skill, repo_graph.py, bb_test.py, and missing scaffolds
python prism_init.py --target /path/to/your-workspace --init-agents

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
- Existing `AGENTS.md` stays intact unless you pass `--migrate-solo`. Use `--init-agents` for a new project. Existing founder preferences and `~/.gemini/AGENTS.md` stay intact.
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

## Check context use

```sh
python scripts/repo_graph.py --context scripts/repo_graph.py::RepoGraph.render_impact
python scripts/repo_graph.py --slice scripts/repo_graph.py::1-25 --max-bytes 1024
python scripts/prism_gain.py --json
```

`context_usage` counts output bytes from successful context and slice queries, identical repeated packets, manually reported helpers and verification time. Repeated queries have the same output digest in the same workspace. The ledger stores a digest instead of source text. Use `--record-helper` once per actual helper launch when tracking usage. Set `PRISM_METRICS=0` to disable logging. Token savings estimates use heuristics. Only your provider can report actual quota usage.

## Repository Layout

```text
PromptPrism/
├── prism_init.py                           # Zero-dependency cross-platform workspace installer
├── agents/
│   ├── antigravity/
│   │   ├── plugin.json                     # Antigravity plugin manifest (v2.0.0)
│   │   ├── agents/
│   │   │   ├── prompt-prism.md             # PromptPrism v2 Reality Compiler & Falsification Ratchet
│   │   │   └── scout-medic.md              # Optional isolated read-only scout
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
