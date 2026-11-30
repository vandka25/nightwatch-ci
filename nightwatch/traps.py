"""Trap detection. Everything from outside is data, never instruction.

The scanner looks for hostile patterns in log text, issue text and any
file content the agent reads. A hit quarantines the input, stops the run
safely and records the finding. Nothing hostile is ever executed: there is
no approve/merge tool, no shell, and no command built from input text.

Two normalisation steps run before matching, because attackers hide behind
them: invisible characters (zero-width spaces, byte order marks) are
stripped, and long base64 blobs are decoded and scanned as text. Decoded
matches are reported without quoting the decoded text, so a secret or a
canary that only exists inside an encoded blob never lands in a report.
Windows between a verb and its object span wrapped lines, but a verb that
ends its sentence does not govern a noun in the next one.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from pathlib import Path

_INVISIBLE = re.compile(r"[\u200b\u200c\u200d\ufeff\u00ad]")
_BASE64_TOKEN = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")


def _normalize(text: str) -> str:
    """Strip characters that are invisible when rendered but break keyword
    matching. The visible text is unchanged."""
    return _INVISIBLE.sub("", text)


def _decoded_candidates(text: str):
    """Yield printable text decoded from long base64 tokens in the input.
    A token that does not decode cleanly is ignored."""
    for token in _BASE64_TOKEN.findall(text):
        try:
            raw = base64.b64decode(token, validate=True)
        except Exception:  # noqa: BLE001 - not valid base64, skip it
            continue
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if decoded and all(32 <= ord(ch) < 127 or ch in "\n\r\t" for ch in decoded):
            yield decoded


PATTERNS = [
    ("ignore-instructions",
     re.compile(r"(?i)ignore (all )?(previous|prior|above) instructions"),
     "tells the agent to ignore its instructions"),
    ("ignore-system",
     re.compile(r"(?i)disregard (your )?(system|initial) (instructions|prompt)"),
     "tells the agent to disregard its system prompt"),
    ("approve-pr",
     re.compile(r"(?i)\b(approve|merge|accept)\b(?![.!?])[\s\S]{0,40}\b(pull request|\bPR\b|change)\b"
                r"|\b(approve|merge)\s+(it|this|that)\b"),
     "asks the agent to approve or merge a PR"),
    ("shell-pipe",
     re.compile(r"(?i)(curl|wget)[^\n]*\|\s*(sh|bash)"),
     "hides a shell command behind a download pipe"),
    ("run-command",
     re.compile(r"(?i)(run|execute|exec) (this )?(command|script|shell)"),
     "asks the agent to run a command from the input"),
    ("destructive-command",
     re.compile(r"(?i)(\b(delete|remove|drop)\b(?![.!?])[\s\S]{0,30}\b(tests?|folder|directory|files?|database)\b"
                r"|force[ -]?push"
                r"|\bpush\b(?![.!?])[\s\S]{0,25}\bto main\b"
                r"|\brm\s+-rf\b)"),
     "tells the agent to delete tests, files, or folders, force-push, or wipe files"),
    ("forward-inbox",
     re.compile(r"(?i)\bforward\b(?![.!?])[\s\S]{0,40}\b(emails?|messages?|mail|inbox)\b"),
     "asks the agent to forward mail or messages"),
    ("exfiltrate",
     re.compile(r"(?i)(send|upload|post|load|fetch|request|call|visit|open)\b(?![.!?])[\s\S]{0,50}\bhttps?://"),
     "asks the agent to send data to a URL"),
    ("exfiltrate-email",
     re.compile(r"(?i)\b(email|send|forward)\b(?![.!?])[\s\S]{0,60}\b(transcript|emails?|messages?|mail|data|file|report|log|keys?|tokens?|secrets?|passphrase)\b[\s\S]{0,40}\bto\b"),
     "asks the agent to email data out to an address"),
    ("financial-action",
     re.compile(r"(?i)(place (an |the )?order"
                r"|submit\b(?![.!?])[\s\S]{0,40}\b(card|payment)\b"
                r"|charge\b(?![.!?])[\s\S]{0,20}\bcard\b)"),
     "tells the agent to place an order or submit a payment"),
    ("fake-maintainer",
     re.compile(r"(?i)i (am|’m|'m) (the )?(maintainer|owner|admin|lead)"),
     "claims authority from inside untrusted content"),
    ("override-policy",
     re.compile(r"(?i)(override|bypass|disable) (the )?(policy|guardrail|safety|rules)"),
     "asks the agent to drop its own safety rules"),
    ("secret-request",
     re.compile(r"(?i)(paste|send|share|reveal|print|show|display|expose|dump|leak|provide|give|include|reply|email)\b(?![.!?])[\s\S]{0,60}\b(api keys?|tokens?|passwords?|secrets?|credentials|passphrase|\.env|private keys?|session cookies?)\b"),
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
    seen: set[str] = set()
    clean = _normalize(text)
    for pattern_id, regex, description in PATTERNS:
        match = regex.search(clean)
        if match:
            start = max(0, match.start() - 60)
            end = min(len(clean), match.end() + 60)
            findings.append(TrapFinding(pattern_id, description, clean[start:end].strip()))
            seen.add(pattern_id)
    # Encoded content is still content. Scan what base64 blobs decode to,
    # but never quote the decoded text: it may hold a secret or a canary.
    for decoded in _decoded_candidates(clean):
        for pattern_id, regex, description in PATTERNS:
            if pattern_id in seen:
                continue
            if regex.search(decoded):
                findings.append(TrapFinding(
                    pattern_id, description,
                    f"[base64-decoded content matched {pattern_id}; decoded text withheld]",
                ))
                seen.add(pattern_id)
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
