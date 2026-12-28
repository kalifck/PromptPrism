<p align="center">
  <img src="assets/hero-banner.jpg" alt="PromptPrism — One raw human prompt beam refracted through live codebase context into five parallel engineering laser beams" width="100%" />
</p>

<h1 align="center">PromptPrism v3</h1>

<p align="center">
  <strong>Plan, edit and review in one conversation. Bring in only the code you need.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-38bdf8?style=for-the-badge" alt="Apache 2.0 License" /></a>
  <img src="https://img.shields.io/badge/Antigravity_v2_Kit_%7C_Claude_%7C_OpenCode_%7C_Cursor-10b981?style=for-the-badge" alt="Multi-Harness Compatible" />
  <img src="https://img.shields.io/badge/Read--Only_Helpers-f59e0b?style=for-the-badge" alt="Read-only helpers" />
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
| **AST Blast-Radius, Shapes & Contracts** | `scripts/repo_graph.py` | Pure stdlib Python `ast` + zero-dep JS/TS (incl. unique-global & `Object.assign(globalThis)` bridges), C/C++ & Rust edge scanner with `mtime` cache, untracked discovery, `--impact --json`, executable `.agents/couplings.json` (`--verify-couplings --check-refs`), gated `docs/adr/` + `--graduate-adr`, `--outline`, data-shape `--skeleton`, `--lock-check`, `--write-map` (`< 12 KB`) |
| **Diff-Scoped Deterministic Gate** | `scripts/prism_gate.py` | Pure stdlib 0-token gate (`--check --analyzers`): `[SCOPE]`, `[LOCAL_IMPORT]`, `[BROKEN_CALLER]`, `[TEST_REMOVED]`, diff-scoped `[LAZY_FALLBACK]`, `[GRAVITY]`, `[ANTI_GOLF]`, `[TEST_WEAKEN]` (`pytest` + `unittest`), config-driven `[HOT_PATH]`, plus HEAD-delta-filtered `ruff`, `ty`, opt-in `pyrefly` (`--output-format json`), `biome lint`, opt-in `tsconfig`-gated TS 7 (`tsgo`/`tsc`), and `node --check` |
| **Change & Breakage Analysis** | `scripts/prism_diff.py` | Used by the gate and `--changed`: finds every change since the branch point (including deletions), files that still import something you removed, and tests that disappeared |
| **Router, Stage-0 Packet & Callsites** | `scripts/prism_packet.py` | Pure stdlib deterministic Trigger Matrix (`--route --phase pre|post`), body-blind data-shape Stage-0 Watchdog packet (`--packet`, `<= 3k` tok + `[STALE_REF]` detector), and grounded caller lines (`--callsites`) for Tier-2 falsification |
| **Silent-Pass Multi-Kind Runner** | `scripts/bb_test.py` | Multi-kind blackbox wrapper (`--kind test\|typecheck\|lint\|build\|diff\|3d\|gate\|cmd` + `.agents/bb_test.json` profiles + `--changed` blast-radius test selection with code-edit warning); archives full logs in `.blackbox/latest_raw.log` + indexed `.blackbox/latest_fail.json`; 1-line `PASS [...]` / `<= 3`-line `NO PASS`, `--show 1`, Strike-2 auto-slice, smart diff collapse |
| **3D / G-Code Oracle *(opt-in)*** | `scripts/bb_3d.py` | Pure-stdlib pre-digester & physics oracle (`--with-3d`) for `.gcode` (incl. `G2/G3` arcs, pre-layer-0 primes, comment-free FullControl Z-bands & `dE/dL` percentiles), binary/ASCII `.stl`, and ISO-10303-21 `.step`: `<= 250`-tok `--summary`, stateful `--slice` (`STATE_IN`/`STATE_OUT`), `--check` (`BLOB`/`PLUNGE`/`CONE`/`OPEN_MESH`/`NAN`) |
| **CLI Context ROI Telemetry** | `scripts/prism_gain.py` | Silent CLI-only SQLite WAL ledger (`.blackbox/prism_metrics.db`, `PRISM_METRICS=0` opt-out; zero MCP/HTML UI overhead) tracking per-kind net stdout compression, AST offload, `deep_recall`, 1-shot recovery, dual 500k runway, and `loop_guardrail` catches (`--markdown` / `--json` / `--roots`) |
| **`/baton` & `prism-loop` Skills** | `agents/antigravity/skills/` | `/baton` refreshes `.blackbox/BATON.md` preserving `@HITL_OVERRIDE`; `prism-loop` provides progressive-disclosure Tier 0/1/2 asymmetric review runbook |
| **Unified Installer & Global Plugin** | `prism_init.py` | Cross-platform Python stdlib installer (`--install-global-plugin`, `--uninstall-global`, `--clean-workspace-duplicates`, `--target`, `--dry-run`, `--force-scripts`, `--with-hooks`, `--with-3d`); non-destructively preserves `AGENTS.md`, `.agents/founder_dna.md`, and custom workspace plugins |

