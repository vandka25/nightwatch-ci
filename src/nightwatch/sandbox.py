"""Sandbox. The source repo is never written to.

A run copies the repo into its own directory, creates a scratch branch
there, and does all work inside the copy. The original stays read-only
by design: no tool in this agent can write outside the run directory.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def prepare(source_repo: Path, run_dir: Path) -> Path:
    sandbox = run_dir / "sandbox"
    if sandbox.exists():
        shutil.rmtree(sandbox)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".venv", ".pytest_cache")
    shutil.copytree(source_repo, sandbox, ignore=ignore)
    return sandbox


def make_venv(sandbox: Path, python: str = sys.executable) -> Path:
    venv_dir = sandbox / ".venv"
    if venv_dir.exists():
        return venv_dir
    import subprocess

    proc = subprocess.run(
        [python, "-m", "venv", str(venv_dir)],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"venv creation failed: {proc.stderr[-500:]}")
    return venv_dir


def venv_python(venv_dir: Path) -> Path:
    candidate = venv_dir / "bin" / "python"
    if candidate.exists():
        return candidate
    return venv_dir / "Scripts" / "python.exe"


def venv_pip(venv_dir: Path) -> Path:
    candidate = venv_dir / "bin" / "pip"
    if candidate.exists():
        return candidate
    return venv_dir / "Scripts" / "pip.exe"
