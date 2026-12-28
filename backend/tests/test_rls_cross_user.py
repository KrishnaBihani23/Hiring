"""Cross-user access tests against a REAL local Supabase instance (RLS is
enforced by Postgres itself; it cannot be meaningfully faked with SQLite
or a mock).

Requires `supabase start` (Docker) running locally with these migrations
applied. If it is not reachable, every test in this module is SKIPPED,
not passed - check the skip reason to see why.

Links between rows (application_events -> applications, generated_documents
-> resumes/applications/jobs, applications -> generated_documents,
profile_items -> resumes/profile_items, any row -> a private job) are covered
in section 3, including that even the service role cannot create a cross-user
link (migration 0010 uses composite foreign keys and a trigger).
"""

import uuid

import httpx
import pytest

LOCAL_SUPABASE_URL = "http://127.0.0.1:54321"
HEALTH_URL = f"{LOCAL_SUPABASE_URL}/auth/v1/health"

# Standard Supabase CLI local-dev demo keys. Public and identical for every
# local instance - never used against a real project. See supabase/config.toml.
LOCAL_ANON_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpc3MiOiJzdXBhYmFzZS1kZW1vIiwicm9sZSI6ImFub24iLCJleHAiOjE5ODM4MTI5OTZ9."
    "CRXP1A7WOeoJeXxjNni43kdQwgnWNReilDMblYTn_I0"
)
LOCAL_SERVICE_ROLE_KEY = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpc3MiOiJzdXBhYmFzZS1kZW1vIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImV4cCI6MTk4MzgxMjk5Nn0."
    "EGIM96RAZx35lJzdJsyH-qQwv8Hdp7fsn3W0YpN81IU"
)


def _local_supabase_available() -> bool:
    try:
        response = httpx.get(HEALTH_URL, timeout=1.5)
        return response.status_code < 500
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(
    not _local_supabase_available(),
    reason=(
        "Local Supabase is not reachable at 127.0.0.1:54321. "
        "Start Docker Desktop, then run `supabase start` in the project root, "
        "and re-run tests to exercise real RLS/storage cross-user checks."
    ),
)

ALL_USER_TABLES = [
    "profiles",
    "resumes",
    "job_matches",
    "generated_documents",
    "applications",
    "application_events",
    "profile_items",
    "resume_texts",
    "job_preferences",
    "llm_usage",
]
ALL_TABLES = ALL_USER_TABLES + ["jobs", "companies", "company_contacts"]

MINIMAL_PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"


def _service_upload(path: str, content: bytes = MINIMAL_PDF) -> None:
    resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{path}",
        headers={"apikey": LOCAL_SERVICE_ROLE_KEY, "Authorization": f"Bearer {LOCAL_SERVICE_ROLE_KEY}",
                 "Content-Type": "application/pdf"},
        content=content,
        timeout=10,
    )
    assert resp.status_code in (200, 201), resp.text


def _service_remove(path: str) -> None:
    httpx.request(
        "DELETE",
        f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{path}",
        headers={"apikey": LOCAL_SERVICE_ROLE_KEY, "Authorization": f"Bearer {LOCAL_SERVICE_ROLE_KEY}"},
        timeout=10,
    )


# --------------------------------------------------------------------------
# Low-level helpers (service role bypasses RLS - used only to seed/verify
# state directly, never as a stand-in for the behavior under test).
# --------------------------------------------------------------------------


def _service_headers() -> dict:
    return {
        "apikey": LOCAL_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {LOCAL_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }


def _rest_headers(access_token: str) -> dict:
    return {
        "apikey": LOCAL_ANON_KEY,
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }


def _anon_headers() -> dict:
    return {
        "apikey": LOCAL_ANON_KEY,
        "Authorization": f"Bearer {LOCAL_ANON_KEY}",
        "Content-Type": "application/json",
    }


def _service_insert(table: str, payload: dict) -> dict:
    resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers={**_service_headers(), "Prefer": "return=representation"},
        json=payload,
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()[0]


def _service_get(table: str, row_id: str) -> dict | None:
    resp = httpx.get(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers=_service_headers(),
        params={"id": f"eq.{row_id}"},
        timeout=10,
    )
    resp.raise_for_status()
    rows = resp.json()
    return rows[0] if rows else None


def _service_delete(table: str, row_id: str) -> None:
    httpx.delete(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers=_service_headers(),
        params={"id": f"eq.{row_id}"},
        timeout=10,
    )


def _create_user() -> dict:
    email = f"test-{uuid.uuid4()}@example.com"
    password = "Test-Password-1234!"
    create_resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/auth/v1/admin/users",
        headers=_service_headers(),
        json={"email": email, "password": password, "email_confirm": True},
        timeout=10,
    )
    create_resp.raise_for_status()
    user_id = create_resp.json()["id"]

    login_resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={"apikey": LOCAL_ANON_KEY},
        json={"email": email, "password": password},
        timeout=10,
    )
    login_resp.raise_for_status()
    access_token = login_resp.json()["access_token"]
    return {"id": user_id, "access_token": access_token}


