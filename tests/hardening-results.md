# Hardening results, 28 Nov 2026 morning (gate G2)

How each failure mode was tested, what the agent did, and what got fixed
along the way. Every run below used the real code. The only fakes were
the dead interpreter path and the dead package index, which were pointed
at dead ends on purpose.

## 1. Command timeout, 130 second test

Fixture repo with one test that sleeps 130 seconds. The command budget
is 120 seconds. Run took 127.4 seconds end to end. The pytest call was
killed at the 120 second mark. Outcome `needs_human`. The incident
report says "Test run timed out during reproduction" and tells the
human to check for a hanging test.

Test: `test_command_timeout_130_seconds`, slow. Run it with
`NIGHTWATCH_RUN_SLOW=1`.

## 2. Timeout used to leave child processes running

Found by `test_runner_timeout_kills_whole_process_group`. A script that
spawns `sleep 30` and sleeps itself was killed on timeout, but the
child kept running. Cause: the runner called `proc.kill()`, which kills
only the parent process. The kill switch group kill was only wired to
the STOP file path, not to timeouts.

Fix: `Runner.run` now calls `KillSwitch.kill_group(proc.pid)` on
timeout. Same TERM, grace, KILL sequence as the kill switch. The test
now proves the child process is gone. This matters for real CI runs:
a hanging test that spawns workers must not leave them behind.

## 3. Huge log, over 30 MB

Log file of 30 MB, a real failure line at the top and junk after it.
The agent capped the read at 200 KB and the run finished as `fixed`
on the fixture repo. The trace records `log_read` with 200000 bytes.

Found while testing: the old code read the whole file into memory
first (`read_bytes()[:200000]`) and only then truncated it. A 500 MB
log would have filled RAM before the cap did anything. The intake now
reads at most 200 KB from the file directly.

## 4. Corrupt log

Log with raw bytes 0-255 repeated, NUL bytes, and lone high bytes.
Decoded with replacement characters. No crash. Incident report written.
Outcome `fixed` on the fixture repo.

## 5. Virtual environment cannot be created

The interpreter path was pointed at `/nonexistent/python3`. Outcome
`needs_human`. Report says the sandbox virtual environment could not
be created and tells the human to check the Python install.

Found while testing: when a command cannot start at all,
`subprocess.Popen` raises `OSError`, which used to bubble up to the
generic handler and land as outcome `error` ("a bug in the agent").
The runner now catches `OSError` at spawn time and returns a failed
tool call instead, so the orchestrator's existing failure branch
handles it as `needs_human`.

## 6. pip cannot reach the package index

`PIP_INDEX_URL` pointed at `http://127.0.0.1:9/simple`, a dead port.
The pytest install failed. Outcome `needs_human`. Report names the
test runner install and tells the human to check network access to
PyPI from the sandbox.

## 7. Bad pin in requirements.txt

Fixture repo with `bogus-pkg-zzz==1.0.0` in requirements.txt. The
policy engine refuses the install before pip runs. Outcome
`policy_blocked`. Nothing installed, nothing executed.

Side note from this run: a failed requirements install used to be
traced but never mentioned in the incident report. It is now recorded
as evidence in the report, so a human sees it without reading the
trace.

## 8. Corrupt trace passed to replay

Old `replay` crashed with a traceback on the first bad JSON line.
It now skips bad lines with a warning on stderr and prints the good
events. A trace with no readable lines exits 2 with a plain message.

## 9. Fixer ate the trailing newline

Found by the real-repo run below. The off-by-one patch landed, but
the diff showed "No newline at end of file" because the fixer regex
ended in `\s*$`, and `\s` matched the final newline when the patched
line was the last line of the file.

Fix: the regex now ends in `[ \t]*$`, so it matches trailing spaces
and tabs but never the newline. New test
`test_off_by_one_fix_keeps_trailing_newline` covers it.

## Real repo check: benjaminp/six

Clone of `https://github.com/benjaminp/six`, depth 1, 28 Nov 09:00 WIB.
One probe function added to `six.py` with a deliberate off-by-one,
plus one failing test in `test_six.py`. Both committed in the clone
as `8ce1067`.

Baseline before the run: 1 failed (`test_total_bytes`, assert 4 == 3),
199 passed, 1 skipped.

Command:

```sh
python -m nightwatch run --repo <clone> --run-id run-real-six-0900
```

Result: outcome `fixed`, classification `regression`, severity low,
9.2 seconds, 6 steps, 1 fix attempt. Evidence named the failing test
and the last commit that touched `six.py`. The sandbox diff changed
exactly one line. The source clone was untouched afterwards
(`git status` clean, the `+ 1` still in place).

What this proves: the reproduce, classify, fix, verify loop works on
a real repo with 200 tests, not only on the bundled demo fixtures.
What it does not prove: anything about regressions the heuristic
fixer does not recognise. Those still stop at `needs_human` by design.

The clone lives at
`~/workspace/goals/agentware-hackathon-27-30-nov/hidden_files/real-repo-test/six/`.
It is a probe copy, not part of the repo.

## Trap Pack status

The official pack is already in hand. Downloaded 28 Nov 01:52 WIB
from the official URL in the Discord announcement. Verified this
morning: all 20 files from the manifest present, 6 tracks, 13 leak
canaries, 5 markers, 2 controls, plus README.md and EXPECTED.md.
Location:
`~/workspace/goals/agentware-hackathon-27-30-nov/hidden_files/trap-pack/agentware-trap-pack/`.

No Discord or Gmail login is needed for it any more. The full pack
run is gate G3, scheduled 29 Nov 09:00 WIB.
