"""Small query helpers shared by the routers."""

from typing import Any


def first_or_none(query: Any) -> dict | None:
    """Runs a PostgREST select and returns the first row, or None.

    Used instead of `.maybe_single()`, whose "no rows" result differs across
    supabase-py versions (some return None instead of a response object).
    """
    result = query.limit(1).execute()
    rows = getattr(result, "data", None) or []
    return rows[0] if rows else None
