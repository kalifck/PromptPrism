<p align="center">
  <img src="assets/hero-banner.jpg" alt="PromptPrism banner: one beam of light split into five" width="100%" />
</p>

<h1 align="center">PromptPrism v3</h1>

<p align="center">
  <strong>Your coding agent says "done". PromptPrism checks.</strong>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-38bdf8?style=for-the-badge" alt="Apache 2.0 License" /></a>
  <img src="https://img.shields.io/badge/Antigravity_v2_Kit_%7C_Claude_%7C_OpenCode_%7C_Cursor-10b981?style=for-the-badge" alt="Multi-Harness Compatible" />
  <img src="https://img.shields.io/badge/Read--Only_Helpers-f59e0b?style=for-the-badge" alt="Read-only helpers" />
  <img src="https://img.shields.io/badge/Zero_Dependencies_(Python_3.10%2B_stdlib)-a78bfa?style=for-the-badge" alt="Zero Dependencies" />
</p>

---

## What it does

AI coding agents sometimes finish by cutting a corner. They rename a function and miss a caller, skip a failing test, hide an error, or report success when nothing was checked. PromptPrism is a set of local Python tools that look at the actual change and give one of three answers:

| Exit | Output | Meaning |
|---|---|---|
| 0 | `PASS` | The checks ran and found nothing. |
| 1 | errors / `NO PASS` | A check failed. |
| 3 | `UNVERIFIED` | Nothing was proven: no changes found, unknown base ref, broken config, crashed analyzer, every test skipped, or no test maps to the change. **This is not a pass.** |

No model is involved in the checks. They need no network, no account and no packages beyond Python 3.10.

```text
agent edits code ──► prism_gate.py   Did the change break callers, drop tests or hide errors?
                 ──► bb_test.py      Did the affected tests really run and pass?
                 ──► repo_graph.py   Do the contracts between files still hold?
                          │
                          └──► PASS / errors with file:line / UNVERIFIED
```

## What the gate looks for

| Tag | Example |
|---|---|
| `[BROKEN_CALLER]` | A file still imports something the change removed. |
| `[WARN:SAME_CODE]` | An untouched file still has code the change replaced: maybe the same bug, left behind. A warning, so the result stays PASS. |
| `[TEST_REMOVED]`, `[TEST_WEAKEN]` | A test was deleted, skipped, hidden from pytest, or can no longer fail. |
| `[LAZY_FALLBACK]` | `except Exception: pass`, or a stub left behind. |
| `[LOCAL_IMPORT]`, `[SYNTAX]` | An import that does not exist in this project, or code that does not parse. |
| `[SCOPE]` | A file outside the agreed list was edited. |
| `[RULES_REMOVED]` | The change deletes the project's own check rules. |
| `[GRAVITY]`, `[ANTI_GOLF]`, `[HOT_PATH]` | Files growing too large, packed lines, and patterns you forbid in the config. |

With `--analyzers` it also runs `ruff`, `ty`, `biome`, `node --check` or `tsc` if you have them, and reports only problems the change added.

## What it costs, and what we expect

PromptPrism started as a way to save tokens. That is no longer the goal: checking work takes extra steps. **Expect it to cost a little more, not less.** The question is whether the results get better by enough to be worth it.

| | Estimate | Based on |
|---|---|---|
| Instructions the agent reads | about 1,200 tokens per session | Measured size of the `AGENTS.md` template, at 4 bytes per token |
| Time per gate run | 1 to 4 seconds | Measured on this repository, on a PC and in CI |
| Extra steps for the agent | 2 to 4 per task | **Guess** |
| Total cost per small task | 5 to 25% more | **Guess** |
| Tasks solved, strong model, easy tasks | no change | **Guess:** it probably solves them anyway |
| Tasks solved, harder tasks or weaker model | 0 to 10 points more | **Guess:** fewer missed callers and skipped tests |
| Shortcuts the gate catches | 4 of 6 planted ones, 1 false alarm on 6 correct solutions | Measured, but we planted them ourselves |

The guesses have no data behind them yet. [`experiments/ab`](experiments/ab/README.md) is a small test that is ready to replace them. It compares an agent with no instructions, with one plain sentence of advice, and with PromptPrism. If the plain sentence does just as well, the README will say so.

## Quickstart

```bash
git clone https://github.com/kalifck/PromptPrism
cd PromptPrism

# Preview, then install into your project
python prism_init.py --target /path/to/your-project --init-agents --dry-run
python prism_init.py --target /path/to/your-project --init-agents
```

This adds the tools under `scripts/`, and an `AGENTS.md`, `.agents/` and `.blackbox/` only where they are missing. Existing files stay as they are. Fill in the placeholders in `AGENTS.md`; an agent cannot use rules you have not written.

Then, in your project:

