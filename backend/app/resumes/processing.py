"""Background processing of uploaded resumes.

Status flow: uploaded -> processing -> needs_review | completed | failed.
Jobs live in the database (resumes.status), not in memory, so nothing is
lost on restart: a resume left in "processing" by a crashed or restarted
server is claimed again after RESUME_STALE_AFTER_SECONDS (see the
claim_resume_job SQL function), up to RESUME_MAX_ATTEMPTS times.

Never logs resume content: only ids, status codes and counts.
"""

import hashlib
import logging
import threading
from collections.abc import Callable
from datetime import datetime, timezone

from app.core.budget import USER, claim_llm_budget
from app.core.config import Settings, get_settings
from app.core.supabase_client import get_service_client
from app.llm.provider import LLMError, LLMProvider, get_llm_provider
from app.profile_items.categories import CATEGORIES, match_key, same_content
from app.resumes.ai_extraction import extract_items
from app.resumes.contacts import find_contacts, redact_contacts
from app.resumes.text_extraction import ExtractionFailed, extract_text

logger = logging.getLogger("app.resumes.processing")

# Failures worth retrying automatically (until max attempts) and by the user.
RETRYABLE_CODES = {
    "storage_unavailable", "ai_timeout", "ai_unavailable", "ai_rate_limited",
    "extraction_timeout", "ai_invalid_output", "ai_output_too_long", "daily_limit_reached",
    "too_many_attempts", "internal_error",
}
AUTO_RETRY_CODES = {"storage_unavailable", "ai_timeout", "ai_unavailable", "ai_rate_limited", "internal_error"}