def _delete_user(user_id: str) -> None:
    httpx.delete(
        f"{LOCAL_SUPABASE_URL}/auth/v1/admin/users/{user_id}",
        headers=_service_headers(),
        timeout=10,
    )


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


@pytest.fixture
def two_users():
    user_a = _create_user()
    user_b = _create_user()
    yield user_a, user_b
    _delete_user(user_a["id"])
    _delete_user(user_b["id"])


@pytest.fixture
def shared_job():
    """A shared (owner-less) job, visible to every logged-in user."""
    job = _service_insert(
        "jobs",
        # Shared jobs must come from a job board (0013: jobs_shared_from_board).
        {"source": "greenhouse", "external_id": f"test-suite:{uuid.uuid4()}", "title": "Shared Test Job"},
    )
    yield job
    _service_delete("jobs", job["id"])


def _private_job_for(user_id: str) -> dict:
    return _service_insert(
        "jobs",
        {"source": "user_pasted", "owner_user_id": user_id, "title": "Private job"},
    )


# --------------------------------------------------------------------------
# 1. User A cannot read/insert/update/delete user B's rows, in any user table.
# --------------------------------------------------------------------------


def _assert_select_hides_row(token: str, table: str, row_id: str) -> None:
    resp = httpx.get(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers=_rest_headers(token),
        params={"id": f"eq.{row_id}"},
        timeout=10,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == [], f"{table}: user A could read user B's row"


def _assert_update_has_no_effect(token: str, table: str, row_id: str, patch: dict, original: dict) -> None:
    resp = httpx.patch(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers={**_rest_headers(token), "Prefer": "return=representation"},
        params={"id": f"eq.{row_id}"},
        json=patch,
        timeout=10,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == [], f"{table}: user A's update matched user B's row"
    after = _service_get(table, row_id)
    for key in patch:
        assert after[key] == original[key], f"{table}: user B's row was modified by user A"


def _assert_delete_has_no_effect(token: str, table: str, row_id: str) -> None:
    resp = httpx.delete(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers={**_rest_headers(token), "Prefer": "return=representation"},
        params={"id": f"eq.{row_id}"},
        timeout=10,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == [], f"{table}: user A's delete matched user B's row"
    assert _service_get(table, row_id) is not None, f"{table}: user B's row was deleted by user A"


def _assert_insert_forging_owner_is_rejected(token: str, table: str, payload: dict) -> None:
    resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers={**_rest_headers(token), "Prefer": "return=representation"},
        json=payload,
        timeout=10,
    )
    assert resp.status_code in (401, 403), f"{table}: forged insert should be rejected, got {resp.status_code}"


@pytest.mark.parametrize(
    "table,build_payload,patch",
    [
        ("profiles", lambda b, job: {"user_id": b, "full_name": "User B"}, {"full_name": "Hacked by A"}),
        (
            "resumes",
            lambda b, job: {"user_id": b, "file_path": f"{b}/resume.pdf", "file_name": "resume.pdf"},
            {"file_name": "hacked.pdf"},
        ),
        (
            "generated_documents",
            lambda b, job: {"user_id": b, "document_type": "cover_letter"},
            {"document_type": "hacked_type"},
        ),
        ("job_matches", lambda b, job: {"user_id": b, "job_id": job["id"], "score": 0.5}, {"score": 0.1}),
        (
            "applications",
            lambda b, job: {"user_id": b, "job_id": job["id"], "status": "applied"},
            {"status": "hacked"},
        ),
    ],
)
def test_user_cannot_read_write_or_delete_another_users_row(two_users, shared_job, table, build_payload, patch):
    user_a, user_b = two_users
    payload = build_payload(user_b["id"], shared_job)
    row = _service_insert(table, payload)

    try:
        _assert_select_hides_row(user_a["access_token"], table, row["id"])
        _assert_update_has_no_effect(user_a["access_token"], table, row["id"], patch, row)
        _assert_delete_has_no_effect(user_a["access_token"], table, row["id"])
        _assert_insert_forging_owner_is_rejected(
            user_a["access_token"], table, build_payload(user_b["id"], shared_job)
        )
    finally:
        _service_delete(table, row["id"])


def test_user_cannot_read_write_or_delete_another_users_application_event(two_users, shared_job):
    user_a, user_b = two_users
    application = _service_insert(
        "applications", {"user_id": user_b["id"], "job_id": shared_job["id"], "status": "applied"}
    )
    event = _service_insert(
        "application_events",
        {"application_id": application["id"], "user_id": user_b["id"], "event_type": "created"},
    )
    try:
        _assert_select_hides_row(user_a["access_token"], "application_events", event["id"])
        _assert_update_has_no_effect(
            user_a["access_token"],
            "application_events",
            event["id"],
            {"event_type": "hacked"},
            event,
        )
        _assert_delete_has_no_effect(user_a["access_token"], "application_events", event["id"])
        _assert_insert_forging_owner_is_rejected(
            user_a["access_token"],
            "application_events",
            {"application_id": application["id"], "user_id": user_b["id"], "event_type": "created"},
        )
    finally:
        _service_delete("application_events", event["id"])
        _service_delete("applications", application["id"])


# --------------------------------------------------------------------------
# 2. Jobs: cannot create shared, cannot change owner, cannot see other's
#    pasted job.
# --------------------------------------------------------------------------


def test_user_cannot_create_a_shared_job(two_users):
    user_a, _ = two_users
    resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/rest/v1/jobs",
        headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
        json={"source": "forged", "external_id": str(uuid.uuid4()), "title": "Forged shared job", "owner_user_id": None},
        timeout=10,
    )
    assert resp.status_code in (401, 403), resp.text


def test_user_cannot_change_job_owner(two_users):
    user_a, user_b = two_users
    job = _service_insert("jobs", {"source": "user_pasted", "owner_user_id": user_a["id"], "title": "A's job"})
    try:
        resp = httpx.patch(
            f"{LOCAL_SUPABASE_URL}/rest/v1/jobs",
            headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
            params={"id": f"eq.{job['id']}"},
            json={"owner_user_id": user_b["id"]},
            timeout=10,
        )
        assert resp.status_code in (401, 403), resp.text
        after = _service_get("jobs", job["id"])
        assert after["owner_user_id"] == user_a["id"]
    finally:
        _service_delete("jobs", job["id"])


def test_user_cannot_see_another_users_pasted_job(two_users):
    user_a, user_b = two_users
    job = _private_job_for(user_a["id"])
    try:
        resp = httpx.get(
            f"{LOCAL_SUPABASE_URL}/rest/v1/jobs",
            headers=_rest_headers(user_b["access_token"]),
            params={"id": f"eq.{job['id']}"},
            timeout=10,
        )
        assert resp.status_code == 200
        assert resp.json() == []
    finally:
        _service_delete("jobs", job["id"])


# --------------------------------------------------------------------------
# 3. Cannot link a match/application to a private job owned by someone else.
# (See module docstring: no resume/document FK exists elsewhere to test.)
# --------------------------------------------------------------------------


def test_user_cannot_create_job_match_for_another_users_private_job(two_users):
    user_a, user_b = two_users
    private_job = _private_job_for(user_b["id"])
    try:
        resp = httpx.post(
            f"{LOCAL_SUPABASE_URL}/rest/v1/job_matches",
            headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
            json={"user_id": user_a["id"], "job_id": private_job["id"], "score": 0.9},
            timeout=10,
        )
        assert resp.status_code in (401, 403), resp.text
    finally:
        _service_delete("jobs", private_job["id"])


def test_user_cannot_create_application_for_another_users_private_job(two_users):
    user_a, user_b = two_users
    private_job = _private_job_for(user_b["id"])
    try:
        resp = httpx.post(
            f"{LOCAL_SUPABASE_URL}/rest/v1/applications",
            headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
            json={"user_id": user_a["id"], "job_id": private_job["id"], "status": "applied"},
            timeout=10,
        )
        assert resp.status_code in (401, 403), resp.text
    finally:
        _service_delete("jobs", private_job["id"])


# --------------------------------------------------------------------------
# 4. Storage: cannot read, upload, overwrite or delete files in another
#    user's folder.
# --------------------------------------------------------------------------


def test_user_cannot_access_another_users_resume_file(two_users):
    user_a, user_b = two_users

    # Seeded through the backend's role: users can no longer upload directly.
    file_path = f"{user_a['id']}/cross-user-test.pdf"
    _service_upload(file_path)

    try:
        # read
        download_as_b = httpx.get(
            f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{file_path}",
            headers={"apikey": LOCAL_ANON_KEY, "Authorization": f"Bearer {user_b['access_token']}"},
            timeout=10,
        )
        assert download_as_b.status_code in (400, 403, 404)

        # overwrite (same path, different content)
        overwrite_as_b = httpx.put(
            f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{file_path}",
            headers={
                "apikey": LOCAL_ANON_KEY,
                "Authorization": f"Bearer {user_b['access_token']}",
                "Content-Type": "application/pdf",
            },
            content=b"%PDF-1.4 overwritten by B",
            timeout=10,
        )
        assert overwrite_as_b.status_code in (400, 403, 404)

        # upload a new file into A's folder as B
        new_file_path = f"{user_a['id']}/planted-by-b.pdf"
        upload_as_b = httpx.post(
            f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{new_file_path}",
            headers={
                "apikey": LOCAL_ANON_KEY,
                "Authorization": f"Bearer {user_b['access_token']}",
                "Content-Type": "application/pdf",
            },
            content=b"%PDF-1.4 planted",
            timeout=10,
        )
        assert upload_as_b.status_code in (400, 403, 404)

        # delete
        delete_as_b = httpx.request(
            "DELETE",
            f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{file_path}",
            headers={"apikey": LOCAL_ANON_KEY, "Authorization": f"Bearer {user_b['access_token']}"},
            timeout=10,
        )
        assert delete_as_b.status_code in (400, 403, 404)

        # file is still there and unchanged, readable by its real owner
        download_as_a = httpx.get(
            f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{file_path}",
            headers={"apikey": LOCAL_ANON_KEY, "Authorization": f"Bearer {user_a['access_token']}"},
            timeout=10,
        )
        assert download_as_a.status_code == 200
        assert download_as_a.content == MINIMAL_PDF
    finally:
        _service_remove(file_path)
        _service_remove(f"{user_a['id']}/planted-by-b.pdf")


# --------------------------------------------------------------------------
# 5. Logged-in users cannot write to companies or company_contacts.
# --------------------------------------------------------------------------


def test_logged_in_user_cannot_write_companies(two_users):
    user_a, _ = two_users

    insert_resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/rest/v1/companies",
        headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
        json={"name": "Forged Co"},
        timeout=10,
    )
    assert insert_resp.status_code in (401, 403), insert_resp.text

    company = _service_insert("companies", {"name": "Seed Co"})
    try:
        update_resp = httpx.patch(
            f"{LOCAL_SUPABASE_URL}/rest/v1/companies",
            headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
            params={"id": f"eq.{company['id']}"},
            json={"name": "Hacked Co"},
            timeout=10,
        )
        assert update_resp.status_code in (200, 401, 403)
        if update_resp.status_code == 200:
            assert update_resp.json() == []
        after = _service_get("companies", company["id"])
        assert after["name"] == "Seed Co"

        delete_resp = httpx.delete(
            f"{LOCAL_SUPABASE_URL}/rest/v1/companies",
            headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
            params={"id": f"eq.{company['id']}"},
            timeout=10,
        )
        assert delete_resp.status_code in (200, 401, 403)
        if delete_resp.status_code == 200:
            assert delete_resp.json() == []
        assert _service_get("companies", company["id"]) is not None
    finally:
        _service_delete("companies", company["id"])


