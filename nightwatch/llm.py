"""Optional LLM fix proposer. Off by default, never required.

When NIGHTWATCH_LLM_API_KEY is set, the proposer asks an OpenAI-compatible
endpoint for one unified diff. The diff still goes through the policy
engine before anything is applied, and the model never sees secrets: log
excerpts are truncated and redacted first.

No key means this module returns None and the run continues on heuristics
alone. That is the normal path.
"""

from __future__ import annotations

import json
import os
import urllib.request

from .tracer import redact

PROMPT = (
    "You are fixing a failing Python test run. Reply with ONLY a unified diff, "
    "no explanation. Keep the diff under 200 lines and 5 files. "
    "Do not touch tests unless the fix is a quarantine marker. "
    "Do not add network calls, shell commands, or subprocess use.\n\n"
)


def propose_diff(log_excerpt: str, repo_tree: str) -> str | None:
    api_key = os.environ.get("NIGHTWATCH_LLM_API_KEY")
    base_url = os.environ.get("NIGHTWATCH_LLM_BASE_URL", "https://api.openai.com/v1")
    model = os.environ.get("NIGHTWATCH_LLM_MODEL", "gpt-4o-mini")
    if not api_key:
        return None
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": f"REPO TREE:\n{repo_tree}\n\nFAILURE LOG (truncated):\n{redact(log_excerpt[:4000])}"},
        ],
        "temperature": 0,
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
    try:
        text = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return None
    if "diff --git" not in text and "--- a/" not in text:
        return None
    return text
