"""Daily spending limits, kept separately for each area of the app.

Three budgets, counted per day across all users:

* ``user``      - work a signed-in person asked for (resume extraction).
* ``discovery`` - company discovery running in the background.
* ``jobs``      - job collection running in the background.

Background work must never spend the user budget, so each area has its own
counter and its own limit. The counters live in ``service_usage`` and are
keyed by area; the usage namespace keeps test runs off the real counters.
"""

from app.core.config import Settings

USER = "user"
DISCOVERY = "discovery"
JOBS = "jobs"
AREAS = (USER, DISCOVERY, JOBS)

# Background areas: a run in one of these may never touch the user budget.
BACKGROUND_AREAS = (DISCOVERY, JOBS)


def consume(client, settings: Settings, kind: str, amount: float, limit: float) -> bool:
    """Adds to today's counter if it stays within the limit."""
    result = client.rpc("usage_consume", {"p_kind": settings.usage_namespace + kind, "p_amount": amount,
                                          "p_limit": limit}).execute()
    return bool(result.data)


def llm_cost(settings: Settings, input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * settings.llm_input_cost_per_mtok + output_tokens * settings.llm_output_cost_per_mtok) / 1e6


def token_limit(settings: Settings, area: str) -> int:
    return {
        USER: settings.user_daily_llm_token_limit,
        DISCOVERY: settings.discovery_daily_llm_token_limit,
        JOBS: settings.jobs_daily_llm_token_limit,
    }[area]


def cost_limit(settings: Settings, area: str) -> float:
    return {
        USER: settings.user_daily_llm_cost_limit_usd,
        DISCOVERY: settings.discovery_daily_llm_cost_limit_usd,
        JOBS: settings.jobs_daily_llm_cost_limit_usd,
    }[area]


def claim_llm_budget(client, settings: Settings, area: str, input_tokens: int, output_tokens: int) -> str | None:
    """Books an estimated spend against ``area``'s own budget before a call.

    Returns None when it fits, else the reason it did not. Prices are only
    checked when LLM_*_COST_PER_MTOK are set.
    """
    if area not in AREAS:
        raise ValueError(f"unknown budget area: {area}")
    estimate = input_tokens + output_tokens
    if not consume(client, settings, f"llm_tokens:{area}", estimate, token_limit(settings, area)):
        return "daily_llm_limit_reached"
    priced = settings.llm_input_cost_per_mtok > 0 or settings.llm_output_cost_per_mtok > 0
    if priced and not consume(client, settings, f"llm_usd:{area}",
                              llm_cost(settings, input_tokens, output_tokens), cost_limit(settings, area)):
        return "daily_llm_cost_limit_reached"
    return None
