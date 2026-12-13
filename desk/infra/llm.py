"""Optional LLM assist via the Anthropic Messages API (stdlib urllib, no SDK).

Enabled only when ``ANTHROPIC_API_KEY`` is set and ``DESK_LLM`` is not ``off``. Used ONLY for
wording and ranking help: classification assist, clarifying-question phrasing, hypothesis-ranking
explanations and PRD drafting text. It never approves, executes, or writes patch content.

Every call returns ``None`` on any problem (no key, timeout, HTTP error, malformed output), and callers
fall back to deterministic rules, recording ``source: "rules"`` or ``source: "llm"`` in event data.
"""

import json
import logging
import os
import urllib.request
from typing import Optional

log = logging.getLogger("desk.llm")
API_URL = "https://api.anthropic.com/v1/messages"
MODEL = "claude-sonnet-5-5"
TIMEOUT_S = 20


def enabled() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY")) and os.environ.get("DESK_LLM", "").lower() != "off"


def structured(task: str, prompt: str, schema: dict, max_tokens: int = 600) -> Optional[dict]:
    """Ask the model to call a single tool whose input matches ``schema``; return that input or None."""
    if not enabled():
        return None
    body = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "system": (
            "You assist an engineering request desk. Be concise and factual. Use only the information given. "
            "Answer by calling the provided tool exactly once."
        ),
        "tools": [{"name": task, "description": f"Return the {task} result.", "input_schema": schema}],
        "tool_choice": {"type": "tool", "name": task},
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "x-api-key": os.environ.get("ANTHROPIC_API_KEY", ""),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as res:
            payload = json.loads(res.read())
        for block in payload.get("content", []):
            if block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                return block["input"]
    except Exception as e:  # any failure means deterministic fallback
        log.warning("LLM %s failed, using rules: %s", task, type(e).__name__)
    return None


def text_field(task: str, prompt: str, field: str = "text", max_len: int = 600) -> Optional[str]:
    """Convenience: one short string, validated and length-capped."""
    out = structured(task, prompt, {"type": "object", "properties": {field: {"type": "string"}}, "required": [field]})
    value = (out or {}).get(field)
    return value.strip()[:max_len] if isinstance(value, str) and value.strip() else None
