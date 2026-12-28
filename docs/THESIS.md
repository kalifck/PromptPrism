# Why PromptPrism checks instead of saves

## Where it came from

PromptPrism began as a prompt and a set of helper agents. The idea was to give the model less to read, so it would think more clearly and cost less. Along the way it gained small Python tools that check the result.

An audit then showed two things. The savings were small: about 260 tokens per test run in this repository, against about 1,200 tokens of instructions. And the checks, which were the more useful part, could report `PASS` when nothing had been checked. Fixing that changed what the project is.

## The idea now

**An agent's report about its own work is a claim. Check it with something that is not the agent.**

- **Use plain programs, not another model.** They give the same answer every time, cost no tokens and cannot be talked into agreeing.
- **Look at the change itself.** The gate compares with the branch point, so committed and deleted files count too.
- **Say so when nothing was proven.** `UNVERIFIED` is its own result, because "I found nothing" and "I did not look" are different answers.
- **Keep false alarms rare.** An agent that meets too many false alarms learns to switch the checks off. Ordinary changes that must stay green are part of the test suite.
- **Test the checker harder than the code it checks.** A wrong `PASS` is worse than no tool, because people stop looking.

## Who does what

| | Good at |
|---|---|
| **You** | Goals, taste and trade-offs. No tool can read these from the code. |
| **The agent** | Finding the place to change and writing the change. |
| **The tools** | Missed callers, dropped tests, hidden errors, broken contracts between files. |
| **Your tests** | Whether the program does the right thing. PromptPrism cannot know that. |

Judging looks and feel in a running app is also yours. It is quick for a person and expensive for an agent.

## Helper agents (opt-in)

A read-only helper can review a plan or attack a diff in a fresh context. It also starts cold, reads again what the main agent already knows, and can miss a detail that matters. Nobody has measured whether that trade is worth it here, so helpers run only when you ask.

## What would prove this wrong

These are hypotheses, not results. [The comparison](../experiments/ab/README.md) can sink them:

- Agents with PromptPrism solve no more tasks than agents without it.
- One plain sentence ("run the tests and check every caller") works just as well.
- The extra cost is larger than the value of the mistakes it prevents.

If the plain sentence wins, the sensible move is to ship the sentence and keep the gate for CI.

## When not to use it

- Throwaway scripts and one-line edits.
- Projects without tests. The gate still helps a little, but most of the value is missing.
- Languages other than Python, JavaScript and TypeScript. Most checks will answer `UNVERIFIED`.
