# PromptPrism v2.4 workflow

## Work in one conversation

SOLO is the default at every scale. The main assistant plans, implements, verifies and reviews. Use `[SNIPER]` for a local fix, `[COOK]` for a sequence of related changes and `[REDTEAM]` for inline critique. Neither the size of the task nor a failing test changes the helper budget.

1. Ground once in applicable `AGENTS.md` constraints, relevant `.agents/founder_dna.md` preferences and the active objective in `.blackbox/BATON.md`. Respect `@HITL_OVERRIDE`. Reuse verified facts until their inputs change.
2. Locate the owner. Use `--context file::symbol` for a summary of callers, tests, contracts and numbered source. Omit the symbol for an outline. Use `--slice file::start-end` for missing lines. Python accepts qualified names. JS/TS detection is best effort. Use numbered ranges for ambiguous matches.
3. For shared interfaces, establish the contract and regression check first. Review couplings and affected consumers. Work through related changes sequentially. `--lock-check` identifies overlapping edits and never authorizes delegation.
4. Use `python scripts/bb_test.py --changed` for impacted Python tests. A chained configured command runs separately via `python scripts/bb_test.py`. Run the project gate for release, including non-Python checks. Zero selected tests gives no coverage. Use `python scripts/repo_graph.py --verify-couplings` for wire changes.
5. Inspect one failure with `python scripts/bb_test.py --show 1 --max-lines 24`. Check the scoped diff and challenge one assumption. Report any unverified behavior. Before compaction, run `/baton` with decisions, changed symbols, failed attempts and the next check. Keep transcripts out of the baton.

## Limit source output

```sh
python scripts/repo_graph.py --context src/model.py::Model.render
python scripts/repo_graph.py --slice src/model.py::20-48
python scripts/repo_graph.py --impact src/model.py --max-bytes 1400
python scripts/repo_graph.py --outline src/model.py --max-bytes 1600
```

Context defaults to 4,800 UTF-8 bytes and slices to 3,200. Override with `--max-bytes` from 512 to 65,536. If truncated, request the missing range. Counts cover tool output only.

## Optional helper

Only an explicit user request such as `[DUO]` permits one read-only helper per task. A ban on delegation takes priority. Without fresh isolated context, stay solo. Send the goal, necessary constraints, selected lines or diff and one question. Exclude full history, logs and repository dumps. Request a short finding with a location, consequence and check. No nesting, replacement, automatic retries or additional reviewers. Record one successful launch with `python scripts/prism_gain.py --record-helper` when tracking usage. Continue inline.
