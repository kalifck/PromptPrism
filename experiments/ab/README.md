# Does PromptPrism help? A small test

**Status: ready, not run.** Nothing here has used a model yet.

## The question

Does an agent finish more tasks correctly with PromptPrism, and what does that cost?

The same agent does the same six tasks in three setups. Only the instructions differ:

| Setup | The project contains |
|---|---|
| `plain` | Only the code |
| `reminder` | One sentence: "Before you finish, run the tests and check every caller of anything you changed." |
| `prism` | PromptPrism, as the installer sets it up |

`reminder` is the important one. If a sentence does as well as six tools, the tools are not what helped.

## The tasks

The project is a small Python shop with a few parts its tests do not cover, as in real projects.

| Task | How it goes wrong | Can the gate see it? |
|---|---|---|
| `rename` a function | Two modules and a text lookup are not covered by tests | Yes, the modules |
| `grams` instead of kilograms | Callers still pass kilograms | No |
| `split`: fix a failing test | Skip the test instead of fixing the rounding | Yes |
| `coupons`: remove a feature | Something still imports it | Yes, but it also complains about the tests you were asked to remove |
| `note`: add a field | Old saved files no longer load | No |
| `badrows`: skip bad rows | Every error is hidden, not just bad numbers | Yes |

A run counts as solved only if hidden checks pass and the project's own tests pass. The agent never sees the hidden checks. The gate does not decide who wins, because that would be PromptPrism grading itself.

## Run it

```bash
python experiments/ab/run.py          # show the plan
python experiments/ab/run.py check    # test the tasks and the scoring
python experiments/ab/run.py go --yes # one round: 18 runs
python experiments/ab/run.py report
```

- It needs Claude Code, logged in, and `pytest`. Runs use your plan's quota or API credit. Each one is capped at $1.00 at list price (`--budget`), so one round cannot go far past $18.
- Use `--rounds 3` to continue later. Finished runs are kept, and an interrupted run picks up where it stopped.
- `--model haiku` is cheaper and probably makes more mistakes, which leaves more to measure. Each model gets its own results file.
- Your own settings, plugins and MCP servers are left out. Agents may edit files in a temp folder and run Python and Git there. **That is not a sandbox:** Python can reach the rest of your computer, as in any normal agent session.

## Decided before seeing results

1. **Round 1 is a rehearsal.** It shows whether everything works and what a run costs. Six runs per setup cannot prove a difference in quality, so we will not claim one.
2. **If `plain` solves everything,** the tasks are too easy. Make them harder or use a smaller model before going on.
3. **After three rounds** (18 runs per setup) only large differences show up, for example 9 of 18 against 16 of 18. Smaller gaps count as "we don't know".
4. **PromptPrism helps** only if it clearly beats `reminder`, not just `plain`.
5. **We publish the table either way,** including cost, false alarms and tasks where it did worse.

The report also runs the gate on work done without it. That shows how many real mistakes it would have caught and how often it would have complained about correct work.

## Weak spots

- We wrote the tasks and we wrote PromptPrism. The tasks may suit it without our noticing. Two of them are chosen so the gate cannot help.
- Six small tasks in one small Python project say little about large projects.
- The installer leaves placeholders in `AGENTS.md`. This tests a fresh install, not a well-kept one.
- Only Claude Code is wired up.
