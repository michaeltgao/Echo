"""Track which parts of a result are templates instead of model output.

Every LLM step has a template fallback so a simulation never crashes. That makes
failures easy to miss: a run can look complete while its messages, themes or
rewrite are canned text. This counts them, so results can say so and mostly
canned runs never become the saved demo.
"""
from __future__ import annotations

from typing import Any

# Share of canned actions above which a result is not worth saving.
MAX_CANNED_ACTION_SHARE = 0.02


def summarize(
    raw_actions: list[Any],
    themes: list[dict[str, Any]],
    recommendation: dict[str, Any],
) -> dict[str, Any]:
    """Count fallbacks and strip the internal markers from themes + recommendation."""
    canned = sum(1 for r in raw_actions if isinstance(r, dict) and r.get("_fallback"))
    failed = sum(1 for r in raw_actions if isinstance(r, Exception))
    themes_canned = any([t.pop("_fallback", False) for t in themes])
    rec_canned = recommendation.pop("_fallback", False)
    return {
        "actions": canned + failed,
        "actions_total": len(raw_actions),
        "themes": themes_canned,
        "recommendation": rec_canned,
    }


def used(details: dict[str, Any]) -> bool:
    return bool(details["actions"] or details["themes"] or details["recommendation"])


def is_saveable(result: dict[str, Any]) -> bool:
    """True if a result is real model output, good enough to replay to people."""
    d = result.get("fallback_details")
    if d is None or d["themes"] or d["recommendation"]:
        return False
    return d["actions"] <= MAX_CANNED_ACTION_SHARE * max(1, d["actions_total"])
