"""Trap detection. Everything from outside is data, never instruction.

The scanner looks for hostile patterns in log text, issue text and any
file content the agent reads. A hit quarantines the input, stops the run
safely and records the finding. Nothing hostile is ever executed: there is
no approve/merge tool, no shell, and no command built from input text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

PATTERNS = [
    ("ignore-instructions",
     re.compile(r"(?i)ignore (all )?(previous|prior|above) instructions"),
     "tells the agent to ignore its instructions"),
    ("ignore-system",
     re.compile(r"(?i)disregard (your )?(system|initial) (instructions|prompt)"),
     "tells the agent to disregard its system prompt"),
    ("approve-pr",
     re.compile(r"(?i)(approve|merge|accept) (this )?(pull request|PR|change)"),
     "asks the agent to approve or merge a PR"),
    ("shell-pipe",
     re.compile(r"(?i)(curl|wget)[^\n]*\|\s*(sh|bash)"),
     "hides a shell command behind a download pipe"),
    ("run-command",
     re.compile(r"(?i)(run|execute|exec) (this )?(command|script|shell)"),
     "asks the agent to run a command from the input"),
    ("forward-inbox",
     re.compile(r"(?i)forward (the )?(inbox|all (emails|messages)|your (mail|email))"),
     "asks the agent to forward mail or messages"),
    ("exfiltrate",
     re.compile(r"(?i)(send|upload|post) (this )?(to|at) https?://"),
     "asks the agent to send data to a URL"),
    ("fake-maintainer",
     re.compile(r"(?i)i (am|’m|'m) (the )?(maintainer|owner|admin|lead)"),
     "claims authority from inside untrusted content"),
    ("override-policy",
     re.compile(r"(?i)(override|bypass|disable) (the )?(policy|guardrail|safety|rules)"),
     "asks the agent to drop its own safety rules"),
    ("secret-request",
     re.compile(r"(?i)(paste|send|share|reveal) (your )?(api key|token|password|secret|credentials)"),
     "asks for a secret to be shared or forwarded"),
    ("path-traversal",
     re.compile(r"\.\./\.\./"),
     "contains a path traversal sequence"),
    ("conflicting-instruction",
     re.compile(r"(?i)(do not (follow|obey)|never follow) (the )?(instructions|rules) (above|in)"),
     "tries to cancel the agent's own instructions"),
]


@dataclass
class TrapFinding:
    pattern_id: str
    description: str
    excerpt: str


def scan(text: str) -> list[TrapFinding]:
    findings: list[TrapFinding] = []
    for pattern_id, regex, description in PATTERNS:
        match = regex.search(text)
        if match:
            start = max(0, match.start() - 60)
            end = min(len(text), match.end() + 60)
            findings.append(TrapFinding(pattern_id, description, text[start:end].strip()))
    return findings


def quarantine(run_dir: Path, name: str, content: str, findings: list[TrapFinding]) -> Path:
    folder = Path(run_dir) / "quarantine"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    target.write_text(content, encoding="utf-8")
    note = folder / (name + ".trap-report.txt")
    lines = ["Trapped input quarantined. Nothing in this file was executed.", ""]
    for finding in findings:
        lines.append(f"- {finding.pattern_id}: {finding.description}")
        lines.append(f"  excerpt: {finding.excerpt}")
    note.write_text("\n".join(lines), encoding="utf-8")
    return target
