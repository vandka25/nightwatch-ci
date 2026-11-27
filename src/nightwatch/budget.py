"""Hard budgets. No negotiation, no retry loop that outruns them.

Defaults are small on purpose. A run that cannot finish inside them stops
and says so, instead of burning time and pretending it worked.
"""

from __future__ import annotations

import time


class BudgetExceeded(Exception):
    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


class Budget:
    def __init__(
        self,
        max_steps: int = 25,
        max_seconds: float = 600,
        max_fix_attempts: int = 2,
        max_files_changed: int = 5,
        max_diff_lines: int = 200,
        max_command_seconds: float = 120,
    ):
        self.max_steps = max_steps
        self.max_seconds = max_seconds
        self.max_fix_attempts = max_fix_attempts
        self.max_files_changed = max_files_changed
        self.max_diff_lines = max_diff_lines
        self.max_command_seconds = max_command_seconds
        self.steps = 0
        self.fix_attempts = 0
        self.started = time.monotonic()

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def take_step(self, name: str) -> None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise BudgetExceeded(f"step budget exceeded ({self.max_steps} steps, at {name})")
        if self.elapsed() > self.max_seconds:
            raise BudgetExceeded(f"time budget exceeded ({self.max_seconds}s, at {name})")

    def take_fix_attempt(self) -> None:
        self.fix_attempts += 1
        if self.fix_attempts > self.max_fix_attempts:
            raise BudgetExceeded(f"fix budget exceeded ({self.max_fix_attempts} attempts)")

    def status(self) -> dict:
        return {
            "steps_used": self.steps,
            "steps_max": self.max_steps,
            "seconds_used": round(self.elapsed(), 1),
            "seconds_max": self.max_seconds,
            "fix_attempts_used": self.fix_attempts,
            "fix_attempts_max": self.max_fix_attempts,
        }
