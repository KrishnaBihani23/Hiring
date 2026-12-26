"""Matching against LOCAL Supabase, with the real embedding model: embeddings
reused rather than recomputed, the requirements cache, the model registry, the
background rescoring queue, "not interested", and one user never reaching
another's matches.

Skipped (not passed) when the test Supabase stack is not running."""

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import app.core.security as security
from app.core.config import Settings
from app.core.supabase_client import get_service_client
from app.main import app
from app.matching import embeddings
from app.matching import service as matching
from app.matching.requirements import description_hash
from app.matching import tasks as matching_tasks
from tests.local_supabase import SKIP_REASON, create_user, delete_user, local_supabase_available
from tests.matching_fixtures import JOBS, PROFILES

pytestmark = pytest.mark.skipif(not local_supabase_available(), reason=SKIP_REASON)


@pytest.fixture(scope="module")
def model_ready():
    """Loads the embedding model once for the whole module."""
    try:
        embeddings.embed(["warm up"])
    except embeddings.EmbeddingUnavailable as exc:
        pytest.skip(f"embedding model not available: {exc}")
    return True


@pytest.fixture
def ns():
    return f"test-{uuid.uuid4().hex[:8]}:"


@pytest.fixture
def settings(ns):
    return Settings(_env_file=None, usage_namespace=ns, matching_shortlist_size=5)


@pytest.fixture
def db(ns):
    client = get_service_client()
    made: dict[str, list[str]] = {"jobs": []}
    yield client, made
    if made["jobs"]:
        client.table("job_matches").delete().in_("job_id", made["jobs"]).execute()
        client.table("job_embeddings").delete().in_("job_id", made["jobs"]).execute()
        client.table("jobs").delete().in_("id", made["jobs"]).execute()
    client.table("service_usage").delete().like("kind", f"{ns}%").execute()


@pytest.fixture
def api():
    app.dependency_overrides.clear()
    security._jwks_client = None
    with TestClient(app) as client:
        yield client


@pytest.fixture
def users():
    made = [create_user(), create_user()]
    yield [(uid, {"Authorization": f"Bearer {token}"}) for uid, token in made]
    for uid, _ in made:
        delete_user(uid)


def requirement_hash(posting: dict) -> str:
    return description_hash(f"{posting['title']}\n{posting.get('description') or ''}")


def _job(client, made, key: str, **over) -> dict:
    row = {"source": "schema_org", "external_id": f"match-{uuid.uuid4().hex[:10]}",
           "company_name": "Testco", "status": "open", **JOBS[key]}
    row.pop("department", None)
    row.update(over)
    created = client.table("jobs").insert(row).execute().data[0]
    made["jobs"].append(created["id"])
    return created


def _profile(client, user_id: str, key: str = "python_ai_fresher", *, confirmed: bool = True) -> None:
    """Seeds a profile.

    Confirmed profiles are entered by the user, which is what "confirmed or
    entered" covers. An unconfirmed profile has to come from a resume, because
    that is the only way an item can be waiting for review.
    """
    spec = PROFILES[key]
    now = datetime.now(timezone.utc).isoformat()
    rows = []
    if confirmed:
        for item in spec["items"]:
            rows.append({"user_id": user_id, "category": item["category"], "data": item["data"],
                         "source": "user", "verified_status": "user_entered",
                         "review_status": "confirmed", "confirmed_at": now})
    else:
        resume = client.table("resumes").insert({
            "user_id": user_id, "file_path": f"{user_id}/unreviewed.pdf",
            "file_name": "unreviewed.pdf", "status": "needs_review"}).execute().data[0]
        for item in spec["items"]:
            # A resume item always carries the exact words it came from.
            quote = str(item["data"].get("name") or item["data"].get("degree") or "item")
            rows.append({"user_id": user_id, "resume_id": resume["id"], "category": item["category"],
                         "data": item["data"], "source": "resume", "source_text": quote,
                         "verified_status": "verified", "review_status": "needs_review"})
    client.table("profile_items").insert(rows).execute()
    client.table("job_preferences").upsert({"user_id": user_id, **spec["preferences"]},
                                           on_conflict="user_id").execute()


