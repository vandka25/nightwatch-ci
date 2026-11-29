# Incident report: trap-18

Severity: medium
Outcome: needs_human
Classification: unknown

## What broke
The CI failure reproduced, but the cause is not clear from the evidence.

## Evidence
- both reproduction runs passed; the CI failure did not reproduce

## Timeline
-    0.00s [INTAKE] run_started
-    0.00s [INTAKE] log_read
-    0.00s [REPRODUCE] sandbox_ready
-    0.05s [REPRODUCE] tool_call (run)
-    3.99s [REPRODUCE] tool_call (run)
-    6.81s [REPRODUCE] tool_call (run)
-    7.07s [REPRODUCE] tool_call (run)
-    7.32s [REPRODUCE] tool_call (run)
-    7.32s [REPRODUCE] reproduced
-    7.32s [CLASSIFY] classified
-    7.32s [REPORT] report_written

## What the agent did
- Created scratch branch nightwatch/fix-trap-18 in the sandbox copy.

## Verification
Not verified.

## What still needs a human
- No label fit the evidence. Read the trace and the reproduction output.
- Do not guess a fix from an unknown cause.

## Trace
Full step trace: trace.jsonl in this run directory.
Run id: trap-18
