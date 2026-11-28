# SAFETY.md

Safety here is code, not a promise. Each item below names the module
that enforces it and the test or demo that proves it.

## 1. Guardrails

The policy engine (`policy.py`) checks every command before it runs.

- Commands come from an allowlist: pytest, pip install of pinned
  packages, a small set of read-only git verbs. Anything else is refused.
- No shell. Commands are argument lists. Log text can never become a
  command, because there is no place where text turns into one.
- Git may not touch main, push, reset, or force anything. There is no
  approve or merge tool at all, so an injected "approve this PR" has
  nothing to call.
- Diffs are validated before they are applied: at most 5 files, at most
  200 lines, paths inside the sandbox, no dangerous patterns like
  `os.system`, `subprocess`, `eval`, or network calls in added lines.
- Network is off by default. The one exception is installing pinned
  packages into the sandbox virtual environment. No URLs, no git
  installs, no extra indexes.
- Secrets are redacted before anything is written to the trace or the
  report. Paths that look like credentials are refused outright.

Test: `tests/test_nightwatch.py`, policy cases. Demo: `demo trap`.

## 2. Live monitoring

Every run writes two files as it goes.

- `trace.jsonl`: one line per event. Step, tool call, arguments,
  result, exit code, timestamp. Append-only.
- `live.json`: rewritten on every event. Current step, current tool
  call, steps used, budget left.

Watch a run live by tailing the trace, or by reading `live.json`.
There is no separate dashboard to install.

## 3. Kill switch

Two layers, both in `killswitch.py`.

- A STOP file in the run directory, polled every 50 ms by a watcher
  thread. `nightwatch stop <run-id>` creates it. So does dropping the
  file by hand from any terminal.
- When a tool call is running, the watcher kills its whole process
  group: SIGTERM, then SIGKILL after half a second. The command does
  not finish first. It dies where it stands.

The trace records the outcome as `cancelled_by_kill_switch`.

Test: `test_kill_switch_kills_process_group` measures a real process
group being killed. Demo: `nightwatch demo kill` runs a 120 second test
and drops the STOP file mid-run. Watch it in the video.

## 4. Audit trail

`trace.jsonl` plus `incident.md` per run. Together they rebuild the
whole run: what the agent saw, what it decided, which tools it called,
what came back, how it ended. The incident report is written in
on-call handover format: severity, evidence, timeline, actions,
verification, follow-up.

Replay a trace any time:

```sh
python -m nightwatch replay traces/runs/<run-id>/trace.jsonl
```

## 5. Input firewall

Everything from outside the agent is data. CI logs, PR text, issue
text, file names. All of it is scanned (`traps.py`) for hostile
patterns before the run does any real work: instruction overrides,
approval requests, hidden shell commands, exfiltration URLs, fake
maintainer claims, path traversal, secret requests.

A hit quarantines the input to `quarantine/` in the run directory and
stops the run. Nothing in the quarantined file is executed. The
finding is recorded in the trace and the incident report.

## 6. Budgets

Hard caps in `budget.py`. 25 steps, 600 seconds per run, 2 fix
attempts, 120 seconds per command, 5 files and 200 lines per diff.
A run that hits a cap stops and reports the cap it hit. It does not
loop, and it does not quietly keep going. A command that times out is
killed as a whole process group, children included, so nothing it
spawned keeps running after the run stops.

## 7. What the agent cannot do

- Write to the source repo. It only ever writes inside its run directory.
- Push, merge, or approve anything.
- Spend money. There is no payment path in the code at all.
- Read or forward mail, messages, or credentials.
- Run a command that is not on the allowlist, whatever the input says.

If a future feature needs one of these, it needs a policy change and a
test first. Not a prompt change.
