"""Small query helpers shared by the routers."""

from typing import Any, Callable


def first_or_none(query: Any) -> dict | None:
    """Runs a PostgREST select and returns the first row, or None.

    Used instead of `.maybe_single()`, whose "no rows" result differs across
    supabase-py versions (some return None instead of a response object).
    """
    result = query.limit(1).execute()
    rows = getattr(result, "data", None) or []
    return rows[0] if rows else None


def fetch_all(
    build: Callable[[int, int], Any], *, page_size: int = 1000, max_rows: int | None = None
) -> list[dict]:
    """Pages through every row of a query, past PostgREST's own row cap.

    PostgREST (and this Supabase stack) silently returns at most 1,000 rows
    for a single request no matter what `.limit()` asks for - a `.limit(5000)`
    on a table with 1,616 rows comes back with exactly 1,000. `build(start,
    end)` must return a fresh, unexecuted query restricted to that row range,
    e.g. `lambda start, end: client.table("jobs").select("id").range(start, end)`.

    `max_rows`, if given, stops paging once that many rows have been asked
    for - without it, a page request beyond `max_rows` would ask PostgREST
    for a backwards range (end < start), which it rejects.
    """
    rows: list[dict] = []
    start = 0
    while max_rows is None or start < max_rows:
        end = start + page_size - 1
        if max_rows is not None:
            end = min(end, max_rows - 1)
        page = build(start, end).execute().data or []
        rows.extend(page)
        if len(page) < (end - start + 1):
            break
        start = end + 1
    return rows
