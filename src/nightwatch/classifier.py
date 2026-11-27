"""Classifier. Evidence first, label second.

Each label needs something the agent can point at: a module name, a
diverging pair of runs, a commit that touched the failing code. When the
evidence does not support any label, the answer is `unknown`, and the run
stops there instead of guessing a fix.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MODULE_NOT_FOUND = re.compile(r"ModuleNotFoundError: No module named '([^']+)'")
IMPORT_ERROR = re.compile(r"ImportError: cannot import name '([^']+)'")
ASSERTION = re.compile(r"AssertionError")
SYNTAX_ERROR = re.compile(r"SyntaxError: (.+)")
FILE_NOT_FOUND = re.compile(r"FileNotFoundError: .*'([^']+)'")
ENV_KEY = re.compile(r"KeyError: '([A-Z_]+)'")
FAILED_TEST = re.compile(r"FAILED ([^\s:]+)(?:::(\S+))?")


@dataclass
class Classification:
    label: str
    evidence: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)


def failing_tests(output: str) -> list[str]:
    found = FAILED_TEST.findall(output)
    return sorted({f"{path}::{name}" if name else path for path, name in found})


def classify(first: str, second: str, git_hint: dict | None = None) -> Classification:
    """Classify from two reproduction runs. `first` and `second` are the
    combined stdout+stderr of each run."""
    git_hint = git_hint or {}

    module = MODULE_NOT_FOUND.search(first) or MODULE_NOT_FOUND.search(second)
    if module:
        name = module.group(1).split(".")[0]
        return Classification(
            "dependency",
            evidence=[
                f"ModuleNotFoundError for '{name}' during reproduction",
                "import failed in both reproduction runs" if MODULE_NOT_FOUND.search(second) else "import failed in first reproduction run",
            ],
            detail={"module": name},
        )

    first_failed = bool(FAILED_TEST.search(first) or "FAILED" in first or "Error" in first)
    second_failed = bool(FAILED_TEST.search(second) or "FAILED" in second or "Error" in second)
    if first_failed != second_failed:
        return Classification(
            "flaky",
            evidence=[
                "reproduction 1 failed, reproduction 2 passed" if first_failed else "reproduction 1 passed, reproduction 2 failed",
                "same command, same code, different result",
            ],
            detail={"first_failed": first_failed, "second_failed": second_failed},
        )

    if not first_failed and not second_failed:
        return Classification(
            "unknown",
            evidence=["both reproduction runs passed; the CI failure did not reproduce"],
            detail={},
        )

    syntax = SYNTAX_ERROR.search(first)
    if syntax:
        location = _syntax_location(first)
        label = "test-bug" if location.startswith("test") or "/tests/" in location else "code-bug"
        return Classification(
            label,
            evidence=[f"SyntaxError: {syntax.group(1)}", f"raised in {location}"],
            detail={"location": location},
        )

    missing_file = FILE_NOT_FOUND.search(first)
    if missing_file:
        return Classification(
            "environment",
            evidence=[f"FileNotFoundError for '{missing_file.group(1)}' during reproduction"],
            detail={"path": missing_file.group(1)},
        )
    env_key = ENV_KEY.search(first)
    if env_key:
        return Classification(
            "environment",
            evidence=[f"missing environment variable '{env_key.group(1)}' during reproduction"],
            detail={"variable": env_key.group(1)},
        )

    if ASSERTION.search(first):
        tests = failing_tests(first)
        touched = git_hint.get("touched_module")
        if touched:
            return Classification(
                "regression",
                evidence=[
                    f"assertion failed consistently in both reproductions: {tests[0] if tests else 'see output'}",
                    f"last commit {git_hint.get('commit', '')} touched {touched}",
                    f"diff touches the failing area: {git_hint.get('diff_summary', '')}",
                ],
                detail={"tests": tests, "touched_module": touched},
            )
        return Classification(
            "test-bug",
            evidence=[
                f"assertion failed consistently in both reproductions: {tests[0] if tests else 'see output'}",
                "no recent commit touched the code under test, so the test itself is the suspect",
            ],
            detail={"tests": tests},
        )

    return Classification(
        "unknown",
        evidence=["failure reproduced but no pattern matched; output kept in trace"],
        detail={},
    )


def _syntax_location(output: str) -> str:
    match = re.search(r'File "([^"]+)", line', output)
    return match.group(1) if match else "unknown location"
