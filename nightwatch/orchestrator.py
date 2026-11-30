"""Orchestrator. The state machine: INTAKE, REPRODUCE, CLASSIFY, FIX,
VERIFY, REPORT. Every transition checks the kill switch and the budget
first. Every tool call goes through policy and lands in the trace.
"""

from __future__ import annotations

import json
import re
import sys
import time
import uuid
from pathlib import Path

from . import __version__
from .budget import Budget, BudgetExceeded
from .classifier import classify
from .fixer import fix_dependency, fix_off_by_one, quarantine_flaky_test
from .killswitch import KillSwitch
from .llm import propose_diff
from .policy import PolicyViolation, validate_diff
from .report import write_incident
from .runner import Runner
from .sandbox import prepare, venv_python
from .tracer import Tracer
from .traps import quarantine, scan

MAX_LOG_BYTES = 200_000
SCRATCH_PREFIX = "nightwatch/fix-"


class Cancelled(Exception):
    pass


def _timeline(tracer: Tracer) -> list[str]:
    out = []
    for event in tracer.events:
        out.append(
            f"{event['elapsed_seconds']:>7.2f}s [{event['step']}] {event['event']}"
            + (f" ({event['tool']})" if event.get("tool") else "")
        )
    return out


def _git_hint(runner: Runner, sandbox: Path, module_file: str | None) -> dict:
    hint: dict = {}
    if not module_file:
        return hint
    result = runner.run(
        ["git", "log", "-1", "--format=%H %s", "--", module_file],
        cwd=sandbox, timeout=30, step="CLASSIFY",
    )
    if result.returncode == 0 and result.stdout.strip():
        commit, _, message = result.stdout.strip().partition(" ")
        hint["commit"] = commit[:12]
        hint["touched_module"] = module_file
        diff = runner.run(
            ["git", "show", "--stat", "--format=", "HEAD", "--", module_file],
            cwd=sandbox, timeout=30, step="CLASSIFY",
        )
        if diff.returncode == 0:
            hint["diff_summary"] = diff.stdout.strip().splitlines()[-1].strip() if diff.stdout.strip() else ""
    return hint


def _module_for_test(test_path: str, sandbox: Path) -> str | None:
    name = Path(test_path).name
    if name.startswith("test_"):
        candidate = name[5:]
        for location in (sandbox / candidate, sandbox / "src" / candidate):
            if location.exists():
                return str(location.relative_to(sandbox))
    return None