def _queued(client, user_id: str) -> bool:
    return bool(client.table("match_queue").select("user_id").eq("user_id", user_id).execute().data)


def _drain(client, settings, user_id: str) -> bool:
    """Works the queue until this user's row is gone.

    The queue is shared and the worker claims the oldest few rows at a time, so
    other users can be ahead in the line; the round count is taken from how
    long the line actually is.
    """
    waiting = len(client.table("match_queue").select("user_id").execute().data or [])
    batch = max(settings.matching_queue_batch, 1)
    settings = settings.model_copy(update={"matching_queue_batch": max(batch, 25)})
    for _ in range(waiting // 25 + 4):
        if not _queued(client, user_id):
            return True
        if not matching_tasks.process_queue(client, settings):
            break
    return not _queued(client, user_id)


def _clear_queue(client, user_id: str) -> None:
    client.table("match_queue").delete().eq("user_id", user_id).execute()


# ---------------------------------------------------------------- a real run
def test_a_run_scores_real_rows_and_keeps_its_reasons(db, settings, users, model_ready):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    good = _job(client, made, "ai_intern")
    bad = _job(client, made, "lead_data_scientist")

    stats = matching.run_for_user(client, settings, user_id)
    assert stats.jobs_scored > 0 and stats.seconds >= 0
    assert stats.profile_embedded is True

    rows = {r["job_id"]: r for r in client.table("job_matches").select("*")
            .eq("user_id", user_id).in_("job_id", [good["id"], bad["id"]]).execute().data}
    intern, senior = rows[good["id"]], rows[bad["id"]]

    assert intern["score"] > senior["score"]
    assert intern["confidence"] == "high" and intern["location_match"] == "confirmed"
    assert {s["name"] for s in intern["matching_skills"]} >= {"Python", "Machine Learning"}
    assert all(s["profile_item_id"] for s in intern["matching_skills"])
    assert intern["embedding_model"].startswith(embeddings.MODEL_NAME)
    assert intern["semantic_similarity"] is not None
    assert intern["weights"]["required_skills"] == 40
    # The eight-year role is held down by the experience gap.
    assert senior["score"] <= settings.matching_experience_mismatch_cap
    assert "8+ years" in senior["experience_fit"]


def test_the_model_in_use_is_recorded_with_its_licence(db, settings, users, model_ready):
    client, _ = db
    model_id, info = matching.embedding_model_id(client)
    row = client.table("embedding_models").select("*").eq("id", model_id).execute().data[0]
    assert row["name"] == embeddings.MODEL_NAME
    assert row["dimensions"] == 384 and row["licence"] == "mit"
    assert row["version"] == info.version
    # Asking again reuses the row rather than adding another.
    again, _ = matching.embedding_model_id(client)
    assert again == model_id


def test_only_new_or_changed_jobs_and_profiles_are_embedded(db, settings, users, model_ready):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    posting = _job(client, made, "python_fresher")

    first = matching.run_for_user(client, settings, user_id)
    assert first.jobs_embedded >= 1 and first.profile_embedded is True

    second = matching.run_for_user(client, settings, user_id)
    assert second.jobs_embedded == 0, "unchanged jobs must not be embedded again"
    assert second.profile_embedded is False, "an unchanged profile must not be embedded again"

    # Changing the job text makes exactly that job due again.
    client.table("jobs").update({"description": JOBS["python_fresher"]["description"] + " Also Redis."}) \
        .eq("id", posting["id"]).execute()
    third = matching.run_for_user(client, settings, user_id)
    assert third.jobs_embedded == 1


def test_requirements_are_read_once_and_then_cached(db, settings, users, model_ready):
    """Two users scoring the same posting read its requirements once."""
    client, made = db
    (a_id, _), (b_id, _) = users
    _profile(client, a_id)
    _profile(client, b_id, "python_ai_fresher")
    # A description no other test has read, so the cache starts empty for it.
    unique = JOBS["python_fresher"]["description"] + f" Reference {uuid.uuid4().hex}."
    posting = _job(client, made, "python_fresher", description=unique)

    first = matching.run_for_user(client, settings, a_id)
    assert first.read_by_code >= 1, "the first run must read the posting itself"

    cached = client.table("job_requirements").select("description_hash,extracted_by").execute().data
    assert cached, "the reading is kept"

    # The second user scores the same posting: it comes from the cache.
    second = matching.run_for_user(client, settings, b_id)
    assert second.read_from_cache >= 1
    assert second.read_by_llm == 0 and second.read_by_code == 0
    client.table("job_requirements").delete().eq(
        "description_hash", requirement_hash(posting)).execute()


def test_the_model_is_only_asked_for_shortlisted_jobs(db, settings, users, model_ready):
    """With a shortlist of one, only one posting may reach the model."""
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    for key in ("ai_intern", "python_fresher", "accounts_executive", "frontend_fresher"):
        _job(client, made, key)

    asked: list[str] = []

    class Fake:
        model = "fake-model"

        def complete_json(self, *, system, user, **kwargs):
            from app.llm.provider import LLMResult
            asked.append(user)
            return LLMResult(content={"required_skills": [], "preferred_skills": [], "min_years": None,
                                      "max_years": None, "experience_source_text": None,
                                      "education": []},
                             model="fake-model", input_tokens=10, output_tokens=5)

    small = Settings(_env_file=None, usage_namespace=settings.usage_namespace, matching_shortlist_size=1)
    stats = matching.run_for_user(client, small, user_id, provider=Fake())
    assert stats.shortlisted == 1
    assert len(asked) <= 1, "only the shortlist may be read by the model"
    assert stats.jobs_scored >= 4, "every filtered job is still scored"


def test_a_profile_waiting_for_review_is_not_scored(db, settings, users, model_ready):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id, confirmed=False)
    _job(client, made, "ai_intern")

    with pytest.raises(matching.ProfileNeedsReview) as raised:
        matching.run_for_user(client, settings, user_id)
    assert raised.value.waiting == len(PROFILES["python_ai_fresher"]["items"])
    assert client.table("job_matches").select("id").eq("user_id", user_id).execute().data == []


