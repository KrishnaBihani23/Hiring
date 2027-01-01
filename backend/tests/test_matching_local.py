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
    # A run looks at the newest jobs only. Each test inserts its own, so they
    # are always in range, and the test does not slow down when the database
    # holds a lot of other rows.
    return Settings(_env_file=None, usage_namespace=ns, matching_shortlist_size=5,
                    matching_max_jobs_per_run=40)


@pytest.fixture
def db(ns):
    client = get_service_client()
    made: dict[str, list[str]] = {"jobs": []}
    yield client, made
    # Chunked: a single request with hundreds of ids in one `.in_()` filter
    # can build a URL past what the server accepts.
    for start in range(0, len(made["jobs"]), 200):
        batch = made["jobs"][start:start + 200]
        client.table("job_matches").delete().in_("job_id", batch).execute()
        client.table("job_embeddings").delete().in_("job_id", batch).execute()
        client.table("jobs").delete().in_("id", batch).execute()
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
    assert intern["weights"]["required_skills"] == 35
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


def test_fresher_jobs_are_read_in_full_and_others_only_if_shortlisted(db, settings, users, model_ready):
    """Every open fresher or internship posting is read in full, whatever the
    shortlist says; anything else is read only if it made the shortlist."""
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)

    # Descriptions no other test has read, so the requirements cache is cold
    # and a read really does reach the model.
    def fresh(key: str) -> dict:
        stamp = uuid.uuid4().hex[:8]
        return _job(client, made, key,
                    title=f"{JOBS[key]['title']} {stamp}",
                    description=JOBS[key]["description"] + f" Reference {stamp}.")

    entry = [fresh("ai_intern"), fresh("python_fresher")]
    senior = [fresh("lead_data_scientist"), fresh("backend_senior")]

    asked: list[str] = []

    class Fake:
        model = "fake-model"

        def complete_json(self, *, system, user, **kwargs):
            from app.llm.provider import LLMResult
            asked.append(user)
            if "<<<TITLES_START>>>" in user:
                return LLMResult(content={"roles": []}, model="fake-model")
            return LLMResult(content={"required_skills": [], "preferred_skills": [], "min_years": "",
                                      "max_years": "", "experience_source_text": "",
                                      "education": []},
                             model="fake-model", input_tokens=10, output_tokens=5)

    # A shortlist of nothing: only the entry-level postings may be read. Built
    # from the shared settings, so it keeps the same job cap - a plain
    # Settings(...) would default back to scanning the whole table.
    small = settings.model_copy(update={"matching_shortlist_size": 0})
    stats = matching.run_for_user(client, small, user_id, provider=Fake())
    # At least this test's own entry-level postings must be read in full; the
    # count may be higher because the shared table also holds other real
    # fresher/internship postings, which the rule reads in full too.
    assert stats.shortlisted >= len(entry)
    assert stats.jobs_scored >= 4, "every filtered job is still scored"

    read = [u for u in asked if "<<<JOB_START>>>" in u]
    for job in entry:
        assert any(job["title"] in u for u in read), f"{job['title']} should be read in full"
    for job in senior:
        assert not any(job["title"] in u for u in read), f"{job['title']} is not shortlisted"


