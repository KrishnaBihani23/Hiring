"""The application tracker against LOCAL Supabase: duplicates, the history
nobody can rewrite, dates in Indian time, documents linked, and one user never
reaching another's applications.

Skipped (not passed) when the test Supabase stack is not running."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.core.security as security
from app.applications import service
from app.core.supabase_client import get_service_client
from app.main import app
from tests.local_supabase import SKIP_REASON, create_user, delete_user, local_supabase_available

pytestmark = pytest.mark.skipif(not local_supabase_available(), reason=SKIP_REASON)


@pytest.fixture
def db():
    client = get_service_client()
    made: dict[str, list[str]] = {"jobs": []}
    yield client, made
    if made["jobs"]:
        client.table("applications").delete().in_("job_id", made["jobs"]).execute()
        client.table("jobs").delete().in_("id", made["jobs"]).execute()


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
    row = {"source": "greenhouse", "external_id": f"app-{uuid.uuid4().hex[:10]}",
           "title": "Backend Developer", "company_name": "Testco", "status": "open",
           "cities": ["pune"], "location": "Pune, India", "location_confirmed": True,
           "description": "Build things with Python.", "apply_url": "https://testco.test/apply",
           "employment_type": "full_time"}
    row.update(over)
    created = client.table("jobs").insert(row).execute().data[0]
    made["jobs"].append(created["id"])
    return created


# ----------------------------------------------------------- adding
def test_an_application_keeps_the_job_as_it_was(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)

    created = api.post("/applications", headers=headers, json={"job_id": job["id"]})
    assert created.status_code == 201, created.text
    row = created.json()
    assert row["status"] == "saved" and row["source"] == "job"
    assert row["job_title"] == "Backend Developer" and row["company_name"] == "Testco"
    assert row["job_snapshot"]["title"] == "Backend Developer"
    assert row["job_snapshot"]["job_id"] == job["id"]

    # The posting closes and its title changes: the record does not. A closed
    # job must carry a closed_at, which is the app's own rule.
    from datetime import datetime, timezone
    client.table("jobs").update({"status": "closed", "title": "Something else",
                                 "closed_at": datetime.now(timezone.utc).isoformat()}) \
        .eq("id", job["id"]).execute()
    after = api.get(f"/applications/{row['id']}", headers=headers).json()
    assert after["job_title"] == "Backend Developer"
    assert after["job_snapshot"]["title"] == "Backend Developer"


def test_the_same_job_cannot_be_added_twice(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)

    first = api.post("/applications", headers=headers, json={"job_id": job["id"]})
    assert first.status_code == 201
    again = api.post("/applications", headers=headers, json={"job_id": job["id"]})
    assert again.status_code == 409
    assert "already" in again.json()["error"]["message"].lower()
    assert len(api.get("/applications", headers=headers).json()) == 1

    # The other user may still track the same job.
    _, (other_id, other) = users
    assert api.post("/applications", headers=other, json={"job_id": job["id"]}).status_code == 201


def test_an_application_can_be_added_by_hand_or_for_a_company(db, api, users):
    client, made = db
    (user_id, headers), _ = users

    by_hand = api.post("/applications", headers=headers,
                       json={"job_title": "Data Analyst", "company_name": "Someco",
                             "job_url": "https://someco.test/careers"})
    assert by_hand.status_code == 201
    assert by_hand.json()["source"] == "manual"
    assert by_hand.json()["job_snapshot"]["entered_by_user"] is True

    # A title is the one thing it cannot do without.
    assert api.post("/applications", headers=headers, json={"company_name": "Someco"}).status_code == 422
    client.table("applications").delete().eq("user_id", user_id).execute()


def test_adding_a_job_that_is_not_visible_is_refused(db, api, users):
    client, made = db
    (a_id, a), (b_id, b) = users
    private = _job(client, made, owner_user_id=b_id, source="user_pasted",
                   description="A job B pasted, private to B.")
    assert api.post("/applications", headers=a, json={"job_id": private["id"]}).status_code == 404


# ----------------------------------------------------------- history
def test_every_status_change_is_recorded_and_cannot_be_rewritten(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)
    row = api.post("/applications", headers=headers,
                   json={"job_id": job["id"], "status": "saved"}).json()

    api.patch(f"/applications/{row['id']}", headers=headers, json={"status": "preparing"})
    api.patch(f"/applications/{row['id']}", headers=headers, json={"status": "applied"})
    events = api.get(f"/applications/{row['id']}/events", headers=headers).json()

    kinds = [(e["event_type"], e["from_status"], e["to_status"]) for e in events]
    assert kinds[0] == ("created", None, "saved")
    assert ("status_changed", "saved", "preparing") in kinds
    assert ("status_changed", "preparing", "applied") in kinds

    # A user has no way to change or remove their own history.
    token = headers["Authorization"].split(" ", 1)[1]
    from tests.local_supabase import LOCAL_SUPABASE_URL, rest_headers
    import httpx
    event_id = events[0]["id"]
    patched = httpx.patch(f"{LOCAL_SUPABASE_URL}/rest/v1/application_events?id=eq.{event_id}",
                          headers=rest_headers(token), json={"to_status": "offer"}, timeout=20)
    deleted = httpx.delete(f"{LOCAL_SUPABASE_URL}/rest/v1/application_events?id=eq.{event_id}",
                           headers=rest_headers(token), timeout=20)
    still = client.table("application_events").select("to_status").eq("id", event_id).execute().data
    assert still and still[0]["to_status"] == "saved", (patched.status_code, deleted.status_code)


def test_the_history_goes_when_the_application_goes(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)
    row = api.post("/applications", headers=headers, json={"job_id": job["id"]}).json()
    assert client.table("application_events").select("id") \
        .eq("application_id", row["id"]).execute().data

    assert api.delete(f"/applications/{row['id']}", headers=headers).status_code == 204
    assert client.table("application_events").select("id") \
        .eq("application_id", row["id"]).execute().data == []


def test_the_history_goes_when_the_account_goes(db, api):
    client, made = db
    user_id, token = create_user()
    headers = {"Authorization": f"Bearer {token}"}
    job = _job(client, made)
    api.post("/applications", headers=headers, json={"job_id": job["id"]})
    assert client.table("application_events").select("id").eq("user_id", user_id).execute().data

    delete_user(user_id)
    assert client.table("application_events").select("id").eq("user_id", user_id).execute().data == []
    assert client.table("applications").select("id").eq("user_id", user_id).execute().data == []


# ------------------------------------------------------------- dates
def test_applying_fills_todays_indian_date(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)
    row = api.post("/applications", headers=headers,
                   json={"job_id": job["id"], "status": "applied"}).json()
    assert row["applied_on"] == service.today_ist().isoformat()


def test_dates_and_an_interview_time_are_saved_and_read_back(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)
    row = api.post("/applications", headers=headers, json={"job_id": job["id"]}).json()

    # 00:30 on the 29th in India is 19:00 on the 28th in UTC.
    updated = api.patch(f"/applications/{row['id']}", headers=headers, json={
        "deadline_on": "2027-01-15", "follow_up_on": "2027-01-05",
        "interview_at": "2027-01-10T00:30:00+05:30"}).json()
    assert updated["deadline_on"] == "2027-01-15"
    assert updated["follow_up_on"] == "2027-01-05"
    assert service.to_ist(updated["interview_at"]).strftime("%Y-%m-%d %H:%M") == "2027-01-10 00:30"
    assert "reminder_set" in {e["event_type"] for e in updated["events"]}


def test_the_summary_counts_and_lists_what_is_coming(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    soon = service.today_ist() + timedelta(days=2)
    job_one = _job(client, made)
    job_two = _job(client, made, title="Data Analyst")
    one = api.post("/applications", headers=headers,
                   json={"job_id": job_one["id"], "status": "interview"}).json()
    api.patch(f"/applications/{one['id']}", headers=headers,
              json={"interview_at": f"{soon}T11:00:00+05:30"})
    two = api.post("/applications", headers=headers,
                   json={"job_id": job_two["id"], "status": "applied"}).json()
    api.patch(f"/applications/{two['id']}", headers=headers,
              json={"follow_up_on": (service.today_ist() - timedelta(days=2)).isoformat()})

    summary = api.get("/applications/summary", headers=headers).json()
    assert summary["total"] == 2 and summary["active"] == 2 and summary["closed"] == 0
    assert summary["by_status"]["interview"] == 1 and summary["by_status"]["applied"] == 1
    assert [a["id"] for a in summary["interviews"]] == [one["id"]]
    assert [a["id"] for a in summary["overdue"]] == [two["id"]]
    assert summary["today_ist"] == service.today_ist().isoformat()
    assert len(summary["statuses"]) == 10


# --------------------------------------------------------- documents
def test_only_this_users_own_document_can_be_linked(db, api, users):
    client, made = db
    (a_id, a), (b_id, b) = users
    job = _job(client, made)
    row = api.post("/applications", headers=a, json={"job_id": job["id"]}).json()

    mine = client.table("generated_documents").insert({
        "user_id": a_id, "document_type": "resume", "title": "Mine",
        "blocks": [{"text": "x", "origin": "code"}]}).execute().data[0]
    theirs = client.table("generated_documents").insert({
        "user_id": b_id, "document_type": "resume", "title": "Theirs",
        "blocks": [{"text": "x", "origin": "code"}]}).execute().data[0]

    ok = api.patch(f"/applications/{row['id']}", headers=a,
                   json={"resume_document_id": mine["id"]})
    assert ok.status_code == 200 and ok.json()["resume_document_id"] == mine["id"]
    assert "document_linked" in {e["event_type"] for e in ok.json()["events"]}

    refused = api.patch(f"/applications/{row['id']}", headers=a,
                        json={"resume_document_id": theirs["id"]})
    assert refused.status_code == 404

    # Deleting the document clears only the link, and leaves the application.
    client.table("generated_documents").delete().in_("id", [mine["id"], theirs["id"]]).execute()
    after = api.get(f"/applications/{row['id']}", headers=a).json()
    assert after["resume_document_id"] is None and after["user_id"] == a_id


# ------------------------------------------------------- other users
def test_one_user_cannot_reach_another_users_applications(db, api, users):
    client, made = db
    (a_id, a), (b_id, b) = users
    job = _job(client, made)
    row = api.post("/applications", headers=a, json={"job_id": job["id"]}).json()

    assert api.get("/applications", headers=b).json() == []
    assert api.get(f"/applications/{row['id']}", headers=b).status_code == 404
    assert api.get(f"/applications/{row['id']}/events", headers=b).status_code == 404
    assert api.patch(f"/applications/{row['id']}", headers=b, json={"status": "offer"}).status_code == 404
    assert api.delete(f"/applications/{row['id']}", headers=b).status_code == 404
    assert api.get("/applications").status_code == 401
    assert api.get(f"/applications/{row['id']}", headers=a).json()["status"] == "saved"


def test_asking_whether_a_job_is_tracked(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    job = _job(client, made)
    assert api.get(f"/applications/for-job/{job['id']}", headers=headers).json() is None
    api.post("/applications", headers=headers, json={"job_id": job["id"]})
    found = api.get(f"/applications/for-job/{job['id']}", headers=headers).json()
    assert found and found["job_id"] == job["id"]


def test_search_and_status_filters(db, api, users):
    client, made = db
    (user_id, headers), _ = users
    one = _job(client, made, title="Backend Developer", company_name="Alphaco")
    two = _job(client, made, title="Data Analyst", company_name="Betaco")
    api.post("/applications", headers=headers, json={"job_id": one["id"], "status": "applied"})
    api.post("/applications", headers=headers, json={"job_id": two["id"], "status": "interview"})

    def titles(**params):
        return {a["job_title"] for a in
                api.get("/applications", headers=headers, params=params).json()}

    assert titles() == {"Backend Developer", "Data Analyst"}
    assert titles(status="applied") == {"Backend Developer"}
    assert titles(status="interview,offer") == {"Data Analyst"}
    assert titles(q="Betaco") == {"Data Analyst"}
    assert titles(q="backend") == {"Backend Developer"}
    assert api.get("/applications", headers=headers, params={"status": "nonsense"}).status_code == 422
