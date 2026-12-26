"""Background rescoring, run by the worker thread in the API process.

Database triggers put a user on `match_queue` when their profile, their
preferences or the shared jobs change. This drains that queue, so a score is
never left stale after a change the user did not make themselves.
"""

import logging

from app.core.config import Settings
from app.llm.provider import get_llm_provider
from app.matching.service import ProfileNeedsReview, run_for_user

logger = logging.getLogger("app.matching")


def claim(client, settings: Settings) -> list[dict]:
    return client.rpc("claim_match_refresh", {
        "p_limit": settings.matching_queue_batch,
        "p_stale_seconds": settings.matching_stale_after_seconds,
        "p_max_attempts": settings.matching_max_attempts,
    }).execute().data or []


def process_queue(client, settings: Settings, *, provider=None) -> bool:
    """Rescores the users waiting in the queue. Returns True if it did work."""
    queued = claim(client, settings)
    if not queued:
        return False
    for row in queued:
        user_id = row["user_id"]
        try:
            run_for_user(client, settings, user_id, provider=provider)
        except ProfileNeedsReview:
            # Nothing confirmed to match on: drop it rather than retry, the
            # user is asked to review their profile in the app.
            client.table("match_queue").delete().eq("user_id", user_id).execute()
            continue
        except Exception as exc:  # keep the queue moving
            logger.exception("match_refresh_failed")
            client.table("match_queue").update({"last_error": type(exc).__name__, "claimed_at": None}) \
                .eq("user_id", user_id).execute()
            continue
        client.table("match_queue").delete().eq("user_id", user_id).execute()
    return True


class MatchRefreshTask:
    """Drains the match queue each time the worker polls."""

    def __init__(self, use_llm: bool = True) -> None:
        self.use_llm = use_llm

    def __call__(self, client, settings: Settings, _fetcher) -> bool:
        if not settings.matching_worker_enabled:
            return False
        provider = get_llm_provider(settings) if self.use_llm else None
        return process_queue(client, settings, provider=provider)