def test_the_best_match_is_not_lost_past_row_1000(db, settings, users, model_ready):
    """PostgREST silently caps a single request at 1,000 rows no matter what
    `.limit()` asks for. `_open_jobs` must page past that, or a real match
    sorted after the 1,000th newest posting is never even fetched, let alone
    scored."""
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)

    from datetime import timedelta

    now = datetime.now(timezone.utc)
    # Filler jobs are in a city the profile did not ask for, so they are
    # dropped by passes_filters() before any embedding is computed - cheap to
    # insert in bulk, and they still count towards _open_jobs' own row cap,
    # which is exactly what is under test. Newer than the real match, so the
    # match sorts after row 1,000 under "newest first".
    filler_rows = [{
        "source": "schema_org", "external_id": f"filler-{uuid.uuid4().hex[:10]}",
        "company_name": "Fillerco", "status": "open",
        "title": "Store Associate", "description": "Retail store associate role.",
        "cities": ["bengaluru"], "location": "Bengaluru", "location_confirmed": True,
        "experience_level": None, "employment_type": "full_time", "is_remote": False,
        "first_seen_at": (now - timedelta(seconds=1)).isoformat(),
    } for _ in range(1050)]
    for start in range(0, len(filler_rows), 500):
        batch = filler_rows[start:start + 500]
        created = client.table("jobs").insert(batch).execute().data
        made["jobs"].extend(row["id"] for row in created)

    stamp = uuid.uuid4().hex[:8]
    match_job = _job(client, made, "ai_intern",
                      title=f"{JOBS['ai_intern']['title']} {stamp}",
                      first_seen_at=(now - timedelta(hours=1)).isoformat())

    big = settings.model_copy(update={"matching_max_jobs_per_run": 2000, "matching_shortlist_size": 0})

    class Fake:
        model = "fake-model"

        def complete_json(self, *, system, user, **kwargs):
            from app.llm.provider import LLMResult
            if "<<<TITLES_START>>>" in user:
                return LLMResult(content={"roles": []}, model="fake-model")
            return LLMResult(content={"required_skills": ["Python"], "preferred_skills": [],
                                      "min_years": "", "max_years": "", "experience_source_text": "",
                                      "education": []}, model="fake-model", input_tokens=10, output_tokens=5)

    stats = matching.run_for_user(client, big, user_id, provider=Fake())
    assert stats.jobs_considered >= 1051, "the filler rows past row 1,000 must still be fetched"

    row = client.table("job_matches").select("score").eq("user_id", user_id) \
        .eq("job_id", match_job["id"]).execute().data
    assert row, "the real match, sorted after row 1,000, must still be scored"
    assert row[0]["score"] > 0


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


# ------------------------------------------------------------ role families
def test_role_families_are_read_once_and_cached(db, settings, users, model_ready):
    """A title code can place needs no model; one it cannot is asked about
    once and the answer is kept for everybody."""
    client, made = db
    asked: list[str] = []

    class Fake:
        model = "fake"

        def complete_json(self, *, system, user, **kwargs):
            from app.llm.provider import LLMResult
            asked.append(user)
            return LLMResult(content={"roles": [{"title": "Lantern Wrangler", "family": "operations"}]},
                             model="fake", input_tokens=20, output_tokens=10)

    clear = _job(client, made, "backend_mid")
    odd = _job(client, made, "no_description", title="Lantern Wrangler")
    client.table("role_families").delete().eq("title_key", "lantern wrangler").execute()

    jobs = [dict(clear, role_family=None), dict(odd, role_family=None)]
    stats = matching.RunStats()
    matching.ensure_role_families(client, settings, jobs, provider=Fake(), stats=stats)

    assert jobs[0]["role_family"] == "backend" and stats.roles_from_code == 1
    assert jobs[1]["role_family"] == "operations" and stats.roles_from_llm == 1
    assert len(asked) == 1 and "Lantern Wrangler" in asked[0]
    # Only titles were sent, never the posting text.
    assert "description" not in asked[0].casefold()

    cached = client.table("role_families").select("family,source").eq("title_key", "lantern wrangler") \
        .execute().data
    assert cached and cached[0] == {"family": "operations", "source": "llm"}

    # A second pass asks nothing: code for one, the cache for the other.
    again = [dict(clear, role_family=None), dict(odd, role_family=None)]
    stats2 = matching.RunStats()
    matching.ensure_role_families(client, settings, again, provider=Fake(), stats=stats2)
    assert len(asked) == 1
    assert stats2.roles_from_cache == 1 and stats2.roles_from_llm == 0
    client.table("role_families").delete().eq("title_key", "lantern wrangler").execute()