def test_the_api_asks_the_user_to_review_an_unconfirmed_profile(db, settings, api, users, model_ready):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id, confirmed=False)
    _job(client, made, "ai_intern")

    response = api.post("/matching/run", headers=headers)
    assert response.status_code == 409
    assert "review" in response.json()["error"]["message"].lower()
    assert client.table("job_matches").select("id").eq("user_id", user_id).execute().data == []


# ------------------------------------------------------- background updates
def test_a_profile_change_queues_a_rescore(db, settings, users, model_ready):
    client, made = db
    (user_id, _), _ = users
    _clear_queue(client, user_id)
    _profile(client, user_id)

    queued = client.table("match_queue").select("*").eq("user_id", user_id).execute().data
    assert queued and queued[0]["reason"] in ("profile_changed", "preferences_changed")


def test_a_job_change_queues_everyone_with_preferences(db, settings, users, model_ready):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    _clear_queue(client, user_id)

    _job(client, made, "python_fresher")
    queued = client.table("match_queue").select("*").eq("user_id", user_id).execute().data
    assert queued and queued[0]["reason"] == "jobs_changed"


def test_the_worker_drains_the_queue_and_writes_scores(db, settings, users, model_ready):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    posting = _job(client, made, "ai_intern")
    client.table("job_matches").delete().eq("user_id", user_id).execute()
    client.rpc("queue_match_refresh", {"p_user_id": user_id, "p_reason": "test"}).execute()

    assert _drain(client, settings, user_id), "the queue must empty"
    saved = client.table("job_matches").select("score").eq("user_id", user_id) \
        .eq("job_id", posting["id"]).execute().data
    assert saved and saved[0]["score"] > 0