ProviderFactory = Callable[[], LLMProvider | None]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _Stop(Exception):
    def __init__(self, code: str, retryable_auto: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable_auto = retryable_auto


def _finish(client, resume: dict, **fields) -> None:
    """Updates the resume only if it is still the run we claimed (the user
    may have retried or deleted it meanwhile)."""
    fields.setdefault("processing_started_at", None)
    (
        client.table("resumes")
        .update(fields)
        .eq("id", resume["id"])
        .eq("user_id", resume["user_id"])
        .eq("status", "processing")
        .eq("attempts", resume["attempts"])
        .execute()
    )


def _fail(client, resume: dict, code: str, settings: Settings, auto_retry: bool) -> None:
    if auto_retry and resume["attempts"] < settings.resume_max_attempts:
        _finish(client, resume, status="uploaded", error_code=code)
        logger.warning("resume_processing_will_retry", extra={"user_id": resume["user_id"], "resume_id": resume["id"], "code": code})
        return
    _finish(client, resume, status="failed", error_code=code, processed_at=_now())
    logger.warning("resume_processing_failed", extra={"user_id": resume["user_id"], "resume_id": resume["id"], "code": code})


def _compare_with_confirmed(client, user_id: str, items) -> list[dict]:
    confirmed = (
        client.table("profile_items")
        .select("id, category, data")
        .eq("user_id", user_id)
        .eq("review_status", "confirmed")
        .execute()
        .data
        or []
    )
    by_key: dict[tuple[str, str], dict] = {}
    for row in confirmed:
        category = CATEGORIES.get(row["category"])
        if category:
            by_key.setdefault((row["category"], match_key(category, row["data"] or {})), row)

    rows = []
    for item in items:
        category = CATEGORIES[item.category]
        existing = by_key.get((item.category, match_key(category, item.data)))
        if existing is None:
            change_type, matches = "new", None
        elif same_content(category, existing["data"] or {}, item.data):
            change_type, matches = "same", existing["id"]
        else:
            change_type, matches = "changed", existing["id"]
        rows.append({"category": item.category, "data": item.data, "source_text": item.source_text,
                     "change_type": change_type, "matches_item_id": matches})
    return rows


def process_resume(resume: dict, provider: LLMProvider | None, settings: Settings) -> None:
    client = get_service_client()
    user_id = resume["user_id"]
    stats: dict = {}
    try:
        # The row's file must sit in its owner's folder. (Also a DB check.)
        if not str(resume.get("file_path", "")).startswith(f"{user_id}/"):
            raise _Stop("invalid_record")
        try:
            data = client.storage.from_(settings.supabase_resume_bucket).download(resume["file_path"])
        except Exception:
            raise _Stop("storage_unavailable", retryable_auto=True) from None
        if resume.get("sha256") and hashlib.sha256(data).hexdigest() != resume["sha256"]:
            raise _Stop("file_changed")

        try:
            extracted = extract_text(resume.get("file_kind") or "", data, settings.resume_extract_timeout_seconds)
        except ExtractionFailed as exc:
            raise _Stop(exc.code) from None

        contacts = find_contacts(extracted.text)
        redacted = redact_contacts(extracted.text)
        stats.update(chars=len(redacted), pages=extracted.page_count, truncated=extracted.truncated)

        client.table("resume_texts").upsert({
            "resume_id": resume["id"], "user_id": user_id, "redacted_text": redacted,
            "char_count": len(redacted), "page_count": extracted.page_count, "truncated": extracted.truncated,
        }, on_conflict="resume_id").execute()

        # Items still waiting for review from an earlier run of this resume
        # are replaced; confirmed items are never touched.
        client.table("profile_items").delete().eq("user_id", user_id).eq("resume_id", resume["id"]) \
            .eq("review_status", "needs_review").execute()

        if provider is None:
            _finish(client, resume, status="completed", notice="ai_not_configured", extracted_contact=contacts,
                    stats=stats, processed_at=_now(), error_code=None)
            logger.info("resume_processed_without_ai", extra={"user_id": user_id, "resume_id": resume["id"]})
            return

        allowed = client.rpc("llm_consume", {"p_user_id": user_id,
                                             "p_daily_limit": settings.llm_daily_limit_per_user}).execute().data
        if allowed is not True:
            raise _Stop("daily_limit_reached")

        # The user budget, separate from the background ones. Discovery and
        # job collection have their own and can never spend this.
        estimate = min(len(redacted), settings.llm_max_input_chars) // 4 + 400
        if claim_llm_budget(client, settings, USER, estimate, settings.llm_max_output_tokens):
            raise _Stop("daily_limit_reached")

        try:
            outcome = extract_items(provider, redacted, max_input_chars=settings.llm_max_input_chars,
                                    max_output_tokens=settings.llm_max_output_tokens)
        except LLMError as exc:
            raise _Stop(exc.code, retryable_auto=exc.code in AUTO_RETRY_CODES) from None

        llm = outcome.llm
        input_tokens = llm.input_tokens if llm else 0
        output_tokens = llm.output_tokens if llm else 0
        client.rpc("llm_record_tokens", {"p_user_id": user_id, "p_input": input_tokens,
                                         "p_output": output_tokens}).execute()
        cost = (input_tokens * settings.llm_input_cost_per_mtok + output_tokens * settings.llm_output_cost_per_mtok) / 1e6
        stats.update(
            items_extracted=len(outcome.items), items_dropped=outcome.items_dropped,
            fields_cleared=outcome.fields_cleared, items_over_limit=outcome.items_over_limit,
            instructions_removed=outcome.instructions_removed,
            input_truncated=len(redacted) > settings.llm_max_input_chars,
            input_tokens=input_tokens, output_tokens=output_tokens, llm_attempts=llm.attempts if llm else 0,
            model=llm.model if llm else "", cost_usd=round(cost, 6),
        )

        rows = _compare_with_confirmed(client, user_id, outcome.items)
        if rows:
            client.table("profile_items").insert([
                {**row, "user_id": user_id, "resume_id": resume["id"], "source": "resume",
                 "verified_status": "verified", "review_status": "needs_review"}
                for row in rows
            ]).execute()

        _finish(client, resume, status="needs_review" if rows else "completed",
                notice=None if rows else "nothing_found", extracted_contact=contacts, stats=stats,
                processed_at=_now(), error_code=None)
        logger.info("resume_processed", extra={"user_id": user_id, "resume_id": resume["id"], "count": len(rows)})
    except _Stop as stop:
        _fail(client, resume, stop.code, settings, auto_retry=stop.retryable_auto)
    except Exception:
        logger.exception("resume_processing_error", extra={"user_id": user_id, "resume_id": resume["id"]})
        try:
            _fail(client, resume, "internal_error", settings, auto_retry=True)
        except Exception:
            logger.exception("resume_processing_status_update_failed", extra={"resume_id": resume["id"]})


def claim_next(settings: Settings) -> dict | None:
    rows = get_service_client().rpc("claim_resume_job", {
        "p_stale_seconds": settings.resume_stale_after_seconds,
        "p_max_attempts": settings.resume_max_attempts,
    }).execute().data
    return rows[0] if rows else None


def process_next_job(provider_factory: ProviderFactory | None = None, settings: Settings | None = None) -> bool:
    """Claims and processes one resume. Returns False if there was nothing to do."""
    settings = settings or get_settings()
    resume = claim_next(settings)
    if resume is None:
        return False
    factory = provider_factory or (lambda: get_llm_provider(settings))
    process_resume(resume, factory(), settings)
    return True


class ResumeWorker:
    """Polls for work in a background thread inside the API process."""

    def __init__(self, settings: Settings, provider_factory: ProviderFactory | None = None) -> None:
        self.settings = settings
        self.provider_factory = provider_factory
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="resume-worker", daemon=True)
        self._thread.start()
        logger.info("resume_worker_started")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                worked = process_next_job(self.provider_factory, self.settings)
            except Exception:
                logger.exception("resume_worker_poll_failed")
                worked = False
            if not worked:
                self._stop.wait(self.settings.resume_worker_poll_seconds)