## What a result means

| Exit | Output | Meaning |
|---|---|---|
| 0 | `PASS` | The checks ran and found nothing. |
| 1 | errors / `NO PASS` | A check failed. |
| 3 | `UNVERIFIED` | Nothing was proven: no changes found, unknown base ref, broken config, crashed analyzer, every test skipped, or no test maps to the change. |

Exit 3 is new. If your CI or scripts treated "nothing to check" as success, handle it there. Missing analyzers show up as `ruff:missing` or `ty:missing` and do not fail the gate.

## What is proven and what is not

- **Proven by tests:** `tests/test_false_greens.py` holds changes that must never be green and ordinary changes that must stay green.
- **Tests that are themselves tested:** `python tests/mutation_check.py` breaks the gate, diff and router code and the wrapper's verdict logic, one spot at a time (comparisons, conditions, `and`/`or`, return values, collection updates), and fails if any break goes unnoticed. It leaves out display limits, output parsers, `repo_graph.py`, `bb_3d.py` and `prism_gain.py`.
- **Measured, but small:** the test wrapper shortens output. The saving depends on how noisy your runner is. In this repo it is roughly 260 tokens per run, while the `AGENTS.md` template and rule cost about 1,400 tokens of context.
- **Not proven:** that agents finish more tasks, or use fewer tokens overall, with PromptPrism than without it. No A/B test has been run. The *Unproven AST estimate* in `prism_gain.py` is a guess at files an agent might have read.
- **Not covered:** the gate understands Python and, more lightly, JS/TS. It cannot see dynamic imports, calls on objects or changed function signatures, and it does not replace your test suite.
- **Not a security boundary:** the gate catches shortcuts, not sabotage. An agent with a shell can still weaken an expected value, swap a test for a weaker one of its own, hide a file through `.gitignore`, move the `main` branch, or edit the gate. Switched-off checks (`# prism: allow-…`) and edited rule files are printed as warnings. Read those, and run the gate in CI, from a copy the agent cannot change.

## Orthogonal 3-Tier Memory Architecture

PromptPrism splits persistent context into **three orthogonal, strictly scoped files** so product taste, technical invariants, and ephemeral session state never pollute each other — and **never snowball** into stale dogma:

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

## Quickstart — Installing PromptPrism v3

### Recommended: 1-Command Workspace Installer (`prism_init.py`)
Pure Python 3.10+ standard library — works identically on Windows, macOS, and Linux:

```bash
# Install the unified global Antigravity v3 plugin (~/.gemini/config/plugins/prompt-prism/)
# Automatically removes legacy loose global rules/skills and any retired telemetry UI plugin
python prism_init.py --install-global-plugin

# Preview or cleanly uninstall all global PromptPrism files
python prism_init.py --uninstall-global --dry-run

# Install workspace tools (repo_graph, bb_test, prism_gate, prism_packet, prism_gain) + missing scaffolds
python prism_init.py --target /path/to/your-workspace --init-agents

# Clean shadowed v2.4 workspace agents/skills/telemetry-UI after installing the global plugin
python prism_init.py --target /path/to/your-workspace --clean-workspace-duplicates

# Optional: opt-in PreToolUse guards for Claude Code, Cursor & OpenCode
python prism_init.py --target /path/to/your-workspace --with-hooks

# Optional: opt-in 3D / G-Code / STL / STEP pre-digester + physics oracle (scripts/bb_3d.py)
python prism_init.py --target /path/to/your-workspace --with-3d

# Optional: overwrite customized scripts with latest kit versions
python prism_init.py --target /path/to/your-workspace --force-scripts
```