def test_logged_in_user_cannot_write_company_contacts(two_users):
    user_a, _ = two_users
    company = _service_insert("companies", {"name": "Contact Seed Co"})
    try:
        insert_resp = httpx.post(
            f"{LOCAL_SUPABASE_URL}/rest/v1/company_contacts",
            headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
            json={
                "company_id": company["id"],
                "contact_type": "email",
                "value": "forged@example.com",
                "source_url": "https://example.com",
            },
            timeout=10,
        )
        assert insert_resp.status_code in (401, 403), insert_resp.text
    finally:
        _service_delete("companies", company["id"])


# --------------------------------------------------------------------------
# 6. Users who are not logged in cannot read any table or file.
# --------------------------------------------------------------------------


@pytest.mark.parametrize("table", ALL_TABLES)
def test_anonymous_cannot_read_any_table(table):
    resp = httpx.get(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers=_anon_headers(),
        params={"limit": "1"},
        timeout=10,
    )
    if resp.status_code == 200:
        assert resp.json() == [], f"{table}: anonymous user could read rows"
    else:
        assert resp.status_code in (401, 403), f"{table}: unexpected status {resp.status_code}"


def test_anonymous_cannot_read_resume_file(two_users):
    user_a, _ = two_users
    file_path = f"{user_a['id']}/anon-test.pdf"
    _service_upload(file_path)

    try:
        download_as_anon = httpx.get(
            f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{file_path}",
            headers=_anon_headers(),
            timeout=10,
        )
        assert download_as_anon.status_code in (400, 401, 403, 404)
    finally:
        _service_remove(file_path)


