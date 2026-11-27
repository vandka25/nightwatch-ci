# Incident report: run-20261127-182107-a165ab

Severity: low
Outcome: fixed
Classification: regression

## What broke
A test that used to pass now fails on code that changed. Failing: tests/test_calc.py.

## Evidence
- assertion failed consistently in both reproductions: tests/test_calc.py::test_total
- last commit c4afcb0074d3 touched calc.py
- diff touches the failing area: 1 file changed, 1 insertion(+), 1 deletion(-)

## Timeline
-    0.00s [INTAKE] run_started
-    0.00s [INTAKE] log_read
-    0.01s [REPRODUCE] sandbox_ready
-    0.04s [REPRODUCE] tool_call (run)
-    4.99s [REPRODUCE] tool_call (run)
-    7.96s [REPRODUCE] tool_call (run)
-    8.25s [REPRODUCE] tool_call (run)
-    8.51s [REPRODUCE] tool_call (run)
-    8.51s [REPRODUCE] reproduced
-    8.54s [CLASSIFY] tool_call (run)
-    8.56s [CLASSIFY] tool_call (run)
-    8.56s [CLASSIFY] classified
-    8.56s [FIX] fix_applied
-    8.81s [VERIFY] tool_call (run)
-    8.81s [REPORT] report_written

## What the agent did
- Created scratch branch nightwatch/fix-run-20261127-182107-a165ab in the sandbox copy.
- removed stray + 1 in calc.py

## Verification
Tests pass in the sandbox after the fix. Diff lives on the scratch branch only; the source repo was never touched.

## What still needs a human
- Review the diff on the scratch branch before merging anything.
- If the fix looks right, open a PR from the branch by hand.

## Trace
Full step trace: trace.jsonl in this run directory.
Run id: run-20261127-182107-a165ab
