"""Incident report. Written like an on-call handover, not a chat summary.

A tired engineer at 3am should be able to pick this up and act: what
broke, how bad, what the agent proved, what it changed, what still needs
a human. Short sentences. Concrete nouns. No filler.
"""

from __future__ import annotations

from pathlib import Path


def write_incident(run_dir: Path, data: dict) -> Path:
    lines: list[str] = []
    lines.append(f"# Incident report: {data.get('run_id', '')}")
    lines.append("")
    lines.append(f"Severity: {data.get('severity', 'unknown')}")
    lines.append(f"Outcome: {data.get('outcome', 'unknown')}")
    lines.append(f"Classification: {data.get('classification', 'unknown')}")
    lines.append("")
    lines.append("## What broke")
    lines.append(data.get("what_broke", "Not established."))
    lines.append("")
    lines.append("## Evidence")
    for item in data.get("evidence", []):
        lines.append(f"- {item}")
    if not data.get("evidence"):
        lines.append("- None recorded.")
    lines.append("")
    lines.append("## Timeline")
    for item in data.get("timeline", []):
        lines.append(f"- {item}")
    if not data.get("timeline"):
        lines.append("- No timeline entries recorded.")
    lines.append("")
    lines.append("## What the agent did")
    for item in data.get("actions", []):
        lines.append(f"- {item}")
    if not data.get("actions"):
        lines.append("- Nothing. The run stopped before taking action.")
    lines.append("")
    lines.append("## Verification")
    lines.append(data.get("verification", "Not verified."))
    lines.append("")
    lines.append("## What still needs a human")
    for item in data.get("follow_up", []):
        lines.append(f"- {item}")
    if not data.get("follow_up"):
        lines.append("- Nothing known. Review the trace if the failure returns.")
    lines.append("")
    lines.append("## Trace")
    lines.append("Full step trace: trace.jsonl in this run directory.")
    lines.append(f"Run id: {data.get('run_id', '')}")
    lines.append("")
    target = Path(run_dir) / "incident.md"
    target.write_text("\n".join(lines), encoding="utf-8")
    return target
