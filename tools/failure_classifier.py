"""Canonical Promptfoo failure classification for analysis and diagnosis."""

from __future__ import annotations

import json
from typing import Any

from model_config import SOLVER_RESPONSE_BUDGET_MS

INEFFECTIVE_FAILURE_TYPES = {
    "infrastructure_error",
    "response_truncated",
    "response_slow",
    "solve_timeout",
}


def parse_json(value: str | None) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def response_was_truncated(response_json: str | None) -> bool:
    data = parse_json(response_json)
    return isinstance(data, dict) and str(data.get("finishReason", "")).lower() == "length"


def classify_failure(
    reason: str | None,
    success: bool,
    response_json: str | None = None,
    latency_ms: int | float | None = None,
) -> str:
    """Classify a model result without treating output truncation as a code error."""
    if response_was_truncated(response_json):
        return "response_truncated"
    if not reason:
        if latency_ms is not None and latency_ms > SOLVER_RESPONSE_BUDGET_MS:
            return "solve_timeout"
        return "infrastructure_error"
    text = reason.lower()
    if "request timed out after" in text:
        return "solve_timeout"
    infrastructure_markers = (
        "failed 0/0", "401", "unauthorized", "api-key", "api key",
        "api call error", "fetch failed", "network error", "provider error",
        "connection reset", "econnreset", "econnrefused",
    )
    if any(marker in text for marker in infrastructure_markers):
        return "infrastructure_error"
    if latency_ms is not None and latency_ms > SOLVER_RESPONSE_BUDGET_MS:
        return "response_slow"
    if success:
        return "passed"
    if "forbidden" in text:
        return "forbidden"
    if "extraction_error" in text or "could not extract" in text:
        return "extraction_error"
    if "wall-timeout" in text or "timed out" in text:
        return "wall_timeout"
    if "timeout" in text:
        return "case_timeout"
    runtime_markers = (
        "traceback", "exception", "nameerror", "keyerror", "typeerror", "valueerror",
        "attributeerror", "indexerror", "syntaxerror", "runtimeerror",
    )
    if any(marker in text for marker in runtime_markers):
        return "runtime_error"
    if ("expected" in text and ("got" in text or "actual" in text)) or ("failed " in text and "/" in text):
        return "wrong_output"
    if "error" in text:
        return "runtime_error"
    return "unknown"
