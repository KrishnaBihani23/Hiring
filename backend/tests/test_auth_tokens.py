"""Verifies the real JWT verification path (app.core.security) against a
fake JWKS: missing token, invalid signature, expired token, wrong audience,
wrong issuer, and a valid token succeeding."""

from cryptography.hazmat.primitives.asymmetric import rsa

from tests.conftest import make_token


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