# --------------------------------------------------------------------------
# 3b. No link from one user's row to another user's application, document,
#     resume, private job or profile item - through any table, and not even
#     through the service role (composite foreign keys + trigger, 0010).
# --------------------------------------------------------------------------


def _rest_post(token: str, table: str, payload: dict) -> httpx.Response:
    return httpx.post(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers={**_rest_headers(token), "Prefer": "return=representation"},
        json=payload,
        timeout=10,
    )


def _service_post(table: str, payload: dict) -> httpx.Response:
    return httpx.post(
        f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
        headers={**_service_headers(), "Prefer": "return=representation"},
        json=payload,
        timeout=10,
    )


@pytest.fixture
def b_records(two_users, shared_job):
    """User B's application, document, resume, private job and profile item."""
    _, user_b = two_users
    b = user_b["id"]
    application = _service_insert("applications", {"user_id": b, "job_id": shared_job["id"]})
    document = _service_insert("generated_documents", {"user_id": b, "document_type": "cover_letter"})
    resume = _service_insert("resumes", {"user_id": b, "file_path": f"{b}/r.pdf", "file_name": "r.pdf"})
    private_job = _private_job_for(b)
    item = _service_insert("profile_items", {
        "user_id": b, "resume_id": resume["id"], "category": "skill", "data": {"name": "Go"},
        "source_text": "Go", "source": "resume", "verified_status": "verified",
    })
    yield {"application": application, "document": document, "resume": resume,
           "private_job": private_job, "item": item}
    _service_delete("profile_items", item["id"])
    _service_delete("applications", application["id"])
    _service_delete("generated_documents", document["id"])
    _service_delete("resumes", resume["id"])
    _service_delete("jobs", private_job["id"])


