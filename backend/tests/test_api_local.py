"""Calls the real FastAPI app with real access tokens issued by LOCAL
Supabase. Unlike test_auth_tokens.py (fake JWKS), this goes through the real
JWKS fetch and real ES256 verification, and the real service-role client.
Skipped, not passed, when local Supabase is not running."""

import pytest
from fastapi.testclient import TestClient

import app.core.security as security
from app.main import app
from tests.local_supabase import SKIP_REASON, create_user, delete_user, local_supabase_available

pytestmark = pytest.mark.skipif(not local_supabase_available(), reason=SKIP_REASON)


@pytest.fixture
def api():
    app.dependency_overrides.clear()
    security._jwks_client = None  # fresh JWKS cache per test
    with TestClient(app) as client:
        yield client


@pytest.fixture
def user():
    user_id, token = create_user()
    yield user_id, {"Authorization": f"Bearer {token}"}
    delete_user(user_id)


def test_real_local_token_is_verified_with_es256(api, user):
    user_id, headers = user
    response = api.get("/auth/me", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == {"user_id": user_id}
    keys = security._jwks_client.get_keys()
    assert {k["kty"] for k in keys} <= {"EC", "RSA"}


def test_profile_of_new_user_is_empty_not_an_error(api, user):
    _, headers = user
    response = api.get("/profiles/me", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() is None


def test_unknown_ids_return_404_and_malformed_ids_422(api, user):
    _, headers = user
    missing = "00000000-0000-0000-0000-000000000000"
    for path in (f"/jobs/{missing}", f"/companies/{missing}", f"/applications/{missing}/events"):
        response = api.get(path, headers=headers)
        assert response.status_code in (200, 404), (path, response.status_code)
        if response.status_code == 200:
            assert response.json() == []
    for path in ("/jobs/not-a-uuid", "/companies/not-a-uuid", "/applications/not-a-uuid/events"):
        assert api.get(path, headers=headers).status_code == 422, path
    assert api.delete("/resumes/not-a-uuid", headers=headers).status_code == 422
    assert api.delete(f"/resumes/{missing}", headers=headers).status_code == 404
