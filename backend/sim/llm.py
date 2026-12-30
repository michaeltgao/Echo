"""Thin Anthropic client wrapper with structured-output helpers.

All LLM calls go through here. Centralizes:
- API key loading
- Model selection
- JSON-mode prompting (Claude doesn't have native JSON mode, we enforce via prompt + parse)
- Retry-once on parse failure (the SDK itself retries rate limits and server errors)
- Async batching helper
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from anthropic import APIError, AsyncAnthropic
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("echo.llm")

# Model selection per use case. Sonnet for the bulk hot-path calls (action selection),
# Opus for the 2 quality-critical calls that judges read closely (themes + recommendations).
MODEL_FAST = os.getenv("LLM_MODEL_FAST", "claude-sonnet-5-6")
MODEL_QUALITY = os.getenv("LLM_MODEL_QUALITY", "claude-opus-5-6")
MODEL = MODEL_FAST  # default
_client: AsyncAnthropic | None = None


def client() -> AsyncAnthropic:
    global _client
    if _client is None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set. Copy .env.example to .env.")
        # Backs off on 429/5xx. A simulation makes ~100 calls, so rate limits are
        # expected, and each exhausted retry becomes a canned message in the demo.
        _client = AsyncAnthropic(api_key=api_key, max_retries=6)
    return _client


def _extract_json(text: str) -> dict[str, Any]:
    """Pull a JSON object out of model text. Tolerates code fences and surrounding prose."""
    text = text.strip()
    if text.startswith("```"):
        # strip ```json ... ``` fences
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
        text = text.rsplit("```", 1)[0]
    # find first { and last } as a fallback
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object found in: {text[:200]}")
    return json.loads(text[start : end + 1])


async def call_json(
    system: str,
    user: str,
    *,
    max_tokens: int = 4000,
    effort: str = "low",
    retries: int = 1,
    model: str | None = None,
) -> dict[str, Any]:
    """Call Claude expecting a JSON object back. Retries once on parse failure.

    model defaults to MODEL_FAST (sonnet). Pass MODEL_QUALITY (opus) for theme
    clustering and recommendations where quality matters more than latency.

    These models always think before answering, and thinking counts toward
    max_tokens, so leave generous headroom above the size of the JSON itself.
    """
    last_err: Exception | None = None
    chosen_model = model or MODEL_FAST
    for attempt in range(retries + 1):
        try:
            resp = await client().messages.create(
                model=chosen_model,
                max_tokens=max_tokens,
                output_config={"effort": effort},
                system=system,
                messages=[{"role": "user", "content": user}],
            )
            if resp.stop_reason != "end_turn":
                raise ValueError(f"incomplete response (stop_reason={resp.stop_reason})")
            # Thinking blocks can come first, so pick the text blocks by type.
            text = "".join(b.text for b in resp.content if b.type == "text")
            return _extract_json(text)
        except APIError as e:
            # The SDK already retried anything retryable. A bad model ID or key won't heal.
            log.error("LLM call failed (model=%s): %s", chosen_model, e)
            raise RuntimeError(f"call_json failed: {e}") from e
        except Exception as e:
            last_err = e
            if attempt < retries:
                # nudge model harder on retry
                user = user + "\n\nIMPORTANT: respond with VALID JSON only. No prose, no code fences."
                continue
    log.error("LLM returned unusable JSON (model=%s): %s", chosen_model, last_err)
    raise RuntimeError(f"call_json failed after {retries + 1} attempts: {last_err}")


async def gather_with_concurrency(coros, limit: int = 10):
    """Run coroutines with a concurrency cap. Returns results in input order."""
    sem = asyncio.Semaphore(limit)

    async def _bounded(coro):
        async with sem:
            return await coro

    return await asyncio.gather(*[_bounded(c) for c in coros], return_exceptions=True)
