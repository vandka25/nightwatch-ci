"""Cancellable command runner.

Every command runs in its own process group, so the kill switch can take
down the whole tree, not just the parent. No shell. argv lists only.
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass

from .killswitch import KillSwitch
from .policy import PolicyViolation, check_command


@dataclass
class RunResult:
    argv: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False
    duration: float = 0.0


class Runner:
    def __init__(self, kill_switch: KillSwitch, sandbox, run_dir, tracer=None):
        self.kill_switch = kill_switch
        self.sandbox = sandbox
        self.run_dir = run_dir
        self.tracer = tracer

    def run(self, argv: list[str], cwd, timeout: float = 120, step: str = "RUN") -> RunResult:
        check_command(argv, self.sandbox, self.run_dir)
        started = time.monotonic()
        try:
            proc = subprocess.Popen(
                argv,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            # The command could not start at all (missing interpreter,
            # broken venv). That is a failed tool call, not a crash.
            # The caller decides the outcome from the return code.
            result = RunResult(
                argv=list(argv),
                returncode=None,
                stdout="",
                stderr=f"could not start command: {exc}",
                timed_out=False,
                cancelled=False,
                duration=round(time.monotonic() - started, 2),
            )
            if self.tracer is not None:
                self.tracer.event(step, "tool_call", {
                    "tool": "run",
                    "argv": argv,
                    "returncode": None,
                    "timed_out": False,
                    "cancelled": False,
                    "duration_seconds": result.duration,
                    "stdout_tail": "",
                    "stderr_tail": result.stderr[-2000:],
                }, tool="run")
            return result
        self.kill_switch.register_process(proc.pid)
        timed_out = False
        cancelled = False
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            self.kill_switch.kill_group(proc.pid)
            stdout, stderr = proc.communicate()
        finally:
            self.kill_switch.clear_process()
        if self.kill_switch.check() and proc.returncode != 0:
            cancelled = True
        result = RunResult(
            argv=list(argv),
            returncode=proc.returncode,
            stdout=stdout or "",
            stderr=stderr or "",
            timed_out=timed_out,
            cancelled=cancelled,
            duration=round(time.monotonic() - started, 2),
        )
        if self.tracer is not None:
            self.tracer.event(step, "tool_call", {
                "tool": "run",
                "argv": argv,
                "returncode": result.returncode,
                "timed_out": timed_out,
                "cancelled": cancelled,
                "duration_seconds": result.duration,
                "stdout_tail": result.stdout[-2000:],
                "stderr_tail": result.stderr[-2000:],
            }, tool="run")
        return result
