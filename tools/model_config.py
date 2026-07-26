"""Central solver-model configuration shared by generation and analysis tools."""

from __future__ import annotations

import copy
from typing import Any


# The diagnostic transport timeout lets a manual re-run return a late answer.
# Formal evaluation passes FORMAL_SOLVER_REQUEST_TIMEOUT_MS to the Promptfoo
# wrapper, which is the actual hard budget for openai:chat in Promptfoo 0.121.
API_REQUEST_TIMEOUT_SECONDS = 300
# CodeSetArena currently rejects an unfinished solver request after 60 seconds.
# Keep formal candidate decisions aligned with that platform budget.
FORMAL_SOLVER_REQUEST_TIMEOUT_MS = 300_000
SOLVER_RESPONSE_BUDGET_MS = FORMAL_SOLVER_REQUEST_TIMEOUT_MS
JUDGE_WALL_TIMEOUT_SECONDS = 10
DEFAULT_SOLVER_MAX_TOKENS = 16384
# CodeSetArena's official OpenAI-compatible request omits max_tokens. This
# lets the provider apply its model-specific default completion/reasoning cap.
PLATFORM_COMPAT_MAX_TOKENS: int | None = None

TARGET_MODELS = (
    "deepseek-v4-flash",
    "qwen3.7-plus",
    "qwen-coder-turbo",
    "glm-5.2",
    "kimi-k2.7-code",
)
STRONG_MODELS = (
    "deepseek-v4-flash",
    "qwen3.7-plus",
    "kimi-k2.7-code",
)


def model_csv(models: tuple[str, ...] = TARGET_MODELS) -> str:
    return ",".join(models)


def solver_providers(
    max_tokens: int | None = DEFAULT_SOLVER_MAX_TOKENS,
    request_timeout_ms: int = FORMAL_SOLVER_REQUEST_TIMEOUT_MS,
) -> list[dict[str, Any]]:
    """Return fresh Promptfoo provider entries with a consistent timeout policy."""
    base_config = {
        "apiBaseUrl": "{{ env.OPENAI_BASE_URL }}",
        "apiKeyEnvar": "OPENAI_API_KEY",
        "temperature": 0,
        "top_p": 1.0,
        # A retry can double a timed-out solver request to 140s. Solver
        # availability is tracked separately; generation has its own retry.
        "maxRetries": 0,
        # Kept in YAML for providers that honor per-provider timeouts. For
        # Promptfoo 0.121.17 openai:chat, run_promptfoo.ps1 applies the same
        # value through REQUEST_TIMEOUT_MS.
        "timeoutMs": request_timeout_ms,
    }
    if max_tokens is not None:
        base_config["max_tokens"] = max_tokens
    providers = [
        {"id": f"openai:chat:{model}", "label": model, "config": base_config}
        for model in TARGET_MODELS
    ]
    return copy.deepcopy(providers)