def test_a_run_records_the_role_family_and_how_it_fits(db, settings, users, model_ready):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)                      # wants Python / AI work
    wanted = _job(client, made, "ai_intern")
    other = _job(client, made, "accounts_executive")

    matching.run_for_user(client, settings, user_id)
    rows = {r["job_id"]: r for r in client.table("job_matches").select("*").eq("user_id", user_id)
            .in_("job_id", [wanted["id"], other["id"]]).execute().data}
    assert rows[wanted["id"]]["role_family"] == "ai_ml"
    assert rows[wanted["id"]]["role_fit"] == "exact"
    assert rows[other["id"]]["role_family"] == "finance"
    assert rows[other["id"]]["role_fit"] == "unrelated"
    # The family is saved on the job too, so listing needs no join.
    saved = client.table("jobs").select("role_family").eq("id", wanted["id"]).execute().data[0]
    assert saved["role_family"] == "ai_ml"


# ------------------------------------------------------- what is recommended
def test_recommendations_ask_for_roles_before_guessing(db, settings, api, users, model_ready):
    client, made = db
    (user_id, headers), _ = users
    now = datetime.now(timezone.utc).isoformat()
    client.table("profile_items").insert({
        "user_id": user_id, "category": "skill", "data": {"name": "Python"}, "source": "user",
        "verified_status": "user_entered", "review_status": "confirmed", "confirmed_at": now}).execute()
    client.table("job_preferences").upsert({"user_id": user_id, "roles": [], "locations": ["Pune"],
                                            "work_modes": ["onsite"], "job_types": ["full_time"],
                                            "experience_level": "fresher"},
                                           on_conflict="user_id").execute()
    _job(client, made, "ai_intern")

    body = api.get("/matching/recommended", headers=headers).json()
    assert body["needs_roles"] is True
    assert body["recommended"] == [] and body["not_enough_details"] == []
    assert "roles" in (body["message"] or "").lower()


def test_recommendations_leave_out_unrelated_work_and_senior_roles(db, settings, api, users, model_ready):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id, "frontend_fresher")
    wanted = _job(client, made, "frontend_fresher")
    unrelated = _job(client, made, "accounts_executive")
    senior = _job(client, made, "backend_senior")
    matching.run_for_user(client, settings, user_id)

    body = api.get("/matching/recommended", headers=headers, params={"limit": 25, "min_score": 0}).json()
    shown = [m["job_id"] for m in body["recommended"]] + [m["job_id"] for m in body["not_enough_details"]]
    assert wanted["id"] in shown
    assert unrelated["id"] not in shown, "a different kind of work is never recommended"
    assert senior["id"] not in shown, "a senior role is never recommended to a fresher"
    assert body["families"] == ["frontend"]

    # They can still all be found through ordinary job search.
    found = api.get("/jobs", headers=headers, params={"limit": 100, "q": "Testco"}).json()
    assert {unrelated["id"], senior["id"]} <= {j["id"] for j in found}


def test_a_posting_without_requirements_goes_to_its_own_section(db, settings, api, users, model_ready):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id, "backend_3y")
    thin = _job(client, made, "no_description", title="Backend Developer")
    full = _job(client, made, "backend_mid")
    matching.run_for_user(client, settings, user_id)

    body = api.get("/matching/recommended", headers=headers, params={"limit": 25, "min_score": 0}).json()
    assert full["id"] in [m["job_id"] for m in body["recommended"]]
    assert thin["id"] in [m["job_id"] for m in body["not_enough_details"]]
    assert thin["id"] not in [m["job_id"] for m in body["recommended"]]


def test_recommendations_are_not_padded(db, settings, api, users, model_ready):
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id, "backend_3y")
    _job(client, made, "backend_mid")
    matching.run_for_user(client, settings, user_id)

    body = api.get("/matching/recommended", headers=headers,
                   params={"limit": 10, "min_score": 60}).json()
    assert len(body["recommended"]) < 10
    assert "not padded" in (body["message"] or "")
