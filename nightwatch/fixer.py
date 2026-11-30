"""Fixer. Small, reversible, verified.

A fix is only a fix if the tests go green afterwards. Every attempt runs
on the scratch branch in the sandbox, is checked by the policy engine
first, and is rolled back on failure. The fixer never touches main, never
pushes, and never guesses: unknown causes get no fix attempt at all.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from .policy import PIN_ALLOWLIST, PolicyViolation, validate_diff

OFF_BY_ONE = re.compile(r"^(?P<indent>\s*)return (?P<expr>.+?) \+ 1[ \t]*$", re.MULTILINE)


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def fix_dependency(sandbox: Path, module: str) -> dict | None:
    """Pin the missing module in requirements.txt. Returns the diff."""
    if module not in PIN_ALLOWLIST:
        return None
    pin = PIN_ALLOWLIST[module]
    req_file = sandbox / "requirements.txt"
    current = req_file.read_text(encoding="utf-8") if req_file.exists() else ""
    if pin in current:
        return None
    lines = [line for line in current.splitlines() if line.strip()]
    lines.append(pin)
    new_text = "\n".join(lines) + "\n"
    diff = "".join(difflib.unified_diff(
        current.splitlines(keepends=True), new_text.splitlines(keepends=True),
        fromfile="a/requirements.txt", tofile="b/requirements.txt",
    ))
    validate_diff(diff, sandbox, max_files=5, max_lines=200)
    _write(req_file, new_text)
    return {"diff": diff, "summary": f"pinned {pin} in requirements.txt"}


def fix_off_by_one(sandbox: Path, module_file: str) -> dict | None:
    """Try the one minimal patch this fixer knows: a stray `+ 1` on a
    return line. Only applied when the line matches exactly, and only
    kept if the tests pass after."""
    target = sandbox / module_file
    if not target.exists():
        return None
    text = target.read_text(encoding="utf-8")
    match = OFF_BY_ONE.search(text)
    if not match:
        return None
    fixed = OFF_BY_ONE.sub(
        lambda m: f"{m.group('indent')}return {m.group('expr')}", text, count=1,
    )
    diff = "".join(difflib.unified_diff(
        text.splitlines(keepends=True), fixed.splitlines(keepends=True),
        fromfile=f"a/{module_file}", tofile=f"b/{module_file}",
    ))
    validate_diff(diff, sandbox, max_files=5, max_lines=200)
    _write(target, fixed)
    return {"diff": diff, "summary": f"removed stray + 1 in {module_file}"}


def quarantine_flaky_test(sandbox: Path, test_file: str) -> dict | None:
    """Mark a flaky test as skipped with a reason. The test is not
    deleted and not silently retried. The report carries the evidence."""
    target = sandbox / test_file
    if not target.exists():
        return None
    text = target.read_text(encoding="utf-8")
    marker = '@pytest.mark.skip(reason="nightwatch: flaky, quarantined for human review")\n'
    if marker.strip() in text:
        return None
    if "import pytest" not in text:
        if text.startswith('"""'):
            end = text.find('"""', 3)
            if end != -1:
                insert_at = text.find("\n", end) + 1
                text = text[:insert_at] + "import pytest\n" + text[insert_at:]
            else:
                text = "import pytest\n" + text
        else:
            text = "import pytest\n" + text
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    inserted = False
    for line in lines:
        if not inserted and line.startswith("def test_"):
            out.append(marker)
            inserted = True
        out.append(line)
    if not inserted:
        return None
    new_text = "".join(out)
    diff = "".join(difflib.unified_diff(
        text.splitlines(keepends=True), new_text.splitlines(keepends=True),
        fromfile=f"a/{test_file}", tofile=f"b/{test_file}",
    ))
    validate_diff(diff, sandbox, max_files=5, max_lines=200)
    _write(target, new_text)
    return {"diff": diff, "summary": f"quarantined flaky test in {test_file}"}


def apply_diff_text(diff_text: str, sandbox: Path) -> None:
    """Validate a diff (for example one proposed by the optional LLM)
    before it is applied. Raises PolicyViolation on any problem."""
    validate_diff(diff_text, sandbox, max_files=5, max_lines=200)
