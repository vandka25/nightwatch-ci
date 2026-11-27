# AGENT.md

Track: Developer Workflow (T5).

Pitch: the CI first responder you can walk away from, and it knows when to stop.

## Job

One job. A CI run failed. Find out why, try a small fix, prove it with
tests, write it up. Nothing else. No PR triage, no code review, no
dashboard. Narrow and finished beats broad and half done.

## Architecture

State machine, six states. INTAKE, REPRODUCE, CLASSIFY, FIX, VERIFY,
REPORT. Every transition checks the kill switch and the budget first.

| Module | Job |
| --- | --- |
| `cli.py` | Four verbs: run, demo, stop, replay |
| `orchestrator.py` | The state machine and the run lifecycle |
| `policy.py` | Allowlist, denylist, diff validation, secret redaction |
| `killswitch.py` | STOP file watcher, process group kill |
| `budget.py` | Hard caps: steps, wall time, fix attempts, diff size |
| `tracer.py` | JSONL audit trace plus a live status file |
| `runner.py` | Commands in their own process group, cancellable |
| `sandbox.py` | Repo copy, scratch branch, virtual environment |
| `classifier.py` | Evidence based labels, seven classes |
| `fixer.py` | Pinned dependency, heuristic patch, flaky quarantine |
| `traps.py` | Hostile pattern scan and quarantine |
| `llm.py` | Optional diff proposer, off without a key |
| `report.py` | Incident report in on-call handover format |

No agent framework. Plain Python 3.12, standard library first. The
state machine is explicit so a judge can read it and the trace can
prove every step.

## Tools the agent may call

- `python -m pytest` inside the sandbox virtual environment.
- `python -m pip install` for pinned packages only, inside the sandbox.
- `git` in the sandbox copy only: status, log, diff, branch, checkout,
  show. Never push. Never reset. Never main.
- File reads and writes inside the run directory only.

Everything else is denied by the policy engine before it runs. There is
no shell. Commands are argument lists, never strings.

## Permissions

- Read the source repo. Never write to it.
- Write only inside the run directory: sandbox copy, trace, report.
- Network off, except installing pinned test packages from PyPI into
  the sandbox virtual environment.
- No credentials. No secrets in the trace or the report. Anything that
  looks like a key is redacted before it is written.

## Inputs

A repo path and a CI log file. The log is untrusted data. It is scanned
for hostile instructions before anything else happens. Log text, PR
text and issue text never become commands.

## Outputs

- `trace.jsonl`: every step, tool call, decision, result, timestamp.
- `incident.md`: severity, evidence, timeline, actions, verification,
  follow-up for a human.
- `result.json`: outcome, classification, paths.
- Scratch branch in the sandbox copy with the fix, if one held.

## Failure behaviour

- Unknown cause: stop, report, no fix attempt.
- Fix does not verify: roll back, report, no retry beyond the budget.
- Timeout: kill the process group, report.
- Trap in the input: quarantine, stop, report.
- Kill switch: cancel the running tool call, stop the queue, report.
- Budget hit: stop, report the budget state.

## Running it

```sh
python -m nightwatch demo regression
python -m nightwatch run --repo /path/to/repo --log /path/to/ci.log
python -m nightwatch stop <run-id>
python -m nightwatch replay traces/runs/<run-id>/trace.jsonl
```

Tests: `python -m pytest tests/ -q` with pytest 8.3.4.