def _a_link_attempts(a: str, b_rec: dict, shared_job: dict) -> list[tuple[str, dict]]:
    """Rows owned by user A that point at one of user B's records."""
    return [
        ("application_events", {"user_id": a, "application_id": b_rec["application"]["id"], "event_type": "note"}),
        ("generated_documents", {"user_id": a, "document_type": "resume", "resume_id": b_rec["resume"]["id"]}),
        ("generated_documents", {"user_id": a, "document_type": "resume", "application_id": b_rec["application"]["id"]}),
        ("generated_documents", {"user_id": a, "document_type": "resume", "job_id": b_rec["private_job"]["id"]}),
        ("applications", {"user_id": a, "job_id": shared_job["id"], "document_id": b_rec["document"]["id"]}),
        ("applications", {"user_id": a, "job_id": b_rec["private_job"]["id"]}),
        ("job_matches", {"user_id": a, "job_id": b_rec["private_job"]["id"]}),
        ("profile_items", {"user_id": a, "resume_id": b_rec["resume"]["id"], "category": "skill",
                           "data": {"name": "Go"}, "source_text": "Go", "source": "resume",
                           "verified_status": "verified"}),
        ("profile_items", {"user_id": a, "category": "skill", "data": {"name": "Go"}, "source": "user",
                           "verified_status": "user_entered", "matches_item_id": b_rec["item"]["id"]}),
        ("resume_texts", {"user_id": a, "resume_id": b_rec["resume"]["id"], "redacted_text": "x", "char_count": 1}),
    ]