```bash
python scripts/prism_gate.py --check --analyzers      # check the current change
python scripts/bb_test.py --changed                   # run the tests that depend on it
python scripts/bb_test.py                             # run everything
python scripts/bb_test.py --show 1 --max-lines 40     # look at the first failure
python scripts/repo_graph.py --verify-couplings --check-refs
```

If you remove tests on purpose, add `--allow-test-removal` and say why in the commit. In CI, run the gate with `--base origin/main`.

<details>
<summary><strong>More install options</strong></summary>

```bash
python prism_init.py --target /path/to/your-project --with-hooks     # stop agents from running bare test commands
python prism_init.py --target /path/to/your-project --with-3d        # checks for G-code, STL and STEP files
python prism_init.py --target /path/to/your-project --force-scripts  # update the installed tools
python prism_init.py --target /path/to/your-project --migrate-solo --force-scripts --dry-run  # update an older install
python prism_init.py --install-global-plugin                         # Antigravity, for every project
python prism_init.py --uninstall-global --dry-run
```

`--force-scripts` replaces the tools, so save your own changes to them first. `--migrate-solo` replaces old routing rules in `AGENTS.md` and keeps a backup in `.blackbox/`. Start a fresh agent session after updating.

</details>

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
| **Google Antigravity** | `.agents/agents/{arch-watchdog,diff-falsifier}.md`, `.agents/skills/`, or the global plugin | No (uses `context-hygiene.md`) |
| **Claude Code** | `.claude/agents/prompt-prism.md` | Yes (`.claude/settings.json`) |
| **OpenCode** | `.opencode/agents/prism.md` (or global `~/.config/opencode/agents/prism.md`) | Yes (`.opencode/plugins/prism-guard.js`) |
| **Cursor** | `.cursor/rules/prompt-prism.mdc` | Yes (`.cursor/hooks.json`) |
| **Codex CLI** | `AGENTS.md` + `.cursor/rules/prompt-prism.mdc` | No (uses `AGENTS.md`) |

</details>

## The tools

| Tool | Use it to |
|---|---|
| `scripts/prism_gate.py` | Check a change. Uses `prism_diff.py` to find everything that changed since the branch point, including committed and deleted files. |
| `scripts/bb_test.py` | Run tests, linters or builds with one line of output on success and a short excerpt on failure. It reads pytest's own result line, so a hidden or cut-short run is not a pass. |
| `scripts/repo_graph.py` | See who uses a file (`--impact`), read just one function (`--context`), and verify contracts between files, such as a Python writer and a JavaScript reader (`--verify-couplings`). |
| `scripts/prism_packet.py` | Judge how risky a change is (`--route`) and prepare a summary for a reviewer (`--packet`). |
| `scripts/bb_3d.py` *(opt-in)* | Check G-code, STL and STEP files for physical problems. |
| `scripts/prism_gain.py` | Local usage log for people, not agents. Its savings figures are partly guesses and are labelled that way. Turn it off with `PRISM_METRICS=0`. |

The main agent works alone by default. Read-only helper agents (`[WATCHDOG]`, `[PRISM-LOOP]`) run only when you ask for them. See [the workflow guide](docs/PROTOCOL.md).

Project knowledge lives in three small files: `.agents/founder_dna.md` for your preferences, `AGENTS.md` for technical rules, and `.blackbox/BATON.md` for notes between sessions.

## How far you can trust it

- **Tested on cheating:** `tests/test_false_greens.py` holds changes that must never pass and ordinary changes that must stay green.
- **Its tests are tested too:** `python tests/mutation_check.py` breaks the gate, diff and router code and the wrapper's verdict logic, one spot at a time, and fails if any break goes unnoticed. It leaves out number values, output parsers, `repo_graph.py`, `bb_3d.py` and `prism_gain.py`.
- **Not proven:** that agents do better work with it. See the estimates above.
- **What it cannot see:** it understands Python and, more lightly, JavaScript and TypeScript. It misses dynamic imports, calls on objects and changes in what a function means, such as kilograms becoming grams. It does not replace your tests.
- **Not a security boundary:** the gate catches shortcuts, not sabotage. An agent with a shell can weaken an expected value, swap in a weaker test, hide a file through `.gitignore`, move the `main` branch, or edit the gate. Switched-off checks (`# prism: allow-…`) and edited rule files are printed as warnings. Read those, and run the gate in CI, from a copy the agent cannot change.

## Repository layout

```text
prism_init.py        installer
scripts/             the tools
agents/              instructions for Antigravity, Claude Code, OpenCode, Cursor and Codex
templates/           files the installer copies into a project
tests/               tests, including mutation_check.py
experiments/ab/      the test that will replace the guesses above
docs/                workflow (PROTOCOL.md) and design (THESIS.md)
examples/            demo project
```

## License & Credits

Licensed under the **[Apache License 2.0](LICENSE)** © 2026 [kalifck](https://github.com/kalifck).
Free for personal and commercial use with zero friction — derivatives must retain the attribution in [`NOTICE`](NOTICE) (and the **PromptPrism** name/brand remains protected under Section 6).
