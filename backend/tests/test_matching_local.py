"""Matching against LOCAL Supabase: a real run over real rows, the partial
location rule, per-user privacy and the daily run limit.

Skipped (not passed) when the test Supabase stack is not running."""

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import app.core.security as security
from app.core.config import Settings
from app.core.supabase_client import get_service_client
from app.main import app
from app.matching import service as matching
from tests.local_supabase import SKIP_REASON, create_user, delete_user, local_supabase_available

pytestmark = pytest.mark.skipif(not local_supabase_available(), reason=SKIP_REASON)

DOMAIN = "matchco.test"
DESCRIPTION = (
    "We are hiring a backend developer for our Pune team. You will build REST APIs with Python "
    "and FastAPI, use PostgreSQL, and write tests. Freshers are welcome to apply; we will train "
    "you on Docker and on our deployment tools over the first few months of the role."
)


@pytest.fixture
def ns():
    return f"test-{uuid.uuid4().hex[:8]}:"


@pytest.fixture
def settings(ns):
    return Settings(_env_file=None, usage_namespace=ns)


@pytest.fixture
def db(ns):
    client = get_service_client()
    made: dict[str, list[str]] = {"jobs": [], "companies": []}
    yield client, made
    if made["jobs"]:
        client.table("job_matches").delete().in_("job_id", made["jobs"]).execute()
        client.table("jobs").delete().in_("id", made["jobs"]).execute()
    for company_id in made["companies"]:
        client.table("companies").delete().eq("id", company_id).execute()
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


def _job(client, made, **over) -> dict:
    row = {"source": "schema_org", "external_id": f"match-{uuid.uuid4().hex[:10]}",
           "title": "Backend Developer", "description": DESCRIPTION, "company_name": "Matchco",
           "cities": ["pune"], "location": "Pune, India", "location_confirmed": True,
           "experience_level": "fresher", "experience_evidence": "Freshers are welcome",
           "employment_type": "full_time", "status": "open"}
    row.update(over)
    created = client.table("jobs").insert(row).execute().data[0]
    made["jobs"].append(created["id"])
    return created


def _profile(client, user_id: str) -> None:
    client.table("profile_items").insert([
        {"user_id": user_id, "category": "skill", "data": {"name": name}, "source": "user",
         "verified_status": "user_entered", "review_status": "confirmed",
         "confirmed_at": datetime.now(timezone.utc).isoformat()}
        for name in ("Python", "FastAPI", "PostgreSQL", "Docker")
    ]).execute()
    client.table("job_preferences").upsert({
        "user_id": user_id, "roles": ["Backend Developer"], "locations": ["Pune"],
        "work_modes": ["onsite"], "job_types": ["full_time"], "experience_level": "fresher",
    }, on_conflict="user_id").execute()


def test_a_run_scores_real_jobs_and_saves_why(db, settings, users):
    client, made = db
    (user_id, _), _ = users
    _profile(client, user_id)
    stated = _job(client, made)

    summary = matching.run_for_user(client, settings, user_id)
    assert summary["jobs_scored"] > 0 and summary["has_profile"] and summary["has_preferences"]

    row = client.table("job_matches").select("*").eq("user_id", user_id) \
        .eq("job_id", stated["id"]).execute().data[0]
    assert row["score"] >= 90 and row["confidence"] == "high"
    assert row["location_match"] == "confirmed" and row["missing_information"] == []
    parts = {r["part"]: r for r in row["reasons"]}
    assert set(parts) == {"skills", "role", "location", "experience", "job_type"}
    assert set(parts["skills"]["evidence"]) == {"Python", "FastAPI", "PostgreSQL", "Docker"}

    # Running again updates the same row instead of adding another.
    matching.run_for_user(client, settings, user_id)
    again = client.table("job_matches").select("id").eq("user_id", user_id) \
        .eq("job_id", stated["id"]).execute().data
    assert len(again) == 1


def test_a_job_with_no_stated_location_is_only_a_partial_match(db, settings, api, users):
    """The company is in Pune, the posting is not: a lower score, lower
    confidence, the reason said plainly, and never counted as confirmed."""
    client, made = db
    (user_id, headers), _ = users
    _profile(client, user_id)
    stated = _job(client, made)
    unstated = _job(client, made, location=None, location_confirmed=False, locations=[])

    matching.run_for_user(client, settings, user_id)
    rows = {r["job_id"]: r for r in client.table("job_matches").select("*")
            .eq("user_id", user_id).in_("job_id", [stated["id"], unstated["id"]]).execute().data}
    partial, full = rows[unstated["id"]], rows[stated["id"]]

    assert partial["location_match"] == "company_only"
    assert partial["score"] < full["score"]
    assert partial["confidence"] != "high"
    assert any("not mentioned" in line for line in partial["missing_information"])
    location = next(r for r in partial["reasons"] if r["part"] == "location")
    assert location["score"] == 0.5 and "not mentioned" in location["detail"]

    # The API can list the partial ones on their own, and they are never
    # returned under the confirmed filter.
    listed = api.get("/matching/matches", headers=headers,
                     params={"location_match": "company_only", "limit": 100}).json()
    assert unstated["id"] in [m["job_id"] for m in listed]
    confirmed = api.get("/matching/matches", headers=headers,
                        params={"location_match": "confirmed", "limit": 100}).json()
    assert unstated["id"] not in [m["job_id"] for m in confirmed]


def test_one_user_never_sees_another_users_matches(db, settings, api, users):
    client, made = db
    (a_id, a), (b_id, b) = users
    _profile(client, a_id)
    job = _job(client, made)
    matching.run_for_user(client, settings, a_id)

    assert api.get("/matching/matches", headers=b, params={"limit": 100}).json() == []
    mine = api.get("/matching/matches", headers=a, params={"limit": 100}).json()
    assert job["id"] in [m["job_id"] for m in mine]
    assert all(m["user_id"] == a_id for m in mine)
    assert api.get("/matching/matches").status_code == 401


def test_a_user_cannot_run_matching_without_end(db, settings, users):
    client, _ = db
    (user_id, _), _ = users
    small = Settings(_env_file=None, usage_namespace=settings.usage_namespace,
                     matching_runs_per_user_per_day=2)
    matching.claim_run(client, small, user_id)
    matching.claim_run(client, small, user_id)
    with pytest.raises(matching.RunLimitReached):
        matching.claim_run(client, small, user_id)
    # The limit is per person: someone else is unaffected.
    matching.claim_run(client, small, users[1][0])
