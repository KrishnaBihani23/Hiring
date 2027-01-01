"""Running a match for one user: filter, shortlist, read, score, save.

The order matters and follows the rules:

1. Only items the user confirmed or entered are read. If a profile has nothing
   confirmed but has items waiting for review, the run stops and asks them to
   review it first, rather than scoring against text they have not checked.
2. Jobs are filtered on the facts first - status, location, work mode, job
   type - because there is no point reading a posting the user ruled out.
3. What is left is shortlisted on skills and on how close the work is, using
   locally computed embeddings.
4. Only the shortlist is read by the model, inside the `jobs` AI budget, and
   the answer is cached by the hash of the description, so the same posting is
   never read twice. If the budget is gone, the run carries on with what code
   read, and says so.
5. Scores are computed in code.

The service role bypasses RLS, so every query here also filters by user id.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.core.budget import JOBS, claim_llm_budget, consume
from app.core.config import Settings
from app.core.db import fetch_all
from app.matching import embeddings, requirements as requirement_reader, roles
from app.matching.engine import Profile, build_profile, score_job

logger = logging.getLogger("app.matching")

JOB_COLUMNS = ("id,title,description,department,cities,location,location_confirmed,is_remote,"
               "employment_type,experience_level,experience_evidence,company_id,company_name,status,"
               "owner_user_id,first_seen_at,role_family")

# Jobs the user can see: shared, or pasted by them.
EMBED_BATCH = 32


class RunLimitReached(RuntimeError):
    """The user has asked for too many runs today."""


class ProfileNeedsReview(RuntimeError):
    """Nothing on the profile is confirmed yet, so there is nothing to match on."""

    def __init__(self, waiting: int) -> None:
        super().__init__("profile_needs_review")
        self.waiting = waiting


@dataclass
class RunStats:
    roles_from_code: int = 0
    roles_from_llm: int = 0
    roles_from_cache: int = 0
    roles_unknown: int = 0
    jobs_considered: int = 0
    jobs_filtered_out: int = 0
    jobs_scored: int = 0
    shortlisted: int = 0
    read_by_llm: int = 0
    read_from_cache: int = 0
    read_by_code: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    jobs_embedded: int = 0
    profile_embedded: bool = False
    budget_stopped: str | None = None
    seconds: float = 0.0
    confidence: dict = field(default_factory=dict)
    location_match: dict = field(default_factory=dict)
    role_fit: dict = field(default_factory=dict)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------- the profile
def confirmed_items(client, user_id: str) -> tuple[list[dict], int]:
    """Items the user confirmed or entered, and how many still await review."""
    rows = client.table("profile_items").select("id,category,data,source,review_status") \
        .eq("user_id", user_id).limit(1000).execute().data or []
    usable = [r for r in rows if r.get("review_status") == "confirmed" or r.get("source") == "user"]
    waiting = sum(1 for r in rows if r.get("review_status") != "confirmed" and r.get("source") != "user")
    return usable, waiting


def preferences_for(client, user_id: str) -> dict:
    rows = client.table("job_preferences").select("*").eq("user_id", user_id).limit(1).execute().data or []
    return rows[0] if rows else {}


# ----------------------------------------------------------- the model row
def embedding_model_id(client) -> tuple[str, embeddings.ModelInfo]:
    """The row for the model in use, created the first time it is needed."""
    info = embeddings.model_info()
    found = client.table("embedding_models").select("id").eq("name", info.name) \
        .eq("version", info.version).limit(1).execute().data
    if found:
        return found[0]["id"], info
    created = client.table("embedding_models").insert({
        "name": info.name, "version": info.version,
        "dimensions": info.dimensions, "licence": info.licence,
    }).execute().data
    return created[0]["id"], info


# ------------------------------------------------------------- embeddings
def ensure_profile_embedding(client, user_id: str, items: list[dict], model_id: str) -> tuple[list[float] | None, bool]:
    """Embeds the profile only when its text or the model has changed."""
    text = embeddings.profile_text(items)
    if not text.strip():
        return None, False
    digest = embeddings.content_hash(text)
    row = client.table("profile_embeddings").select("content_hash,embedding,model_id") \
        .eq("user_id", user_id).limit(1).execute().data
    if row and row[0]["content_hash"] == digest and row[0]["model_id"] == model_id:
        return _as_vector(row[0]["embedding"]), False
    vector = embeddings.embed([text])[0]
    client.table("profile_embeddings").upsert({
        "user_id": user_id, "model_id": model_id, "content_hash": digest,
        "embedding": vector, "updated_at": _now(),
    }, on_conflict="user_id").execute()
    return vector, True


def ensure_job_embeddings(client, jobs: list[dict], model_id: str) -> tuple[dict[str, list[float]], int]:
    """Embeds the jobs whose text is new or changed; returns every vector."""
    if not jobs:
        return {}, 0
    wanted = {job["id"]: embeddings.job_text(job) for job in jobs}
    wanted = {job_id: text for job_id, text in wanted.items() if text.strip()}
    have: dict[str, list[float]] = {}
    stored: dict[str, str] = {}
    ids = list(wanted)
    for start in range(0, len(ids), 200):
        rows = client.table("job_embeddings").select("job_id,content_hash,embedding,model_id") \
            .in_("job_id", ids[start:start + 200]).execute().data or []
        for row in rows:
            stored[row["job_id"]] = row["content_hash"] if row["model_id"] == model_id else ""
            have[row["job_id"]] = _as_vector(row["embedding"])

    todo = [job_id for job_id, text in wanted.items()
            if stored.get(job_id) != embeddings.content_hash(text)]
    for start in range(0, len(todo), EMBED_BATCH):
        batch = todo[start:start + EMBED_BATCH]
        vectors = embeddings.embed([wanted[job_id] for job_id in batch])
        rows = [{"job_id": job_id, "model_id": model_id,
                 "content_hash": embeddings.content_hash(wanted[job_id]),
                 "embedding": vector, "updated_at": _now()}
                for job_id, vector in zip(batch, vectors)]
        client.table("job_embeddings").upsert(rows, on_conflict="job_id").execute()
        have.update({row["job_id"]: row["embedding"] for row in rows})
    return have, len(todo)


def _as_vector(value) -> list[float]:
    if isinstance(value, str):
        return [float(x) for x in value.strip("[]").split(",") if x.strip()]
    return [float(x) for x in (value or [])]


# ------------------------------------------------------------ role families
def ensure_role_families(client, settings: Settings, jobs: list[dict], *, provider=None,
                         stats: RunStats | None = None) -> None:
    """Gives every job a role family, in place.

    Code reads the clear titles. What is left is looked up in the shared cache,
    and only then sent to the model - titles alone, in batches. Everything the
    model answers is cached, so a wording is classified once for everybody.
    """
    todo: dict[str, list[dict]] = {}
    for job in jobs:
        if job.get("role_family"):
            continue
        family = roles.from_title(job.get("title") or "")
        if family:
            job["role_family"] = family
            if stats:
                stats.roles_from_code += 1
        else:
            todo.setdefault(roles.title_key(job.get("title") or ""), []).append(job)
    todo.pop("", None)
    if not todo:
        _save_role_families(client, jobs)
        return

    keys = list(todo)
    for start in range(0, len(keys), 200):
        rows = client.table("role_families").select("title_key,family") \
            .in_("title_key", keys[start:start + 200]).execute().data or []
        for row in rows:
            for job in todo.pop(row["title_key"], []):
                job["role_family"] = row["family"]
                if stats:
                    stats.roles_from_cache += 1

    if todo and provider is not None:
        remaining = list(todo)
        batches = remaining[:settings.matching_role_batch_size * settings.matching_role_batches_per_run]
        for start in range(0, len(batches), settings.matching_role_batch_size):
            batch = batches[start:start + settings.matching_role_batch_size]
            titles = [todo[key][0].get("title") or "" for key in batch]
            refused = claim_llm_budget(client, settings, JOBS, sum(len(x) for x in titles) // 4 + 200,
                                       settings.matching_role_max_output_tokens)
            if refused:
                if stats:
                    stats.budget_stopped = refused
                break
            answers = roles.classify_with_llm(titles, provider,
                                              max_output_tokens=settings.matching_role_max_output_tokens)
            if not answers:
                break
            saved = [{"title_key": key, "family": family, "source": "llm"}
                     for key, family in answers.items()]
            if saved:
                client.table("role_families").upsert(saved, on_conflict="title_key").execute()
            for key, family in answers.items():
                for job in todo.pop(key, []):
                    job["role_family"] = family
                    if stats:
                        stats.roles_from_llm += 1

    # Anything still unplaced is marked so, never guessed.
    for jobs_for_key in todo.values():
        for job in jobs_for_key:
            job["role_family"] = roles.UNKNOWN
            if stats:
                stats.roles_unknown += 1
    _save_role_families(client, jobs)


def _save_role_families(client, jobs: list[dict]) -> None:
    """Writes the family onto the job rows that did not have one."""
    rows = [{"id": job["id"], "role_family": job["role_family"]}
            for job in jobs if job.get("role_family") and not job.get("_role_saved")]
    for start in range(0, len(rows), 200):
        batch = rows[start:start + 200]
        for row in batch:
            client.table("jobs").update({"role_family": row["role_family"]}).eq("id", row["id"]) \
                .is_("role_family", "null").execute()
    for job in jobs:
        job["_role_saved"] = True


# ---------------------------------------------------------------- filters
def passes_filters(job: dict, profile: Profile) -> bool:
    """The facts the user already decided: status, place, work mode, job type.

    A job is only dropped on something the posting actually states. Silence is
    never treated as a mismatch: it is carried through to be scored, where it
    lowers the confidence instead.
    """
    if job.get("status") != "open":
        return False

    wanted_cities = profile.wanted_cities
    cities = list(job.get("cities") or [])
    if wanted_cities and cities and not any(c in wanted_cities for c in cities):
        return False

    modes = list(profile.preferences.get("work_modes") or [])
    if modes and job.get("is_remote") and "remote" not in modes:
        return False
    if modes and modes == ["remote"] and cities and "remote_india" not in cities:
        return False

    job_types = list(profile.preferences.get("job_types") or [])
    if job_types:
        employment = (job.get("employment_type") or "").strip().casefold().replace(" ", "_")
        is_intern = job.get("experience_level") == "internship" or "intern" in employment
        kind = "internship" if is_intern else employment
        if kind and kind not in job_types:
            return False
    return True


def shortlist(jobs: list[dict], profile: Profile, vectors: dict[str, list[float]],
              profile_vector: list[float] | None, size: int) -> list[dict]:
    """The jobs worth reading in full: closest work first, with any job that
    already names a skill the user has pulled in regardless of its vector."""
    scored: list[tuple[float, dict]] = []
    for job in jobs:
        similarity = 0.0
        vector = vectors.get(job["id"])
        if profile_vector and vector:
            similarity = embeddings.similarity(profile_vector, vector)
        text = f"{job.get('title') or ''} {job.get('description') or ''}".casefold()
        from app.matching import skills as skill_vocab
        overlap = len(set(skill_vocab.find_in_text(text)) & set(profile.skills))
        scored.append((similarity + 0.05 * overlap, job))
    scored.sort(key=lambda pair: -pair[0])
    return [job for _, job in scored[:size]]


# ----------------------------------------------------------- requirements
def requirements_for(client, settings: Settings, job: dict, *, provider=None,
                     stats: RunStats | None = None) -> dict:
    """What the posting asks for: from the cache, else read it.

    The cache is keyed by the hash of the description, so two users scoring the
    same posting never pay for it twice.
    """
    description = job.get("description") or ""
    title = job.get("title") or ""
    digest = requirement_reader.description_hash(f"{title}\n{description}")

    cached = client.table("job_requirements").select("*").eq("description_hash", digest) \
        .limit(1).execute().data
    if cached:
        if stats:
            stats.read_from_cache += 1
        return cached[0]

    by_code = requirement_reader.extract_by_code(title, description)
    by_llm = None
    if provider is not None and len(description) >= 200:
        refused = claim_llm_budget(client, settings, JOBS,
                                   min(len(description), settings.matching_llm_max_input_chars) // 4,
                                   settings.matching_llm_max_output_tokens)
        if refused:
            if stats:
                stats.budget_stopped = refused
        else:
            by_llm = requirement_reader.extract_with_llm(
                title, description, provider,
                max_input_chars=settings.matching_llm_max_input_chars,
                max_output_tokens=settings.matching_llm_max_output_tokens)
            if by_llm and stats:
                stats.read_by_llm += 1
                stats.llm_input_tokens += by_llm.get("input_tokens", 0)
                stats.llm_output_tokens += by_llm.get("output_tokens", 0)
    if by_llm is None and stats:
        stats.read_by_code += 1

    merged = requirement_reader.merge(by_code, by_llm)
    row = {"description_hash": digest, **{k: v for k, v in merged.items()}}
    client.table("job_requirements").upsert(row, on_conflict="description_hash").execute()
    return row


# ------------------------------------------------------------------- run
def claim_run(client, settings: Settings, user_id: str) -> None:
    if not consume(client, settings, f"match_runs:{user_id}", 1, settings.matching_runs_per_user_per_day):
        raise RunLimitReached("daily_match_run_limit_reached")


def _open_jobs(client, user_id: str, limit: int) -> list[dict]:
    def page(start: int, end: int) -> list[dict]:
        return client.table("jobs").select(JOB_COLUMNS).eq("status", "open") \
            .or_(f"owner_user_id.is.null,owner_user_id.eq.{user_id}") \
            .order("first_seen_at", desc=True).range(start, end)

    if limit <= 1000:
        return page(0, limit - 1).execute().data or []
    return fetch_all(page, max_rows=limit)


def run_for_user(client, settings: Settings, user_id: str, *, provider=None) -> RunStats:
    """Scores the open jobs for one user and saves the result with its reasons."""
    started = time.perf_counter()
    stats = RunStats()

    items, waiting = confirmed_items(client, user_id)
    if not items and waiting:
        raise ProfileNeedsReview(waiting)
    preferences = preferences_for(client, user_id)
    profile = build_profile(items, preferences)

    model_id, info = embedding_model_id(client)
    profile_vector, embedded = ensure_profile_embedding(client, user_id, items, model_id)
    stats.profile_embedded = embedded

    jobs = _open_jobs(client, user_id, settings.matching_max_jobs_per_run)
    stats.jobs_considered = len(jobs)
    kept = [job for job in jobs if passes_filters(job, profile)]
    stats.jobs_filtered_out = len(jobs) - len(kept)

    ensure_role_families(client, settings, kept, provider=provider, stats=stats)

    vectors, embedded_count = ensure_job_embeddings(client, kept, model_id)
    stats.jobs_embedded = embedded_count

    short = shortlist(kept, profile, vectors, profile_vector, settings.matching_shortlist_size)
    # Fresher and internship postings are read in full first, whatever the
    # shortlist says: they are the ones this app is for.
    entry_level = [job for job in kept if job.get("experience_level") in ("fresher", "internship")]
    read_in_full = {job["id"] for job in entry_level} | {job["id"] for job in short}
    stats.shortlisted = len(read_in_full)

    rows: list[dict] = []
    results = []
    for job in kept:
        reqs = requirements_for(client, settings, job,
                                provider=provider if job["id"] in read_in_full else None, stats=stats)
        similarity = None
        if profile_vector and vectors.get(job["id"]):
            similarity = embeddings.similarity(profile_vector, vectors[job["id"]])
        result = score_job(job, reqs, profile, similarity, settings)
        results.append(result)
        rows.append({"user_id": user_id, "job_id": job["id"], "computed_at": _now(),
                     "embedding_model": info.label, **result.as_row()})

    if rows:
        for start in range(0, len(rows), 100):
            client.table("job_matches").upsert(rows[start:start + 100],
                                               on_conflict="user_id,job_id").execute()
    stats.jobs_scored = len(rows)
    stats.confidence = {level: sum(1 for r in results if r.confidence == level)
                        for level in ("high", "medium", "low")}
    stats.location_match = {kind: sum(1 for r in results if r.location_match == kind)
                            for kind in ("confirmed", "company_only", "none", "unknown")}
    stats.role_fit = {kind: sum(1 for r in results if r.role_fit == kind)
                      for kind in ("exact", "related", "unrelated", "unknown")}
    stats.seconds = round(time.perf_counter() - started, 2)
    logger.info("match_run_finished", extra={"count": stats.jobs_scored})
    return stats
