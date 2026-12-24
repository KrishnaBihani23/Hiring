"""Cross-user access tests against a REAL local Supabase instance (RLS is
enforced by Postgres itself; it cannot be meaningfully faked with SQLite
or a mock).

Requires `supabase start` (Docker) running locally with these migrations
applied. If it is not reachable, every test in this module is SKIPPED,
not passed - check the skip reason to see why.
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


@pytest.fixture
def two_users():
    created_ids = []

    def _create_user() -> dict:
        email = f"test-{uuid.uuid4()}@example.com"
        password = "Test-Password-1234!"
        create_resp = httpx.post(
            f"{LOCAL_SUPABASE_URL}/auth/v1/admin/users",
            headers={
                "apikey": LOCAL_SERVICE_ROLE_KEY,
                "Authorization": f"Bearer {LOCAL_SERVICE_ROLE_KEY}",
            },
            json={"email": email, "password": password, "email_confirm": True},
            timeout=10,
        )
        create_resp.raise_for_status()
        user_id = create_resp.json()["id"]
        created_ids.append(user_id)

        login_resp = httpx.post(
            f"{LOCAL_SUPABASE_URL}/auth/v1/token?grant_type=password",
            headers={"apikey": LOCAL_ANON_KEY},
            json={"email": email, "password": password},
            timeout=10,
        )
        login_resp.raise_for_status()
        access_token = login_resp.json()["access_token"]
        return {"id": user_id, "access_token": access_token}

    user_a = _create_user()
    user_b = _create_user()

    yield user_a, user_b

    for user_id in created_ids:
        httpx.delete(
            f"{LOCAL_SUPABASE_URL}/auth/v1/admin/users/{user_id}",
            headers={
                "apikey": LOCAL_SERVICE_ROLE_KEY,
                "Authorization": f"Bearer {LOCAL_SERVICE_ROLE_KEY}",
            },
            timeout=10,
        )


def _rest_headers(access_token: str) -> dict:
    return {
        "apikey": LOCAL_ANON_KEY,
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }


def test_user_cannot_read_another_users_profile_row(two_users):
    user_a, user_b = two_users

    insert_resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/rest/v1/profiles",
        headers={**_rest_headers(user_a["access_token"]), "Prefer": "return=representation"},
        json={"user_id": user_a["id"], "full_name": "User A"},
        timeout=10,
    )
    assert insert_resp.status_code in (200, 201), insert_resp.text

    read_as_b = httpx.get(
        f"{LOCAL_SUPABASE_URL}/rest/v1/profiles",
        headers=_rest_headers(user_b["access_token"]),
        params={"user_id": f"eq.{user_a['id']}"},
        timeout=10,
    )
    assert read_as_b.status_code == 200
    assert read_as_b.json() == []  # RLS hides it; PostgREST returns an empty list, not an error.


def test_user_cannot_insert_row_owned_by_another_user(two_users):
    user_a, user_b = two_users

    forged_resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/rest/v1/profiles",
        headers={**_rest_headers(user_b["access_token"]), "Prefer": "return=representation"},
        json={"user_id": user_a["id"], "full_name": "Forged by B"},
        timeout=10,
    )
    assert forged_resp.status_code in (401, 403)


def test_user_cannot_access_another_users_resume_file(two_users):
    user_a, user_b = two_users

    file_path = f"{user_a['id']}/cross-user-test.txt"
    upload_resp = httpx.post(
        f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{file_path}",
        headers={
            "apikey": LOCAL_ANON_KEY,
            "Authorization": f"Bearer {user_a['access_token']}",
            "Content-Type": "text/plain",
        },
        content=b"fake resume contents",
        timeout=10,
    )
    assert upload_resp.status_code in (200, 201), upload_resp.text

    download_as_b = httpx.get(
        f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{file_path}",
        headers={
            "apikey": LOCAL_ANON_KEY,
            "Authorization": f"Bearer {user_b['access_token']}",
        },
        timeout=10,
    )
    assert download_as_b.status_code in (400, 403, 404)

    download_as_a = httpx.get(
        f"{LOCAL_SUPABASE_URL}/storage/v1/object/resumes/{file_path}",
        headers={
            "apikey": LOCAL_ANON_KEY,
            "Authorization": f"Bearer {user_a['access_token']}",
        },
        timeout=10,
    )
    assert download_as_a.status_code == 200
    assert download_as_a.content == b"fake resume contents"
