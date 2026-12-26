"""Shared test fixtures.

Token tests (missing/invalid/expired/wrong-audience) use a real RSA
keypair and the app's real JWT verification code, with the JWKS fetch
replaced by an in-memory fixture - no network call, no real Supabase
project needed.

RLS/storage/cross-user tests need a real local Supabase (Docker). If it
is not reachable, those tests are skipped (not passed) - see
tests/test_rls_cross_user.py.
"""

import os
import time
import uuid

from tests.local_supabase import LOCAL_BACKEND_ENV, assert_test_database  # noqa: F401

# Must run before the app is imported: forces every test to use LOCAL
# Supabase and no LLM key, whatever the root .env contains (real env vars
# take priority over the .env file).
os.environ.update(LOCAL_BACKEND_ENV)

import pytest  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from jose import jwk, jwt  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.security import JWKSClient, get_jwks_client  # noqa: E402
from app.main import app  # noqa: E402

TEST_ISSUER = "https://test-project.supabase.co/auth/v1"
TEST_AUDIENCE = "authenticated"
TEST_KID = "test-key-1"
TEST_EC_KID = "test-key-ec-1"


@pytest.fixture(scope="session")
def rsa_keypair():
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


@pytest.fixture(scope="session")
def ec_keypair():
    from cryptography.hazmat.primitives.asymmetric import ec

    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()
    return private_key, public_key


@pytest.fixture(scope="session")
def jwks_document(rsa_keypair, ec_keypair):
    _, rsa_public_key = rsa_keypair
    rsa_jwk = jwk.construct(rsa_public_key, algorithm="RS256").to_dict()
    rsa_jwk["kid"] = TEST_KID
    rsa_jwk["use"] = "sig"
    rsa_jwk["alg"] = "RS256"

    _, ec_public_key = ec_keypair
    ec_jwk = jwk.construct(ec_public_key, algorithm="ES256").to_dict()
    ec_jwk["kid"] = TEST_EC_KID
    ec_jwk["use"] = "sig"
    ec_jwk["alg"] = "ES256"

    return {"keys": [rsa_jwk, ec_jwk]}


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        supabase_jwt_aud=TEST_AUDIENCE,
        supabase_jwt_issuer=TEST_ISSUER,
        supabase_jwks_url="https://test-project.supabase.co/auth/v1/.well-known/jwks.json",
        backend_cors_origins="http://localhost:5173",
    )


class FakeJWKSClient(JWKSClient):
    def __init__(self, keys: list[dict]) -> None:
        super().__init__(jwks_url="unused-in-tests")
        self._keys = keys

    def get_keys(self) -> list[dict]:
        return self._keys


@pytest.fixture
def client(test_settings, jwks_document):
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_jwks_client] = lambda: FakeJWKSClient(jwks_document["keys"])
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def make_token(
    keypair,
    *,
    sub: str | None = "11111111-1111-1111-1111-111111111111",
    aud: str = TEST_AUDIENCE,
    iss: str = TEST_ISSUER,
    expires_in: int = 3600,
    kid: str = TEST_KID,
    algorithm: str = "RS256",
    key=None,
) -> str:
    private_key, _ = keypair
    signing_key = key if key is not None else private_key
    now = int(time.time())
    claims = {
        "sub": sub,
        "aud": aud,
        "iss": iss,
        "iat": now,
        "exp": now + expires_in,
        "role": "authenticated",
    }
    pem = signing_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return jwt.encode(claims, pem, algorithm=algorithm, headers={"kid": kid})


@pytest.fixture
def new_user_id():
    def _make() -> str:
        return str(uuid.uuid4())

    return _make
