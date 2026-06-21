"""
api/auth.py — Authentication endpoints.

All Supabase auth operations are delegated to SupabaseAuthService.
JWTs are never generated here — they come from Supabase directly.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.core.security import CurrentUser, get_current_user
from app.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    LoginRequest,
    ResetPasswordRequest,
    SignUpRequest,
    UserProfile,
)
from app.schemas.common import APIResponse
from app.services.supabase_service import (
    SupabaseAuthService,
    get_supabase_admin_client,
    get_supabase_client,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
logger = logging.getLogger(__name__)


def _auth_service() -> SupabaseAuthService:
    return SupabaseAuthService(get_supabase_client())


# ── Sign Up ────────────────────────────────────────────────────────────────────

@router.post(
    "/signup",
    response_model=APIResponse[AuthResponse],
    status_code=201,
    summary="Register a new user with email and password",
)
async def sign_up(
    body: SignUpRequest,
    service: SupabaseAuthService = Depends(_auth_service),
) -> APIResponse:
    data = await service.sign_up(
        email=body.email,
        password=body.password,
        full_name=body.full_name,
    )
    return APIResponse.ok(
        data=AuthResponse(**data),
        message="Account created. Please check your email to verify your address.",
    )


# ── Login ──────────────────────────────────────────────────────────────────────

@router.post(
    "/login",
    response_model=APIResponse[AuthResponse],
    summary="Log in with email and password",
)
async def login(
    body: LoginRequest,
    service: SupabaseAuthService = Depends(_auth_service),
) -> APIResponse:
    data = await service.sign_in_with_password(email=body.email, password=body.password)
    return APIResponse.ok(data=AuthResponse(**data), message="Logged in successfully.")


# ── Logout ─────────────────────────────────────────────────────────────────────

@router.post(
    "/logout",
    response_model=APIResponse[None],
    summary="Invalidate the current session",
)
async def logout(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    service: SupabaseAuthService = Depends(_auth_service),
) -> APIResponse:
    # Extract token for server-side sign-out
    auth_header = request.headers.get("Authorization", "")
    token = auth_header.replace("Bearer ", "").strip()
    await service.sign_out(token)
    return APIResponse.ok(message="Logged out successfully.")


# ── Forgot Password ────────────────────────────────────────────────────────────

@router.post(
    "/forgot-password",
    response_model=APIResponse[None],
    summary="Send a password reset email",
)
async def forgot_password(
    body: ForgotPasswordRequest,
    settings: Settings = Depends(get_settings),
    service: SupabaseAuthService = Depends(_auth_service),
) -> APIResponse:
    redirect_url = f"{settings.frontend_url}/reset-password"
    await service.reset_password_for_email(email=body.email, redirect_url=redirect_url)
    # Always return success to avoid user enumeration
    return APIResponse.ok(
        message="If an account with that email exists, a reset link has been sent."
    )


# ── Reset Password ──────────────────────────────────────────────────────────────

@router.post(
    "/reset-password",
    response_model=APIResponse[None],
    summary="Complete a password reset using the recovery access token",
)
async def reset_password(
    body: ResetPasswordRequest,
    service: SupabaseAuthService = Depends(_auth_service),
) -> APIResponse:
    """
    Completes the forgot-password flow.

    The Supabase reset-password email links to `{frontend_url}/reset-password
    #access_token=...&type=recovery`. The frontend's Supabase client SDK
    detects that token directly and can call `auth.updateUser({password})`
    on its own — this endpoint exists as the equivalent server-side path so
    a reset can also be completed by any API consumer that isn't running
    the Supabase JS client (e.g. a mobile app, a script, or for testing).
    """
    await service.reset_password(
        access_token=body.access_token,
        new_password=body.new_password,
    )
    return APIResponse.ok(message="Password updated successfully. You can now log in.")


# ── Current User ───────────────────────────────────────────────────────────────

@router.get(
    "/me",
    response_model=APIResponse[UserProfile],
    summary="Get the authenticated user's profile",
)
async def get_me(
    current_user: CurrentUser = Depends(get_current_user),
) -> APIResponse:
    """
    Returns the authenticated user's profile.

    The id/email come straight from the verified JWT (no extra network
    call needed). full_name/avatar_url are read from the `profiles` table,
    which is populated automatically by a DB trigger on signup — this is
    the "Profiles — user-level data" table from the schema requirements.
    """
    full_name: str | None = None
    avatar_url: str | None = None

    try:
        db = get_supabase_admin_client()
        result = (
            db.table("profiles")
            .select("full_name, avatar_url")
            .eq("id", str(current_user.id))
            .maybe_single()
            .execute()
        )
        if result and result.data:
            full_name = result.data.get("full_name")
            avatar_url = result.data.get("avatar_url")
    except Exception as exc:  # noqa: BLE001 — profile lookup must never break auth
        logger.warning("Could not load profile row for %s: %s", current_user.id, exc)

    profile = UserProfile(
        id=str(current_user.id),
        email=current_user.email,
        full_name=full_name,
        avatar_url=avatar_url,
    )
    return APIResponse.ok(data=profile, message="Profile retrieved.")


# ── Google OAuth ───────────────────────────────────────────────────────────────

@router.get(
    "/oauth/google",
    response_model=APIResponse[dict],
    summary="Get Google OAuth redirect URL",
)
async def google_oauth(
    settings: Settings = Depends(get_settings),
    service: SupabaseAuthService = Depends(_auth_service),
) -> APIResponse:
    redirect_url = f"{settings.frontend_url}/auth/callback"
    oauth_url = service.get_oauth_url(provider="google", redirect_url=redirect_url)
    return APIResponse.ok(
        data={"url": oauth_url},
        message="Redirect the user to this URL to authenticate with Google.",
    )