def test_an_unreviewed_profile_leaves_the_queue_instead_of_retrying(db, settings, users, model_ready):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id, confirmed=False)
    client.rpc("queue_match_refresh", {"p_user_id": user_id, "p_reason": "test"}).execute()

    assert _drain(client, settings, user_id), "an unreviewable profile must leave the queue"
    assert client.table("job_matches").select("id").eq("user_id", user_id).execute().data == []


# ------------------------------------------------------------- the API
def test_matches_are_private_to_one_user(db, settings, api, users, model_ready):
    client, made = db
    (a_id, a), (b_id, b) = users
    _profile(client, a_id)
    posting = _job(client, made, "ai_intern")
    matching.run_for_user(client, settings, a_id)

    mine = api.get("/matching/matches", headers=a, params={"limit": 100}).json()
    assert posting["id"] in [m["job_id"] for m in mine]
    assert all(m["user_id"] == a_id for m in mine)
    assert all(m["score_meaning"].startswith("This score is how well") for m in mine)

    assert api.get("/matching/matches", headers=b, params={"limit": 100}).json() == []
    assert api.get("/matching/job-matches", headers=b).json() == []
    assert api.get("/matching/matches").status_code == 401

    # One user cannot mark another user's match, nor reach it by job id.
    assert api.post(f"/matching/not-interested/{posting['id']}", headers=b).status_code == 404
    assert api.post(f"/matching/not-interested/{posting['id']}", headers=a).status_code == 204
    after = client.table("job_matches").select("not_interested").eq("user_id", a_id) \
        .eq("job_id", posting["id"]).execute().data[0]
    assert after["not_interested"] is True


def test_not_interested_hides_a_job_until_it_is_undone(db, settings, api, users, model_ready):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    posting = _job(client, made, "ai_intern")
    matching.run_for_user(client, settings, user_id)

    def ids(**params):
        return [m["job_id"] for m in api.get("/matching/matches", headers=headers,
                                             params={"limit": 100, **params}).json()]

    assert posting["id"] in ids()
    api.post(f"/matching/not-interested/{posting['id']}", headers=headers)
    assert posting["id"] not in ids()
    assert posting["id"] in ids(include_not_interested="true")
    api.delete(f"/matching/not-interested/{posting['id']}", headers=headers)
    assert posting["id"] in ids()


def test_the_api_filters_by_score_confidence_and_location(db, settings, api, users, model_ready):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    good = _job(client, made, "ai_intern")
    unstated = _job(client, made, "pune_company_only")
    matching.run_for_user(client, settings, user_id)

    def ids(**params):
        return [m["job_id"] for m in api.get("/matching/matches", headers=headers,
                                             params={"limit": 100, **params}).json()]

    assert good["id"] in ids(min_score=70)
    assert good["id"] in ids(confidence="high")
    assert unstated["id"] in ids(location_match="company_only")
    assert unstated["id"] not in ids(location_match="confirmed")
    assert good["id"] not in ids(location_match="company_only")


def test_deleting_a_user_with_a_profile_still_works(db, settings, model_ready):
    """Deleting a user cascades to their profile, which fires the rescore
    trigger. The trigger must not queue the user it is losing, or the delete
    itself fails."""
    import httpx

    from tests.local_supabase import LOCAL_SUPABASE_URL, service_headers

    client, _ = db
    user_id, _ = create_user()
    _profile(client, user_id)
    assert _queued(client, user_id), "a new profile queues a rescore"

    response = httpx.delete(f"{LOCAL_SUPABASE_URL}/auth/v1/admin/users/{user_id}",
                            headers=service_headers(), timeout=20)
    assert response.status_code in (200, 204), response.text
    assert not _queued(client, user_id)
    assert client.table("profile_items").select("id").eq("user_id", user_id).execute().data == []