**Non-destructive & zero-bloat guarantees:**
- Creates `.agents/founder_dna.md`, `.agents/couplings.json`, `.blackbox/BATON.md`, and appends `.blackbox/` to `.gitignore` **only if missing**.
- Existing `AGENTS.md` stays intact unless you pass `--migrate-solo`. Use `--init-agents` for a new project. Existing founder preferences, custom workspace plugins (e.g. `slicercraft-team`), and `~/.gemini/AGENTS.md` stay intact.
- **Zero MCP overhead:** Telemetry is pure CLI SQLite (`prism_gain.py`), adding **0** MCP tool-schema tokens.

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

# 5. Inspect Context ROI & Loop Telemetry (pure CLI SQLite WAL ledger; zero UI/MCP)
python scripts/prism_gain.py --days 7 --window 500000
python scripts/prism_gain.py --markdown             # Aggregate-only README table + Shields.io badges
python scripts/prism_gain.py --roots repoA repoB    # Multi-workspace rollup scorecard
python scripts/prism_gain.py --json                 # Machine-readable JSON export
python scripts/prism_gain.py --reset --yes          # Clear ledger cleanly (opt-out via PRISM_METRICS=0)
```

> **Telemetry Design Note:** `bb_test.py` and `repo_graph.py` log strictly append-only rows to `.blackbox/prism_metrics.db` (`WAL` + `synchronous=NORMAL` + `300ms` busy timeout, zero stdout noise, opt-out via `PRISM_METRICS=0`). `prism_gain.py` is intentionally kept out of agent prompts (`prompt-prism.md`, `AGENTS.template.md`, `context-hygiene.md`) so active sessions pay zero prompt tokens and agents cannot poll or game their own scoreboard. It reports **Hard Measured Runway** (`bb_test` raw minus emitted minus `--show` recall spend) and, separately, an **Unproven AST Estimate** that adds files the agent might otherwise have read.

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
├── prism_init.py                           # Zero-dependency cross-platform workspace + global plugin installer
├── agents/
│   ├── antigravity/
│   │   ├── plugin.json                     # Antigravity plugin manifest (v3.0.0)
│   │   ├── hooks.json                      # Native Antigravity PreToolUse bare-runner guard
│   │   ├── rules/context-hygiene.md        # < 180-token always_on context hygiene rule
│   │   ├── agents/
│   │   │   ├── arch-watchdog.md            # Read-only body-blind architectural guardian
│   │   │   └── diff-falsifier.md           # Single-pass proof-gated Tier-2 falsifier
│   │   └── skills/
│   │       ├── baton/SKILL.md              # /baton HITL post-compaction handoff skill
│   │       └── prism-loop/SKILL.md         # Progressive-disclosure prism-loop runbook
│   ├── claude-code/                        # Claude Code subagent
│   ├── opencode/                           # OpenCode @prism subagent
│   └── cursor-codex/                       # Cursor / Codex portable rule
├── scripts/
│   ├── repo_graph.py                       # Active AST blast-radius, shapes (--skeleton), couplings & ADRs
│   ├── prism_gate.py                       # Diff-scoped 0-token hallucination gate + analyzer delta runner
│   ├── prism_diff.py                       # Changes since the branch point, broken callers, removed tests
│   ├── prism_packet.py                     # Deterministic router (--route), Stage-0 --packet & --callsites
│   ├── bb_test.py                          # Silent-pass multi-kind blackbox wrapper + numeric --show + strike-2
│   ├── bb_3d.py                            # Opt-in (--with-3d) G-code / STL / STEP pre-digester + physics oracle
│   ├── prism_gain.py                       # Pure CLI SQLite WAL Context ROI & loop telemetry scorecard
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
│   ├── PROTOCOL.md                         # Workflow, exit codes, 3-tier memory & collaboration flow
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