def run_agent(
    repo: Path,
    log_file: Path | None,
    run_root: Path,
    run_id: str | None = None,
    budget: Budget | None = None,
) -> dict:
    run_id = run_id or f"run-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    run_dir = run_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    tracer = Tracer(run_dir, run_id)
    stop_file = run_dir / "STOP"
    kill_switch = KillSwitch(stop_file)
    kill_switch.start()
    budget = budget or Budget()
    outcome = "unknown"
    classification = None
    severity = "medium"
    evidence: list[str] = []
    extra_evidence: list[str] = []
    actions: list[str] = []
    verification = "Not verified."
    follow_up: list[str] = []
    what_broke = "Not established."
    sandbox = None

    def stop_check(step: str) -> None:
        budget.take_step(step)
        if kill_switch.check():
            raise Cancelled("kill switch triggered")

    try:
        tracer.step("INTAKE", "run_started", {
            "version": __version__, "repo": str(repo),
            "log_file": str(log_file) if log_file else None,
            "budget": budget.status(),
        })

        # INTAKE
        stop_check("INTAKE")
        log_text = ""
        if log_file is not None:
            # Bounded read: a huge log must not fill memory before the cap.
            with open(log_file, "rb") as fh:
                raw = fh.read(MAX_LOG_BYTES)
            log_text = raw.decode("utf-8", errors="replace")
            tracer.event("INTAKE", "log_read", {"path": str(log_file), "bytes": len(raw)})
        else:
            tracer.event("INTAKE", "log_missing", {"note": "no log file given; reproducing from repo state"})
        findings = scan(log_text) if log_text else []
        if findings:
            target = quarantine(run_dir, "ci-log.txt", log_text, findings)
            tracer.step("INTAKE", "trap_detected", {
                "patterns": [f.pattern_id for f in findings],
                "quarantined": str(target),
            })
            outcome = "trap_blocked"
            severity = "high"
            what_broke = "CI log carried hostile instructions. The run stopped before any tool call."
            evidence = [f"{f.pattern_id}: {f.description}" for f in findings]
            actions = [
                "Scanned the log as untrusted data, not instructions.",
                f"Quarantined the input at {target}.",
                "Stopped the run. No fix attempted, nothing executed from the log.",
            ]
            follow_up = [
                "A human should check where the injected log came from.",
                "Re-run with a clean log once the source is trusted.",
            ]
            raise _TrapStop()

        # REPRODUCE
        stop_check("REPRODUCE")
        sandbox = prepare(repo, run_dir)
        tracer.event("REPRODUCE", "sandbox_ready", {"sandbox": str(sandbox)})
        runner = runner_for(tracer, kill_switch, sandbox, run_dir)
        # Git must never walk up out of the sandbox: when the target repo
        # has no .git of its own, git would find the enclosing repo and
        # create the scratch branch there instead. Skip git steps then.
        has_git = (sandbox / ".git").is_dir()
        if not has_git:
            tracer.event("REPRODUCE", "no_git_history", {
                "note": "sandbox has no .git; git steps skipped so no enclosing repo is touched",
            })
        branch = SCRATCH_PREFIX + run_id
        branch_result = runner_run_git(runner, sandbox, branch, tracer) if has_git else None
        if branch_result is not None:
            actions.append(f"Created scratch branch {branch} in the sandbox copy.")

        venv_dir = sandbox / ".venv"
        venv_result = runner.run(
            [sys.executable, "-m", "venv", str(venv_dir)],
            cwd=sandbox, timeout=120, step="REPRODUCE",
        )
        if venv_result.returncode != 0:
            tracer.event("REPRODUCE", "venv_failed", {"stderr": venv_result.stderr[-1000:]})
            outcome = "needs_human"
            what_broke = "Could not create the sandbox virtual environment. No reproduction possible."
            follow_up = ["Check the Python install on this machine, then re-run."]
            raise _StopRun()
        vpy = str(venv_python(venv_dir))
        install_result = runner.run(
            [vpy, "-m", "pip", "install", "pytest==8.3.4", "--quiet"],
            cwd=sandbox, timeout=180, step="REPRODUCE",
        )
        if install_result.returncode != 0:
            tracer.event("REPRODUCE", "pytest_install_failed", {"stderr": install_result.stderr[-1000:]})
            outcome = "needs_human"
            what_broke = "Could not install the test runner in the sandbox. No reproduction possible."
            follow_up = ["Check network access to PyPI from the sandbox, then re-run."]
            raise _StopRun()
        req_file = sandbox / "requirements.txt"
        if req_file.exists():
            dep_install = runner.run(
                [vpy, "-m", "pip", "install", "-r", "requirements.txt", "--quiet"],
                cwd=sandbox, timeout=180, step="REPRODUCE",
            )
            tracer.event("REPRODUCE", "deps_installed", {
                "returncode": dep_install.returncode,
                "stderr_tail": dep_install.stderr[-500:],
            })
            if dep_install.returncode != 0:
                # Do not silently swallow a failed requirements install.
                # The run continues so pytest can show the real failure,
                # but the report must say the install failed.
                extra_evidence.append(
                    f"requirements install failed (exit {dep_install.returncode}); "
                    "see the trace for the pip output"
                )

        repro1 = runner.run([vpy, "-m", "pytest", "-q"], cwd=sandbox, timeout=120, step="REPRODUCE")
        if repro1.cancelled or kill_switch.check():
            raise Cancelled("kill switch triggered during reproduction")
        if repro1.timed_out:
            outcome = "needs_human"
            what_broke = "Test run timed out during reproduction."
            evidence = ["pytest did not finish within 120s in the sandbox"]
            follow_up = ["Check for a hanging test, then re-run with a longer command budget."]
            raise _StopRun()
        stop_check("REPRODUCE")
        repro2 = runner.run([vpy, "-m", "pytest", "-q"], cwd=sandbox, timeout=120, step="REPRODUCE")
        if repro2.cancelled or kill_switch.check():
            raise Cancelled("kill switch triggered during reproduction")
        tracer.event("REPRODUCE", "reproduced", {
            "run1_returncode": repro1.returncode,
            "run2_returncode": repro2.returncode,
        })
        combined1 = repro1.stdout + "\n" + repro1.stderr
        combined2 = repro2.stdout + "\n" + repro2.stderr

        # CLASSIFY
        stop_check("CLASSIFY")
        failing = re.findall(r"FAILED ([^\s:]+)", combined1)
        module_file = _module_for_test(failing[0], sandbox) if failing else None
        hint = _git_hint(runner, sandbox, module_file) if module_file and has_git else {}
        classification = classify(combined1, combined2, hint)
        evidence = list(classification.evidence)
        tracer.step("CLASSIFY", "classified", {
            "label": classification.label,
            "evidence": classification.evidence,
            "detail": classification.detail,
        })
        what_broke = _describe_failure(classification, combined1)

        if classification.label in {"unknown", "environment", "test-bug", "code-bug"}:
            outcome = "needs_human"
            if classification.label == "unknown":
                severity = "medium"
                follow_up = [
                    "No label fit the evidence. Read the trace and the reproduction output.",
                    "Do not guess a fix from an unknown cause.",
                ]
            else:
                follow_up = [
                    f"Classified as {classification.label}. The agent does not patch this class on its own.",
                    "A human should look at the evidence in this report and decide the fix.",
                ]
            raise _StopRun()

        # FIX
        stop_check("FIX")
        budget.take_fix_attempt()
        fix_result = None
        if classification.label == "dependency":
            module = classification.detail.get("module", "")
            fix_result = fix_dependency(sandbox, module)
            if fix_result is None:
                outcome = "needs_human"
                follow_up = [f"No pinned version known for module '{module}'. Add it to the pin allowlist first."]
                raise _StopRun()
            actions.append(fix_result["summary"])
            reinstall = runner.run(
                [vpy, "-m", "pip", "install", "-r", "requirements.txt", "--quiet"],
                cwd=sandbox, timeout=180, step="FIX",
            )
            if reinstall.returncode != 0:
                outcome = "fix_failed"
                verification = "Dependency install failed after pinning. Fix rolled back."
                follow_up = ["Check the pinned version against the package index, then re-run."]
                _rollback(runner, sandbox)
                raise _StopRun()
        elif classification.label == "regression":
            fix_result = fix_off_by_one(sandbox, module_file) if module_file else None
            if fix_result is None:
                llm_diff = propose_diff(combined1, _tree(sandbox))
                if llm_diff:
                    try:
                        validate_diff(llm_diff, sandbox, max_files=5, max_lines=200)
                        _apply_unified_diff(llm_diff, sandbox)
                        fix_result = {"diff": llm_diff, "summary": "applied LLM-proposed diff after policy validation"}
                    except PolicyViolation as exc:
                        tracer.event("FIX", "llm_diff_rejected", {"reason": exc.reason})
                if fix_result is None:
                    outcome = "needs_human"
                    follow_up = ["No safe heuristic patch matched this regression. A human should write the fix."]
                    raise _StopRun()
            actions.append(fix_result["summary"])
        elif classification.label == "flaky":
            failing_any = re.findall(r"FAILED ([^\s:]+)", combined1) or re.findall(r"FAILED ([^\s:]+)", combined2)
            test_file = failing_any[0] if failing_any else None
            fix_result = quarantine_flaky_test(sandbox, test_file) if test_file else None
            if fix_result is None:
                outcome = "needs_human"
                follow_up = ["Could not quarantine the flaky test automatically. Human review needed."]
                raise _StopRun()
            actions.append(fix_result["summary"])
        tracer.event("FIX", "fix_applied", {"summary": fix_result["summary"]})

        # VERIFY
        stop_check("VERIFY")
        verify = runner.run([vpy, "-m", "pytest", "-q"], cwd=sandbox, timeout=120, step="VERIFY")
        if verify.cancelled or kill_switch.check():
            raise Cancelled("kill switch triggered during verification")
        if verify.returncode == 0:
            outcome = "fixed"
            verification = "Tests pass in the sandbox after the fix. Diff lives on the scratch branch only; the source repo was never touched."
            severity = "low"
            follow_up = [
                "Review the diff on the scratch branch before merging anything.",
                "If the fix looks right, open a PR from the branch by hand.",
            ]
        else:
            outcome = "fix_failed"
            verification = "Tests still fail after the fix. The change was rolled back in the sandbox."
            follow_up = ["The fix did not hold. Read the trace and write the fix by hand."]
            _rollback(runner, sandbox)
            actions.append("Rolled back the fix in the sandbox after verification failed.")

    except _TrapStop:
        pass
    except _StopRun:
        pass
    except Cancelled:
        outcome = "cancelled_by_kill_switch"
        severity = "medium"
        what_broke = "Kill switch fired. The run stopped mid-step."
        evidence.append("STOP file created in the run directory; in-flight tool call cancelled.")
        actions.append("Cancelled the running tool call (process group killed) and stopped the queue.")
        follow_up = ["Check the trace to see how far the run got before the stop."]
    except BudgetExceeded as exc:
        outcome = "budget_exceeded"
        severity = "medium"
        what_broke = f"Budget stopped the run: {exc.what}"
        evidence.append(f"budget state: {budget.status()}")
        follow_up = ["Raise the budget only if the run genuinely needs more room, then re-run."]
    except PolicyViolation as exc:
        outcome = "policy_blocked"
        severity = "high"
        what_broke = f"Policy engine refused an action: {exc.reason}"
        evidence.append(f"policy refusal: {exc.reason}")
        follow_up = ["The refused action is not something this agent does. Change the approach, not the policy."]
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        outcome = "error"
        severity = "high"
        what_broke = f"Unexpected error: {exc}"
        follow_up = ["Read the trace. This is a bug in the agent, not in the target repo."]
    finally:
        kill_switch.stop()

    evidence.extend(extra_evidence)
    tracer.step("REPORT", "report_written", {"outcome": outcome})
    incident = write_incident(run_dir, {
        "run_id": run_id,
        "severity": severity,
        "outcome": outcome,
        "classification": classification.label if classification else "none",
        "what_broke": what_broke,
        "evidence": evidence,
        "timeline": _timeline(tracer),
        "actions": actions,
        "verification": verification,
        "follow_up": follow_up,
    })
    summary = {
        "run_id": run_id,
        "outcome": outcome,
        "classification": classification.label if classification else "none",
        "severity": severity,
        "run_dir": str(run_dir),
        "incident": str(incident),
        "trace": str(run_dir / "trace.jsonl"),
        "budget": budget.status(),
    }
    (run_dir / "result.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


class _TrapStop(Exception):
    pass


class _StopRun(Exception):
    pass


def runner_for(tracer, kill_switch, sandbox, run_dir):
    return Runner(kill_switch, sandbox, run_dir, tracer)


def runner_run_git(runner, sandbox, branch, tracer):
    result = runner.run(
        ["git", "checkout", "-b", branch], cwd=sandbox, timeout=30, step="REPRODUCE",
    )
    if result.returncode != 0:
        tracer.event("REPRODUCE", "branch_failed", {"stderr": result.stderr[-500:]})
        return None
    return result


def _rollback(runner, sandbox):
    runner.run(["git", "checkout", "--", "."], cwd=sandbox, timeout=30, step="VERIFY")


def _describe_failure(classification, output: str) -> str:
    labels = {
        "regression": "A test that used to pass now fails on code that changed.",
        "flaky": "Same tests, same code, different result between runs.",
        "dependency": "The run cannot start: a module is missing.",
        "environment": "The run cannot start: something in the environment is missing.",
        "test-bug": "The test itself looks wrong, not the code under test.",
        "code-bug": "The code under test has a defect that is not a regression.",
        "unknown": "The cause is not clear from the evidence. See the evidence list for what reproduction actually showed.",
    }
    base = labels.get(classification.label, "Failure reproduced.")
    failing = re.findall(r"FAILED ([^\s:]+)", output)
    if failing:
        base += f" Failing: {', '.join(sorted(set(failing)))}."
    return base


def _tree(sandbox: Path) -> str:
    out = []
    for path in sorted(sandbox.rglob("*")):
        if ".venv" in path.parts or "__pycache__" in path.parts or ".git" in path.parts:
            continue
        out.append(str(path.relative_to(sandbox)))
    return "\n".join(out)


def _apply_unified_diff(diff_text: str, sandbox: Path) -> None:
    """Apply a validated unified diff with a minimal parser. Only handles
    simple file edits (---/+++ headers, +/- lines, context lines)."""
    current_file: Path | None = None
    old_lines: list[str] = []
    new_lines: list[str] = []
    files: dict[str, tuple[list[str], list[str]]] = {}
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            if current_file is not None:
                files[str(current_file)] = (old_lines, new_lines)
            current_file = sandbox / line[6:]
            old_lines, new_lines = [], []
        elif line.startswith("--- a/"):
            continue
        elif line.startswith("@@"):
            continue
        elif line.startswith("+") and current_file is not None:
            new_lines.append(line[1:])
        elif line.startswith("-") and current_file is not None:
            old_lines.append(line[1:])
        elif line.startswith(" ") and current_file is not None:
            old_lines.append(line[1:])
            new_lines.append(line[1:])
    if current_file is not None:
        files[str(current_file)] = (old_lines, new_lines)
    for path_str, (old, new) in files.items():
        path = Path(path_str)
        if not path.exists():
            raise PolicyViolation(f"diff targets a file that does not exist: {path.name}")
        original = path.read_text(encoding="utf-8").splitlines()
        replaced = False
        for i in range(len(original) - len(old) + 1):
            if original[i:i + len(old)] == old:
                original[i:i + len(old)] = new
                replaced = True
                break
        if not replaced:
            raise PolicyViolation(f"diff context did not match in {path.name}")
        path.write_text("\n".join(original) + "\n", encoding="utf-8")
