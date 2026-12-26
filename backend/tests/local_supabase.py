"""Helpers for tests that need the REAL local Supabase stack (Docker,
`npx supabase start`). Never points at a cloud project.

The two keys below are the Supabase CLI's standard local-development demo
keys: public, identical on every machine, and only accepted by a local stack.
"""

import os
import uuid

import httpx

# The THROWAWAY test stack (scripts/start-test-db.ps1), never the dev stack.
# Its own database, storage and auth users, on its own ports.
DEV_SUPABASE_URL = "http://127.0.0.1:54321"
TEST_SUPABASE_URL = os.environ.get("TEST_SUPABASE_URL", "http://127.0.0.1:54421")
LOCAL_SUPABASE_URL = TEST_SUPABASE_URL
HEALTH_URL = f"{LOCAL_SUPABASE_URL}/auth/v1/health"
MARKER_TABLE = "test_database_marker"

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

# Environment the backend must see in every test run: local Supabase only,
# no LLM key. Applied in conftest.py before the app is imported; real
# environment variables take priority over the root .env.
LOCAL_BACKEND_ENV = {
    "SUPABASE_URL": LOCAL_SUPABASE_URL,
    "SUPABASE_ANON_KEY": LOCAL_ANON_KEY,
    "SUPABASE_SERVICE_ROLE_KEY": LOCAL_SERVICE_ROLE_KEY,
    "SUPABASE_JWT_AUD": "authenticated",
    "SUPABASE_JWT_ISSUER": f"{LOCAL_SUPABASE_URL}/auth/v1",
    "SUPABASE_JWKS_URL": f"{LOCAL_SUPABASE_URL}/auth/v1/.well-known/jwks.json",
    "SUPABASE_RESUME_BUCKET": "resumes",
    "BACKEND_CORS_ORIGINS": "http://localhost:5173",
    "LLM_BASE_URL": "",
    "LLM_MODEL": "",
    "LLM_API_KEY": "",
    "RESUME_WORKER_ENABLED": "false",
    # Never a real search key in tests; workers are driven by the tests.
    "TAVILY_API_KEY": "",
    "DISCOVERY_WORKER_ENABLED": "false",
}

class WrongDatabase(RuntimeError):
    """Raised when the tests are pointed at anything but the test database."""


def assert_test_database(url: str = LOCAL_SUPABASE_URL) -> None:
    """Refuses to run unless this is the throwaway test stack.

    Two checks, because either alone can be fooled: the address must be a
    local test port (never the dev stack on 54321, never a cloud project),
    and the database itself must carry the marker that start-test-db.ps1
    writes. A dev or cloud database has no such marker.
    """
    host = url.split("//", 1)[-1].split("/", 1)[0]
    name, _, port = host.partition(":")
    if name not in ("127.0.0.1", "localhost", "[::1]"):
        raise WrongDatabase(
            f"Tests may only run against a local test database, not {url!r}. "
            "Cloud projects are never acceptable.")
    if url.rstrip("/") == DEV_SUPABASE_URL:
        raise WrongDatabase(
            f"{url} is the DEV stack. Tests must not touch dev data. "
            "Start the test stack with scripts/start-test-db.ps1 (API 54421).")
    if port in ("", "54321", "54322"):
        raise WrongDatabase(f"{url} uses a dev Supabase port. Use the test stack on 54421.")

    response = httpx.get(f"{url}/rest/v1/{MARKER_TABLE}?select=note&limit=1",
                         headers=service_headers(), timeout=5.0)
    if response.status_code != 200 or not response.json():
        raise WrongDatabase(
            f"{url} is not marked as the test database: table public.{MARKER_TABLE} is missing or empty. "
            "This is how the suite tells the test database from dev and cloud ones. "
            "Run scripts/start-test-db.ps1 to create it.")


SKIP_REASON = (
    f"The test Supabase stack is not reachable at {LOCAL_SUPABASE_URL}. Start Docker Desktop and "
    "run scripts/start-test-db.ps1, then re-run the tests."
)


def local_supabase_available() -> bool:
    """True when the TEST stack is up. A stack that is up but is not the test
    database stops the run outright - tests never fall back to dev or cloud."""
    try:
        reachable = httpx.get(HEALTH_URL, timeout=1.5).status_code < 500
    except httpx.HTTPError:
        return False
    if not reachable:
        return False
    assert_test_database()  # raises WrongDatabase; never silently skipped
    return True


def service_headers() -> dict:
    return {
        "apikey": LOCAL_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {LOCAL_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }


def rest_headers(access_token: str) -> dict:
    return {
        "apikey": LOCAL_ANON_KEY,
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def create_user() -> tuple[str, str]:
    """Creates a confirmed user through the admin API and signs in.
    Returns (user_id, access_token)."""
    email = f"test-{uuid.uuid4().hex[:12]}@example.test"
    password = f"pw-{uuid.uuid4().hex}"
    created = httpx.post(
        f"{LOCAL_SUPABASE_URL}/auth/v1/admin/users",
        headers=service_headers(),
        json={"email": email, "password": password, "email_confirm": True},
        timeout=10,
    )
    created.raise_for_status()
    login = httpx.post(
        f"{LOCAL_SUPABASE_URL}/auth/v1/token?grant_type=password",
        headers={"apikey": LOCAL_ANON_KEY, "Content-Type": "application/json"},
        json={"email": email, "password": password},
        timeout=10,
    )
    login.raise_for_status()
    return created.json()["id"], login.json()["access_token"]


def delete_user(user_id: str) -> None:
    httpx.delete(f"{LOCAL_SUPABASE_URL}/auth/v1/admin/users/{user_id}", headers=service_headers(), timeout=10)
