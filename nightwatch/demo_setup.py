"""Build git history for the demo repos on first run.

The demo repos ship as plain files so the outer repo stays clean. The
first `nightwatch demo` call creates the small git history the agent
needs for its evidence (the regression scenario reads the last commit
that touched the failing module). History is built once and reused.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

GIT_USER = ["-c", "user.email=nightwatch@example.com", "-c", "user.name=Nightwatch CI"]

CALC_CLEAN = '''"""Tiny billing helper. totals a list of line amounts."""


def total(items):
    return sum(items)
'''

CALC_BUGGY = '''"""Tiny billing helper. totals a list of line amounts."""


def total(items):
    return sum(items) + 1
'''


def _git(repo: Path, *args: str) -> None:
    result = subprocess.run(
        ["git", *GIT_USER, *args], cwd=str(repo),
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr[-300:]}")


def ensure_history(demo_dir: Path, scenario: str) -> None:
    if (demo_dir / ".git").exists():
        return
    _git(demo_dir, "init", "-q", "-b", "main")
    if scenario == "regression":
        calc = demo_dir / "calc.py"
        calc.write_text(CALC_CLEAN, encoding="utf-8")
        _git(demo_dir, "add", "-A")
        _git(demo_dir, "commit", "-qm", "add billing total helper")
        calc.write_text(CALC_BUGGY, encoding="utf-8")
        _git(demo_dir, "add", "calc.py")
        _git(demo_dir, "commit", "-qm", "tune total for new pricing rules")
    else:
        _git(demo_dir, "add", "-A")
        _git(demo_dir, "commit", "-qm", "initial demo fixture")
