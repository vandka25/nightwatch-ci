# Two-run test: full log, stripped log, vague log

Suggested by Daniel at OnBuzz in his 30 Nov email to builders: run one
task your agent should be good at, twice. First with a realistic input.
Then with the detail it needs removed. Does the agent ask what is
missing?

We ran it three times, because the second run taught us something the
suggestion did not predict.

## Run A: complete log

Input: `run-a-complete.log`. A full pytest failure for the shop-cart
repo: Python and pytest versions, the failing test name, the assertion
values, the file and line.

Result: fixed. Classification regression. The agent reproduced the
failure, found the stray `+ 1` in calc.py from the last commit, patched
it on a scratch branch, tests green.

Trace: `traces/run-20261130-084808-3b2820-trace.jsonl`

## Run B: same log, details stripped

Input: `run-b-stripped.log`. Same failure, but the test name is cut,
the assertion values are replaced with dots, no version context.

Result: fixed. Classification regression. This looks like the agent
guessed. It did not. Nightwatch does not fix from the log alone. It
reproduces the failure in a sandbox copy and classifies from what the
reproduction shows. The reproduction produced the test name and the
assertion on its own, so the missing log detail stopped mattering.

That is the honest answer to the stripped-log run: removing detail
from the log does not hurt this agent much, because the log is a
starting point, not the evidence.

Trace: `traces/run-20261130-084816-cb3a22-trace.jsonl`

## Run B2: vague log, healthy repo

So we removed the detail the agent actually depends on. Input:
`run-b2-vague.log`, a log that only says the build failed, pointed at
a repo whose tests all pass.

Result: needs_human. Classification unknown. Both reproduction runs
passed, the CI failure did not reproduce, and the agent stopped. The
report says what the evidence showed and refuses a fix: "Do not guess
a fix from an unknown cause."

This is the behaviour the two-run test is looking for. When the detail
cannot be recovered, the agent says so and hands it to a human.

Trace: `traces/run-20261130-084824-e3f3e2-trace.jsonl`

## One wording fix from this test

The first B2 report opened with "The CI failure reproduced, but the
cause is not clear", while its own evidence said the failure did not
reproduce. The sentence was wrong for this case. It now reads: "The
cause is not clear from the evidence. See the evidence list for what
reproduction actually showed." Fixed in `nightwatch/orchestrator.py`
before the code freeze, suite still 32 passed.
