"""
core/security.py — JWT verification and FastAPI auth dependency.

Validates Supabase-issued JWTs without making a network call on the hot path
(the JWKS keyset is fetched once and cached in-process; PyJWKClient handles
its own TTL-based refresh). The get_current_user() dependency is injected
into every protected route.

Why JWKS instead of a static secret:
Supabase now signs JWTs asymmetrically by default — each project rotates a
set of public/private key pairs (commonly ES256 / ECC P-256) rather than
sharing one static HS256 secret between the auth server and every API
consumer. We verify signatures against the project's public JWKS endpoint,
which works for any algorithm Supabase issues without needing the private
key. Older Supabase projects that still use the legacy static HS256 secret
are supported via the jwt_secret fallback below.
"""

from __future__ import annotations

import logging
from uuid import UUID

import jwt
from fastapi import Depends, Header
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientError

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, InvalidTokenError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)

# Algorithms Supabase may sign with on the asymmetric (JWKS) path.
# Restricting this list (rather than trusting whatever the token header
# claims) prevents algorithm-confusion attacks against the verification step.
_JWKS_ALGORITHMS = ["ES256", "RS256"]

# One PyJWKClient per JWKS URL, reused across requests. PyJWKClient caches
# the fetched keyset internally and only re-fetches when a kid isn't found
# or the cache TTL expires — so this does NOT mean a network call per request.
_jwks_clients: dict[str, PyJWKClient] = {}


def _get_jwks_client(jwks_url: str) -> PyJWKClient:
    client = _jwks_clients.get(jwks_url)
    if client is None:
        client = PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)
        _jwks_clients[jwks_url] = client
    return client


class CurrentUser:
    """Lightweight representation of the authenticated user extracted from JWT."""

    __slots__ = ("id", "email", "role")

    def __init__(self, user_id: str, email: str, role: str = "authenticated") -> None:
        self.id: UUID = UUID(user_id)
        self.email: str = email
        self.role: str = role

    def __repr__(self) -> str:
        return f"<CurrentUser id={self.id} email={self.email}>"


def _extract_bearer_token(
    credentials: HTTPAuthorizationCredentials | None,
    authorization: str | None,
) -> str:
    """Pull the raw JWT string from either the bearer scheme or the raw header."""
    if credentials and credentials.scheme.lower() == "bearer":
        return credentials.credentials
    if authorization:
        parts = authorization.split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1]
    raise AuthenticationError("Missing or malformed Authorization header.")


def decode_supabase_jwt(token: str, settings: Settings) -> dict:
    """
    Decode and verify a Supabase JWT.

    Branches on the token's declared algorithm:
      - HS256  -> verified against the legacy static jwt_secret (if configured)
      - ES256/RS256 -> verified against the project's public JWKS keyset

    Note this branch is safe against algorithm-confusion attacks: the HS256
    path never uses a JWKS-derived public key as its HMAC secret (it only
    ever uses our own settings.jwt_secret), and the JWKS path's `algorithms`
    argument is restricted to _JWKS_ALGORITHMS rather than trusting the
    token's header.
    """
    try:
        unverified_header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        logger.debug("JWT header decode failed: %s", exc)
        raise InvalidTokenError("Invalid token. Please log in again.")

    alg = unverified_header.get("alg")

    try:
        if alg == "HS256":
            if not settings.jwt_secret:
                raise InvalidTokenError(
                    "This token was signed with the legacy HS256 method, but no "
                    "JWT_SECRET is configured on this server."
                )
            payload = jwt.decode(
                token,
                settings.jwt_secret,
                algorithms=["HS256"],
                options={"verify_aud": False},  # Supabase does not always set `aud`
            )
        else:
            jwks_client = _get_jwks_client(settings.get_jwks_url())
            signing_key = jwks_client.get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=_JWKS_ALGORITHMS,
                options={"verify_aud": False},
            )
        return payload

    except jwt.ExpiredSignatureError:
        raise InvalidTokenError("Token has expired. Please log in again.")
    except PyJWKClientError as exc:
        # Covers: unknown kid, JWKS fetch/network failure, no matching key
        logger.warning("JWKS lookup failed: %s", exc)
        raise InvalidTokenError("Invalid token. Please log in again.")
    except jwt.InvalidTokenError as exc:
        logger.debug("JWT decode failed: %s", exc)
        raise InvalidTokenError("Invalid token. Please log in again.")


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> CurrentUser:
    """
    FastAPI dependency — resolves and returns the authenticated user.

    Raises AuthenticationError / InvalidTokenError (→ 401) on failure.
    Inject into any route that requires authentication:

        @router.get("/protected")
        async def protected(user: CurrentUser = Depends(get_current_user)):
            ...
    """
    token = _extract_bearer_token(credentials, authorization)
    payload = decode_supabase_jwt(token, settings)

    user_id: str | None = payload.get("sub")
    email: str | None = payload.get("email")

    if not user_id:
        raise InvalidTokenError("Token missing user identifier.")

    return CurrentUser(
        user_id=user_id,
        email=email or "",
        role=payload.get("role", "authenticated"),
    )