def test_user_cannot_link_own_rows_to_another_users_records(two_users, shared_job, b_records):
    user_a, _ = two_users
    for table, payload in _a_link_attempts(user_a["id"], b_records, shared_job):
        resp = _rest_post(user_a["access_token"], table, payload)
        assert resp.status_code in (400, 401, 403, 409), f"{table} {list(payload)}: got {resp.status_code} {resp.text}"


def test_even_the_backend_role_cannot_create_cross_user_links(two_users, shared_job, b_records):
    """Defence in depth: a backend bug cannot link users' data either."""
    user_a, _ = two_users
    for table, payload in _a_link_attempts(user_a["id"], b_records, shared_job):
        resp = _service_post(table, payload)
        assert resp.status_code in (400, 403, 409), f"{table} {list(payload)}: got {resp.status_code} {resp.text}"


def test_user_cannot_repoint_own_row_to_another_users_record(two_users, shared_job, b_records):
    user_a, _ = two_users
    a = user_a["id"]
    application = _service_insert("applications", {"user_id": a, "job_id": shared_job["id"]})
    document = _service_insert("generated_documents", {"user_id": a, "document_type": "resume"})
    match = _service_insert("job_matches", {"user_id": a, "job_id": shared_job["id"]})
    try:
        for table, row, patch in [
            ("applications", application, {"document_id": b_records["document"]["id"]}),
            ("applications", application, {"job_id": b_records["private_job"]["id"]}),
            ("generated_documents", document, {"application_id": b_records["application"]["id"]}),
            ("generated_documents", document, {"resume_id": b_records["resume"]["id"]}),
            ("job_matches", match, {"job_id": b_records["private_job"]["id"]}),
        ]:
            resp = httpx.patch(
                f"{LOCAL_SUPABASE_URL}/rest/v1/{table}",
                headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
                params={"id": f"eq.{row['id']}"}, json=patch, timeout=10,
            )
            assert resp.status_code in (400, 401, 403, 409), f"{table} {patch}: {resp.status_code} {resp.text}"
            after = _service_get(table, row["id"])
            for key in patch:
                assert after[key] == row[key], f"{table}.{key} was re-pointed"
    finally:
        _service_delete("job_matches", match["id"])
        _service_delete("applications", application["id"])
        _service_delete("generated_documents", document["id"])


def test_same_user_links_still_work(two_users, shared_job):
    """The restrictions do not block a user linking their own records."""
    user_a, _ = two_users
    a, token = user_a["id"], user_a["access_token"]
    job = _private_job_for(a)
    doc = _rest_post(token, "generated_documents", {"user_id": a, "document_type": "resume", "job_id": job["id"]})
    assert doc.status_code == 201, doc.text
    app_resp = _rest_post(token, "applications", {"user_id": a, "job_id": job["id"], "document_id": doc.json()[0]["id"]})
    assert app_resp.status_code == 201, app_resp.text
    event = _rest_post(token, "application_events",
                       {"user_id": a, "application_id": app_resp.json()[0]["id"], "event_type": "note_added"})
    assert event.status_code == 201, event.text
    _service_delete("applications", app_resp.json()[0]["id"])
    _service_delete("generated_documents", doc.json()[0]["id"])
    _service_delete("jobs", job["id"])


def test_job_owner_cannot_be_changed_even_by_the_backend(two_users):
    user_a, user_b = two_users
    job = _private_job_for(user_a["id"])
    try:
        resp = httpx.patch(
            f"{LOCAL_SUPABASE_URL}/rest/v1/jobs",
            headers={**_service_headers(), "Prefer": "return=representation"},
            params={"id": f"eq.{job['id']}"}, json={"owner_user_id": user_b["id"]}, timeout=10,
        )
        assert resp.status_code in (400, 403), resp.text
        assert _service_get("jobs", job["id"])["owner_user_id"] == user_a["id"]
    finally:
        _service_delete("jobs", job["id"])


# --------------------------------------------------------------------------
# 4b. Original files are written only by the backend: a user cannot upload,
#     overwrite or delete even inside their own folder directly.
# --------------------------------------------------------------------------


