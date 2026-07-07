"""
bo_llm.py — single fail-closed LLM routing wrapper for a fleet of Python agents.

THE RULE
========
Every script that needs an LLM goes through this one wrapper. NEVER import the
anthropic / openai / openrouter SDKs directly, and NEVER read a per-token API
key in script logic. The wrapper routes through a local gateway that holds an
OAuth-backed, flat-rate subscription, so cost is bounded by construction rather
than by per-token metering.

Why this exists: an earlier script once shipped calling a per-token LLM SDK
directly and quietly ran a large, multi-day backfill job at real per-token
cost before anyone noticed. This wrapper makes that failure mode structurally
impossible: one routing path, one expected provider, fail loud on drift.

FAIL-CLOSED
===========
Every call asserts agentMeta.provider == "openai-codex". If openclaw silently
falls back to Anthropic (token refresh-401 incident pattern), this wrapper
RAISES rather than returning data. Callers must handle ProviderDriftError —
they should NOT catch it and retry on the per-token surface.
"""

import json
import os
import subprocess
import uuid
from typing import Optional

GATEWAY_BIN = os.environ.get("GATEWAY_BIN", "openclaw")
AGENT = "bo-llm"
DEFAULT_TIMEOUT_SECONDS = 60
EXPECTED_PROVIDER = "openai-codex"


class ProviderDriftError(RuntimeError):
    """openclaw routed to a non-Codex provider. Do NOT retry."""


class CodexCallError(RuntimeError):
    """openclaw subprocess failed or returned malformed output."""


def _strip_fences(text: str) -> str:
    s = text.strip()
    if not s.startswith("```"):
        return s
    lines = s.splitlines()
    lines = lines[1:]  # drop opening fence
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def call(message: str, *, timeout: int = DEFAULT_TIMEOUT_SECONDS,
         session_id: Optional[str] = None) -> str:
    """Send one message, return the assistant's text. Fail-closed on provider drift."""
    sid = session_id or f"oneshot-{uuid.uuid4()}"
    try:
        cp = subprocess.run(
            [GATEWAY_BIN, "agent",
             "--agent", AGENT,
             "--session-id", sid,
             "--message", message,
             "--json",
             "--timeout", str(timeout)],
            capture_output=True, text=True,
            timeout=timeout + 15,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise CodexCallError(f"openclaw timed out after {timeout + 15}s") from e

    if cp.returncode != 0:
        raise CodexCallError(
            f"openclaw exited {cp.returncode}: stderr={cp.stderr[:500]!r}"
        )

    try:
        data = json.loads(cp.stdout)
    except json.JSONDecodeError as e:
        raise CodexCallError(
            f"openclaw stdout was not JSON: {e}; first 300 chars: {cp.stdout[:300]!r}"
        ) from e

    if data.get("status") != "ok":
        raise CodexCallError(f"openclaw status={data.get('status')!r}: {data}")

    result = data.get("result") or {}
    meta = (result.get("meta") or {}).get("agentMeta") or {}
    provider = meta.get("provider")
    model = meta.get("model")

    if provider != EXPECTED_PROVIDER:
        raise ProviderDriftError(
            f"Expected provider={EXPECTED_PROVIDER!r}, got provider={provider!r} "
            f"model={model!r}. Refusing to return data — this is the failure mode "
            f"the wrapper exists to prevent. Investigate openclaw OAuth state."
        )

    payloads = result.get("payloads") or []
    if not payloads:
        raise CodexCallError("Empty payloads in openclaw response")
    return payloads[0].get("text") or ""


def call_json(message: str, **kwargs) -> dict:
    """Like call(), but parses the response as JSON. Strips Markdown fences."""
    text = call(message, **kwargs)
    cleaned = _strip_fences(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise CodexCallError(
            f"Response was not valid JSON: {e}; first 500 chars: {text[:500]!r}"
        ) from e
