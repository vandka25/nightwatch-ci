"""Append-only audit trace. Every step, tool call and decision lands here.

The trace is the receipt. A judge can rebuild the whole run from it.
Secrets are redacted before anything is written.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?([^\s'\",}]{8,})"),
    re.compile(r"(?i)(ghp|gho|github_pat)_[A-Za-z0-9_]{10,}"),
    re.compile(r"(?i)sk-[A-Za-z0-9]{10,}"),
    re.compile(r"(?i)AKIA[0-9A-Z]{16}"),
]


def redact(text: str) -> str:
    if not isinstance(text, str):
        text = str(text)
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(lambda m: m.group(0).split("=")[0].split(":")[0] + "=[REDACTED]", text)
    return text


class Tracer:
    def __init__(self, run_dir: Path, run_id: str):
        self.run_dir = run_dir
        self.run_id = run_id
        self.trace_path = run_dir / "trace.jsonl"
        self.live_path = run_dir / "live.json"
        self.started = time.monotonic()
        self.step_count = 0
        self.events: list[dict] = []

    def _write_live(self, event: dict) -> None:
        live = {
            "run_id": self.run_id,
            "elapsed_seconds": round(time.monotonic() - self.started, 2),
            "steps": self.step_count,
            "current_step": event.get("step"),
            "current_tool": event.get("tool"),
            "status": event.get("event"),
            "last_event": event,
        }
        try:
            self.live_path.write_text(json.dumps(live, indent=2), encoding="utf-8")
        except OSError:
            pass

    def event(self, step: str, kind: str, detail: dict | None = None, tool: str | None = None) -> dict:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "elapsed_seconds": round(time.monotonic() - self.started, 3),
            "run_id": self.run_id,
            "step": step,
            "event": kind,
            "tool": tool,
            "detail": json.loads(json.dumps(detail or {}, default=str)),
        }
        entry["detail"] = json.loads(redact(json.dumps(entry["detail"])))
        self.events.append(entry)
        with self.trace_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        self._write_live(entry)
        return entry

    def step(self, step: str, kind: str, detail: dict | None = None, tool: str | None = None) -> dict:
        self.step_count += 1
        return self.event(step, kind, detail, tool)
