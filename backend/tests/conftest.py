"""Shared test fixtures.

Token tests (missing/invalid/expired/wrong-audience) use a real RSA
keypair and the app's real JWT verification code, with the JWKS fetch
replaced by an in-memory fixture - no network call, no real Supabase
project needed.

RLS/storage/cross-user tests need a real local Supabase (Docker). If it
is not reachable, those tests are skipped (not passed) - see
tests/test_rls_cross_user.py.
"""

import time
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient
from jose import jwk, jwt

from app.core.config import Settings, get_settings
from app.core.security import JWKSClient, get_jwks_client
from app.main import app

TEST_ISSUER = "https://test-project.supabase.co/auth/v1"
TEST_AUDIENCE = "authenticated"
TEST_KID = "test-key-1"


@pytest.fixture(scope="session")
def rsa_keypair():
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    return private_key, public_key


@pytest.fixture(scope="session")
def jwks_document(rsa_keypair):
    _, public_key = rsa_keypair
    public_jwk = jwk.construct(public_key, algorithm="RS256").to_dict()
    public_jwk["kid"] = TEST_KID
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"
    return {"keys": [public_jwk]}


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
    rsa_keypair,
    *,
    sub: str | None = "11111111-1111-1111-1111-111111111111",
    aud: str = TEST_AUDIENCE,
    iss: str = TEST_ISSUER,
    expires_in: int = 3600,
    kid: str = TEST_KID,
    key=None,
) -> str:
    private_key, _ = rsa_keypair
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
    return jwt.encode(claims, pem, algorithm="RS256", headers={"kid": kid})


@pytest.fixture
def new_user_id():
    def _make() -> str:
        return str(uuid.uuid4())

    return _make