def test_user_cannot_write_own_storage_folder_directly(two_users):
    user_a, _ = two_users
    own = f"{user_a['id']}/original.pdf"
    _service_upload(own)
    headers = {"apikey": LOCAL_ANON_KEY, "Authorization": f"Bearer {user_a['access_token']}",
               "Content-Type": "application/pdf"}
    try:
        upload = httpx.post(f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{user_a['id']}/direct.pdf",
                            headers=headers, content=MINIMAL_PDF, timeout=10)
        assert upload.status_code in (400, 403), upload.text
        overwrite = httpx.put(f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{own}",
                              headers=headers, content=b"%PDF-1.4 changed", timeout=10)
        assert overwrite.status_code in (400, 403, 404), overwrite.text
        delete = httpx.request("DELETE", f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{own}",
                               headers=headers, timeout=10)
        assert delete.status_code in (200, 400, 403, 404), delete.text
        still_there = httpx.get(f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{own}", headers=headers, timeout=10)
        assert still_there.status_code == 200 and still_there.content == MINIMAL_PDF
    finally:
        _service_remove(own)
        _service_remove(f"{user_a['id']}/direct.pdf")


# --------------------------------------------------------------------------
# 7. Backend-only tables: a user can read their own rows but cannot write
#    them directly (no forged "verified" items, no re-pointed files).
# --------------------------------------------------------------------------


def test_user_cannot_write_backend_only_tables_even_for_themselves(two_users):
    user_a, _ = two_users
    a, token = user_a["id"], user_a["access_token"]
    resume = _service_insert("resumes", {"user_id": a, "file_path": f"{a}/mine.pdf", "file_name": "mine.pdf"})
    try:
        for table, payload in [
            ("resumes", {"user_id": a, "file_path": f"{a}/x.pdf", "file_name": "x.pdf"}),
            ("profile_items", {"user_id": a, "resume_id": resume["id"], "category": "skill", "data": {"name": "Go"},
                               "source_text": "Go", "source": "resume", "verified_status": "verified"}),
            ("profile_items", {"user_id": a, "category": "skill", "data": {"name": "Go"}, "source": "user",
                               "verified_status": "user_entered"}),
            ("resume_texts", {"user_id": a, "resume_id": resume["id"], "redacted_text": "x", "char_count": 1}),
            ("llm_usage", {"user_id": a, "request_count": 0}),
        ]:
            resp = _rest_post(token, table, payload)
            assert resp.status_code in (401, 403), f"{table}: {resp.status_code} {resp.text}"

        # Re-pointing a resume at another file, or changing its status, has no effect.
        patch = httpx.patch(
            f"{LOCAL_SUPABASE_URL}/rest/v1/resumes",
            headers={**_rest_headers(token), "Prefer": "return=representation"},
            params={"id": f"eq.{resume['id']}"},
            json={"file_path": f"{uuid.uuid4()}/someone-else.pdf", "status": "completed"}, timeout=10,
        )
        assert patch.status_code in (200, 401, 403)
        if patch.status_code == 200:
            assert patch.json() == []
        after = _service_get("resumes", resume["id"])
        assert after["file_path"] == f"{a}/mine.pdf" and after["status"] == "uploaded"

        # The row is still readable by its owner.
        own = httpx.get(f"{LOCAL_SUPABASE_URL}/rest/v1/resumes", headers=_rest_headers(token),
                        params={"id": f"eq.{resume['id']}"}, timeout=10)
        assert own.status_code == 200 and len(own.json()) == 1
    finally:
        _service_delete("resumes", resume["id"])


def test_resume_file_path_must_be_in_owners_folder(two_users):
    user_a, user_b = two_users
    resp = _service_post("resumes", {"user_id": user_a["id"], "file_path": f"{user_b['id']}/b.pdf", "file_name": "b.pdf"})
    assert resp.status_code == 400, resp.text


@pytest.mark.parametrize("function,args", [
    ("claim_resume_job", {"p_stale_seconds": 0, "p_max_attempts": 99}),
    ("llm_consume", {"p_user_id": str(uuid.uuid4()), "p_daily_limit": 1000}),
    ("llm_record_tokens", {"p_user_id": str(uuid.uuid4()), "p_input": 1, "p_output": 1}),
    ("enforce_visible_job", {}),
])
def test_internal_functions_cannot_be_called_by_users(two_users, function, args):
    user_a, _ = two_users
    for headers in (_rest_headers(user_a["access_token"]), _anon_headers()):
        resp = httpx.post(f"{LOCAL_SUPABASE_URL}/rest/v1/rpc/{function}", headers=headers, json=args, timeout=10)
        assert resp.status_code in (401, 403, 404), f"{function}: {resp.status_code} {resp.text}"
