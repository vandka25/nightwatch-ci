# Incident report: run-demo-kill-182138

Severity: medium
Outcome: cancelled_by_kill_switch
Classification: none

## What broke
Kill switch fired. The run stopped mid-step.

## Evidence
- STOP file created in the run directory; in-flight tool call cancelled.

## Timeline
-    0.00s [INTAKE] run_started
-    0.00s [INTAKE] log_read
-    0.01s [REPRODUCE] sandbox_ready
-    0.04s [REPRODUCE] tool_call (run)
-    4.22s [REPRODUCE] tool_call (run)
-    6.83s [REPRODUCE] tool_call (run)
-    8.58s [REPRODUCE] tool_call (run)
-    8.58s [REPORT] report_written

## What the agent did
- Created scratch branch nightwatch/fix-run-demo-kill-182138 in the sandbox copy.
- Cancelled the running tool call (process group killed) and stopped the queue.

## Verification
Not verified.

## What still needs a human
- Check the trace to see how far the run got before the stop.

## Trace
Full step trace: trace.jsonl in this run directory.
Run id: run-demo-kill-182138
