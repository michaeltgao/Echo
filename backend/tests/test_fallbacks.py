"""Checks that canned text is counted and never saved as a demo. No API key needed.

Run from backend/:
  python -m tests.test_fallbacks
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sim import fallbacks, llm  # noqa: E402


def result(actions=0, total=100, themes=False, recommendation=False):
    return {"fallback_details": {
        "actions": actions, "actions_total": total,
        "themes": themes, "recommendation": recommendation,
    }}


def test_saveable():
    assert fallbacks.is_saveable(result())
    assert fallbacks.is_saveable(result(actions=2))
    assert not fallbacks.is_saveable(result(actions=3))
    assert not fallbacks.is_saveable(result(themes=True))
    assert not fallbacks.is_saveable(result(recommendation=True))
    assert not fallbacks.is_saveable({"fallback_used": False})


def test_summarize_counts_and_strips_markers():
    themes = [{"label": "a", "_fallback": True}, {"label": "b", "_fallback": True}]
    rec = {"title": "t", "_fallback": True}
    raw = [{"_fallback": True}, {}, RuntimeError("x")]
    assert fallbacks.summarize(raw, themes, rec) == {
        "actions": 2, "actions_total": 3, "themes": True, "recommendation": True,
    }
    assert "_fallback" not in rec and all("_fallback" not in t for t in themes)


async def test_call_json_skips_thinking_and_rejects_truncation():
    replies = [
        NS(stop_reason="max_tokens", content=[NS(type="text", text='{"a": ')]),
        NS(stop_reason="end_turn", content=[
            NS(type="thinking", thinking=""), NS(type="text", text='{"a": 1}'),
        ]),
    ]

    async def create(**kwargs):
        assert "temperature" not in kwargs, "current models reject temperature"
        return replies.pop(0)

    original = llm._client
    llm._client = NS(messages=NS(create=create))
    try:
        assert await llm.call_json("s", "u") == {"a": 1}
    finally:
        llm._client = original


if __name__ == "__main__":
    test_saveable()
    test_summarize_counts_and_strips_markers()
    asyncio.run(test_call_json_skips_thinking_and_rejects_truncation())
    print("Fallback checks passed")
