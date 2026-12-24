"""Verifies the real JWT verification path (app.core.security) against a
fake JWKS: missing token, invalid signature, expired token, wrong audience,
wrong issuer, algorithm allowlisting (RS256/ES256 only), and a valid token
succeeding for both allowed algorithms."""

import base64
import json
import time

from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwt as jose_jwt

from tests.conftest import TEST_EC_KID, TEST_KID, make_token


def test_missing_token_is_rejected(client):
    response = client.get("/auth/me")
    assert response.status_code == 401


def test_valid_token_is_accepted(client, rsa_keypair):
    token = make_token(rsa_keypair)
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["user_id"] == "11111111-1111-1111-1111-111111111111"


def test_invalid_signature_is_rejected(client, rsa_keypair):
    # Signed with a different key than the one published in the JWKS fixture.
    other_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = make_token(rsa_keypair, key=other_private_key)
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_expired_token_is_rejected(client, rsa_keypair):
    token = make_token(rsa_keypair, expires_in=-60)
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_wrong_audience_is_rejected(client, rsa_keypair):
    token = make_token(rsa_keypair, aud="some-other-audience")
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_wrong_issuer_is_rejected(client, rsa_keypair):
    token = make_token(rsa_keypair, iss="https://attacker.example.com/auth/v1")
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_malformed_token_is_rejected(client):
    response = client.get("/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401


def test_valid_es256_token_is_accepted(client, ec_keypair):
    token = make_token(ec_keypair, algorithm="ES256", kid=TEST_EC_KID)
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["user_id"] == "11111111-1111-1111-1111-111111111111"


def test_hs256_token_is_rejected(client):
    # alg allowlist must reject HS256 outright - trusting a token's own
    # claimed algorithm to pick HS256 (keyed with the RSA/EC *public* key
    # bytes from the JWKS) is the classic algorithm-confusion forgery.
    now = int(time.time())
    claims = {
        "sub": "11111111-1111-1111-1111-111111111111",
        "aud": "authenticated",
        "iss": "https://test-project.supabase.co/auth/v1",
        "iat": now,
        "exp": now + 3600,
    }
    forged = jose_jwt.encode(claims, "any-secret-the-attacker-knows", algorithm="HS256", headers={"kid": TEST_KID})
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401


def test_none_algorithm_token_is_rejected(client):
    def _b64url(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    now = int(time.time())
    header = {"alg": "none", "typ": "JWT", "kid": TEST_KID}
    claims = {
        "sub": "11111111-1111-1111-1111-111111111111",
        "aud": "authenticated",
        "iss": "https://test-project.supabase.co/auth/v1",
        "iat": now,
        "exp": now + 3600,
    }
    forged = f"{_b64url(json.dumps(header).encode())}.{_b64url(json.dumps(claims).encode())}."
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401


def test_rsa_key_cannot_be_used_with_es256_header(client):
    # Defense in depth: the algorithm is cross-checked against the JWK's
    # own key type (kty), not only taken from the token header. TEST_KID
    # is an RSA key in the fixture JWKS; claiming alg=ES256 against it
    # must be rejected before any signature check is even attempted -
    # there is no valid signature to construct here, by design.
    def _b64url(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    now = int(time.time())
    header = {"alg": "ES256", "typ": "JWT", "kid": TEST_KID}
    claims = {
        "sub": "11111111-1111-1111-1111-111111111111",
        "aud": "authenticated",
        "iss": "https://test-project.supabase.co/auth/v1",
        "iat": now,
        "exp": now + 3600,
    }
    forged = f"{_b64url(json.dumps(header).encode())}.{_b64url(json.dumps(claims).encode())}.{_b64url(b'garbage-signature')}"
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401
