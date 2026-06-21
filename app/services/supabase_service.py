"""
services/supabase_service.py — Supabase client factory and auth operations.

Uses the official supabase-py SDK. The service role client is used server-side
for privileged operations; the anon client is used for user-facing auth flows.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

from supabase import Client, ClientOptions, create_client

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError, SupabaseError

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_supabase_client() -> Client:
    """Return the Supabase anon client (singleton)."""
    settings = get_settings()
    return create_client(
        settings.supabase_url,
        settings.supabase_anon_key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


@lru_cache(maxsize=1)
def get_supabase_admin_client() -> Client:
    """
    Return the Supabase service-role client (singleton).

    WARNING: This client bypasses RLS. Use only for server-side operations
    that require elevated privileges (e.g. inserting messages on behalf of users).
    """
    settings = get_settings()
    return create_client(
        settings.supabase_url,
        settings.supabase_service_role_key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


class SupabaseAuthService:
    """Thin wrapper around Supabase Auth SDK operations."""

    def __init__(self, client: Client | None = None) -> None:
        self._client = client or get_supabase_client()

    # ── Sign Up ───────────────────────────────────────────────────────────────

    async def sign_up(
        self,
        email: str,
        password: str,
        full_name: str | None = None,
    ) -> dict[str, Any]:
        try:
            response = self._client.auth.sign_up({
                "email": email,
                "password": password,
                "options": {
                    "data": {"full_name": full_name} if full_name else {},
                },
            })
            if response.user is None:
                raise AuthenticationError("Sign-up failed. Please check your details.")
            return _serialize_auth_response(response)
        except AuthenticationError:
            raise
        except Exception as exc:
            logger.error("Supabase sign_up error: %s", exc)
            _raise_supabase_error(exc)

    # ── Sign In ───────────────────────────────────────────────────────────────

    async def sign_in_with_password(self, email: str, password: str) -> dict[str, Any]:
        try:
            response = self._client.auth.sign_in_with_password({
                "email": email,
                "password": password,
            })
            if response.session is None:
                raise AuthenticationError("Invalid email or password.")
            return _serialize_auth_response(response)
        except AuthenticationError:
            raise
        except Exception as exc:
            logger.error("Supabase sign_in error: %s", exc)
            _raise_supabase_error(exc)

    # ── Sign Out ──────────────────────────────────────────────────────────────

    async def sign_out(self, access_token: str) -> None:
        try:
            # Set session so the server-side sign-out is scoped to this user
            self._client.auth.set_session(access_token, "")
            self._client.auth.sign_out()
        except Exception as exc:
            logger.warning("Supabase sign_out error (non-fatal): %s", exc)

    # ── Forgot Password ───────────────────────────────────────────────────────

    async def reset_password_for_email(self, email: str, redirect_url: str) -> None:
        try:
            self._client.auth.reset_password_email(email, {"redirect_to": redirect_url})
        except Exception as exc:
            logger.error("Supabase reset_password error: %s", exc)
            _raise_supabase_error(exc)

    # ── Complete Password Reset ───────────────────────────────────────────────

    async def reset_password(self, access_token: str, new_password: str) -> None:
        """
        Completes a password reset given the recovery access token issued
        by the link sent from reset_password_for_email().
        """
        try:
            # Scope the client to the recovery session before updating —
            # mirrors the pattern used in sign_out() above.
            self._client.auth.set_session(access_token, "")
            self._client.auth.update_user({"password": new_password})
        except Exception as exc:
            logger.error("Supabase reset_password (update) error: %s", exc)
            _raise_supabase_error(exc)

    # ── Get User ──────────────────────────────────────────────────────────────

    async def get_user(self, access_token: str) -> dict[str, Any]:
        try:
            response = self._client.auth.get_user(access_token)
            if response.user is None:
                raise AuthenticationError("User not found.")
            user = response.user
            return {
                "id": str(user.id),
                "email": user.email or "",
                "full_name": (user.user_metadata or {}).get("full_name"),
                "avatar_url": (user.user_metadata or {}).get("avatar_url"),
            }
        except AuthenticationError:
            raise
        except Exception as exc:
            logger.error("Supabase get_user error: %s", exc)
            _raise_supabase_error(exc)

    # ── OAuth URL ─────────────────────────────────────────────────────────────

    def get_oauth_url(self, provider: str, redirect_url: str) -> str:
        try:
            response = self._client.auth.sign_in_with_oauth({
                "provider": provider,
                "options": {"redirect_to": redirect_url},
            })
            return response.url
        except Exception as exc:
            logger.error("Supabase OAuth URL error: %s", exc)
            _raise_supabase_error(exc)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _serialize_auth_response(response: Any) -> dict[str, Any]:
    user = response.user
    session = response.session
    return {
        "user": {
            "id": str(user.id),
            "email": user.email or "",
            "full_name": (user.user_metadata or {}).get("full_name"),
            "avatar_url": (user.user_metadata or {}).get("avatar_url"),
        },
        "tokens": {
            "access_token": session.access_token if session else "",
            "refresh_token": session.refresh_token if session else "",
            "token_type": "bearer",
            "expires_in": session.expires_in if session else 0,
        },
    }


def _raise_supabase_error(exc: Exception) -> None:
    """Translate raw Supabase / network exceptions to our AppException hierarchy."""
    msg = str(exc).lower()
    if "invalid" in msg or "credentials" in msg or "password" in msg:
        raise AuthenticationError("Invalid credentials.")
    if "email" in msg and "confirm" in msg:
        raise AuthenticationError("Please verify your email before logging in.")
    raise SupabaseError(detail=str(exc))
