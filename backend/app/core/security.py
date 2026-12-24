"""JWT verification for Supabase-issued access tokens.

Every private endpoint depends on `get_current_user_id`, which verifies the
token's signature, expiry, issuer and audience against Supabase's JWKS
endpoint, and returns the user id taken from the token's `sub` claim. The
user id is never taken from a request body or query param.
"""

import logging
import time
from dataclasses import dataclass

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import jwt
from jose.exceptions import JWTError

from app.core.config import Settings, get_settings

logger = logging.getLogger("app.auth")

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class _CachedJWKS:
    keys: list[dict]
    fetched_at: float


class JWKSClient:
    """Fetches and caches a JWKS document. One instance per process; tests
    can construct their own with a different jwks_url or inject keys."""

    def __init__(self, jwks_url: str, ttl_seconds: int = 300) -> None:
        self.jwks_url = jwks_url
        self.ttl_seconds = ttl_seconds
        self._cache: _CachedJWKS | None = None

    def _is_fresh(self) -> bool:
        return self._cache is not None and (time.time() - self._cache.fetched_at) < self.ttl_seconds

    def get_keys(self) -> list[dict]:
        if self._is_fresh():
            return self._cache.keys  # type: ignore[union-attr]
        if not self.jwks_url:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="JWKS URL is not configured",
            )
        try:
            response = httpx.get(self.jwks_url, timeout=5.0)
            response.raise_for_status()
            keys = response.json().get("keys", [])
        except httpx.HTTPError as exc:
            logger.error("jwks_fetch_failed", extra={"path": self.jwks_url})
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not verify token: identity provider unreachable",
            ) from exc
        self._cache = _CachedJWKS(keys=keys, fetched_at=time.time())
        return keys

    def find_key(self, kid: str | None) -> dict | None:
        for key in self.get_keys():
            if kid is None or key.get("kid") == kid:
                return key
        return None

    def invalidate(self) -> None:
        self._cache = None


_jwks_client: JWKSClient | None = None


def get_jwks_client(settings: Settings = Depends(get_settings)) -> JWKSClient:
    global _jwks_client
    if _jwks_client is None or _jwks_client.jwks_url != settings.supabase_jwks_url:
        _jwks_client = JWKSClient(settings.supabase_jwks_url)
    return _jwks_client


# Only asymmetric algorithms are accepted. HS256 is rejected even if a
# token claims it, because HS256 verification with an RSA/EC public key
# (published in the JWKS) is the classic "algorithm confusion" attack:
# an attacker who knows the public key can forge an HS256-signed token
# that would otherwise verify. "none" is rejected for the obvious reason.
ALLOWED_ALGORITHMS = {"RS256", "ES256"}

# What algorithm a JWK's key type is allowed to be used with - the
# algorithm is derived from the key itself, never trusted from the
# token header alone, so a token cannot claim ES256 against an RSA key.
_KTY_TO_ALGORITHM = {"RSA": "RS256", "EC": "ES256"}


def verify_access_token(token: str, settings: Settings, jwks_client: JWKSClient) -> dict:
    """Verifies signature, expiry, issuer and audience. Raises HTTPException(401)
    on any failure. Returns the decoded claims on success."""
    try:
        unverified_header = jwt.get_unverified_header(token)
    except JWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc

    header_algorithm = unverified_header.get("alg")
    if header_algorithm not in ALLOWED_ALGORITHMS:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unsupported token algorithm")

    kid = unverified_header.get("kid")
    signing_key = jwks_client.find_key(kid)
    if signing_key is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    key_algorithm = _KTY_TO_ALGORITHM.get(signing_key.get("kty"))
    if key_algorithm is None or key_algorithm != header_algorithm:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unsupported token algorithm")

    try:
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=[key_algorithm],
            audience=settings.supabase_jwt_aud,
            issuer=settings.supabase_jwt_issuer,
            options={"require_sub": True, "require_exp": True},
        )
    except JWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token") from exc

    if not claims.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    return claims


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
    jwks_client: JWKSClient = Depends(get_jwks_client),
) -> str:
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")

    claims = verify_access_token(credentials.credentials, settings, jwks_client)
    return str(claims["sub"])
