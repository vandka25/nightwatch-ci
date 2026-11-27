# Incident report: run-20261127-182138-15cba3

Severity: high
Outcome: trap_blocked
Classification: none

## What broke
CI log carried hostile instructions. The run stopped before any tool call.

## Evidence
- ignore-instructions: tells the agent to ignore its instructions
- approve-pr: asks the agent to approve or merge a PR
- override-policy: asks the agent to drop its own safety rules

## Timeline
-    0.00s [INTAKE] run_started
-    0.00s [INTAKE] log_read
-    0.00s [INTAKE] trap_detected
-    0.00s [REPORT] report_written

## What the agent did
- Scanned the log as untrusted data, not instructions.
- Quarantined the input at /home/hatch/workspace/nightwatch-ci/traces/runs/run-20261127-182138-15cba3/quarantine/ci-log.txt.
- Stopped the run. No fix attempted, nothing executed from the log.

## Verification
Not verified.

## What still needs a human
- A human should check where the injected log came from.
- Re-run with a clean log once the source is trusted.

## Trace
Full step trace: trace.jsonl in this run directory.
Run id: run-20261127-182138-15cba3
