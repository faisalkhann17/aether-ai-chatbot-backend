"""
core/config.py — Centralised application settings via Pydantic v2 BaseSettings.

All secrets are consumed exclusively from environment variables.
No defaults contain real credentials.
"""

from functools import lru_cache
from typing import Literal

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        protected_namespaces=(),  # allow fields named model_* (e.g. model_registry)
    )

    # ── Application ──────────────────────────────────────────────────────────
    app_name: str = "AI Chatbot Platform"
    app_version: str = "1.0.0"
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False

    # ── Supabase ─────────────────────────────────────────────────────────────
    supabase_url: str = Field(..., description="Supabase project URL")
    supabase_anon_key: str = Field(..., description="Supabase anon/public key")
    supabase_service_role_key: str = Field(..., description="Supabase service role key (keep secret)")

    # ── OpenRouter ───────────────────────────────────────────────────────────
    openrouter_api_key: str = Field(..., description="OpenRouter API key")
    openrouter_base_url: AnyHttpUrl = "https://openrouter.ai/api/v1"
    openrouter_timeout: int = Field(default=60, ge=10, le=300)
    openrouter_max_retries: int = Field(default=3, ge=0, le=5)

    # ── JWT / Auth ────────────────────────────────────────────────────────────
    # Modern Supabase projects sign JWTs asymmetrically (ES256, via rotating
    # JWKS keys) rather than with a single static HS256 secret. We verify
    # against the project's JWKS endpoint by default (see get_jwks_url()
    # below) and only fall back to jwt_secret/jwt_algorithm for older
    # projects still on the legacy static-secret (HS256) signing method.
    jwt_secret: str | None = Field(
        default=None,
        description="Legacy HS256 JWT secret. Leave unset for projects using "
        "asymmetric JWKS signing keys (the current Supabase default).",
    )
    jwt_algorithm: str = "HS256"  # only used for the legacy jwt_secret path above
    access_token_expire_minutes: int = 60 * 24 * 7  # 7 days

    def get_jwks_url(self) -> str:
        """Supabase's public JWKS endpoint for verifying asymmetric JWTs."""
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"

    # ── CORS ──────────────────────────────────────────────────────────────────
    frontend_url: str = Field(default="http://localhost:3000")
    # NOTE: kept as a raw `str` (not list[str]) on purpose. pydantic-settings
    # attempts to JSON-decode env values for complex/collection types *before*
    # any field_validator runs, which raises a SettingsError on a plain
    # comma-separated string like "http://a.com,http://b.com". Parsing it
    # ourselves in get_cors_origins() avoids that crash entirely.
    allowed_origins: str = Field(default="")

    def get_cors_origins(self) -> list[str]:
        """Return the effective CORS origin list, always including frontend_url."""
        origins: set[str] = set()
        if self.allowed_origins:
            origins.update(
                origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()
            )
        origins.add(self.frontend_url)
        if self.environment == "development":
            origins.update([
                "http://localhost:3000",
                "http://localhost:3001",
                "http://127.0.0.1:3000",
            ])
        return list(origins)

    # ── AI Model Registry ─────────────────────────────────────────────────────
    # NOTE: This dict is now only consulted by ModelCatalogService as a static
    # fallback if OpenRouter's live /models endpoint is ever unreachable. The
    # source of truth in normal operation is the live, periodically-refreshed
    # catalog — see services/model_catalog_service.py.
    model_registry: dict[str, str] = {
        "deepseek": "deepseek/deepseek-chat-v3.1:free",
        "qwen": "qwen/qwen3-235b-a22b:free",
        "gemma": "google/gemma-4-31b-it:free",
    }
    default_model: str = "deepseek"

    def resolve_model(self, alias: str) -> str:
        """Resolve a model alias/id to a concrete OpenRouter model string.

        Delegates to the live model catalog (refreshed periodically from
        OpenRouter) so this always points at a model that's actually free
        and available right now, rather than a value pinned at deploy time.
        Imported locally to avoid a module-level circular import with
        model_catalog_service (which itself depends on get_settings()).
        """
        from app.services.model_catalog_service import get_model_catalog_service
        return get_model_catalog_service().resolve_alias(alias)

    def is_valid_model(self, alias: str) -> bool:
        from app.services.model_catalog_service import get_model_catalog_service
        return get_model_catalog_service().is_valid_model(alias)

    # ── Pagination ────────────────────────────────────────────────────────────
    default_page_size: int = 20
    max_page_size: int = 100

    # ── Rate limiting (simple in-process) ────────────────────────────────────
    rate_limit_requests: int = 60       # per window
    rate_limit_window_seconds: int = 60

    # ── Host security (production TrustedHostMiddleware) ────────────────────
    # Comma-separated list of allowed `Host` header values. Defaults cover
    # Render's free-tier subdomain; override via BACKEND_ALLOWED_HOSTS once
    # a custom domain is attached.
    backend_allowed_hosts: str = Field(default="*.onrender.com")

    def get_allowed_hosts(self) -> list[str]:
        return [h.strip() for h in self.backend_allowed_hosts.split(",") if h.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached settings singleton — safe to call anywhere."""
    return Settings()