"""
main.py — FastAPI application factory and entry point.

Run locally:
    uvicorn app.main:app --reload --port 8000

Production (via Dockerfile):
    uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 2
"""

from __future__ import annotations

import asyncio
import logging
import logging.config
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from app.api import auth, chat, conversations, health
from app.core.config import get_settings
from app.middleware.error_handler import register_exception_handlers
from app.middleware.no_cache import NoCacheMiddleware
from app.middleware.request_id import RequestIDMiddleware
from app.services.model_catalog_service import CACHE_TTL_SECONDS, get_model_catalog_service
from app.services.openrouter_service import get_openrouter_service

# ── Logging ────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


# ── Lifespan ───────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info(
        "🚀 %s v%s starting in '%s' mode",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )

    # Pre-warm the OpenRouter HTTPX client
    get_openrouter_service()

    # Populate the live free-model catalog before serving traffic, so the
    # very first request already sees real data instead of the static
    # fallback. A background task then keeps it fresh without making any
    # request pay the network cost.
    catalog = get_model_catalog_service()
    await catalog.refresh()
    logger.info("Model catalog ready: %d free models", len(catalog.get_models()))

    async def _refresh_loop() -> None:
        while True:
            await asyncio.sleep(CACHE_TTL_SECONDS)
            await catalog.refresh()

    refresh_task = asyncio.create_task(_refresh_loop())

    yield

    logger.info("Shutting down — closing HTTP clients...")
    refresh_task.cancel()
    await get_openrouter_service().close()


# ── Application factory ────────────────────────────────────────────────────────

def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Production-ready AI Chatbot Platform Backend.\n\n"
            "Supports multiple AI models via OpenRouter, real-time SSE streaming, "
            "Supabase authentication, and two-layer content moderation."
        ),
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url="/redoc" if settings.environment != "production" else None,
        openapi_url="/openapi.json" if settings.environment != "production" else None,
        lifespan=lifespan,
    )

    # ── Middleware ─────────────────────────────────────────────────────────────
    # Order matters: middleware added last wraps outermost, so RequestIDMiddleware
    # (added first here) ends up running closest to the route handler, ensuring
    # request.state.request_id is available to everything inside — including the
    # exception handlers registered below.

    app.add_middleware(RequestIDMiddleware)

    # Prevent any cache (browser, proxy, CDN) from ever storing or reusing
    # a /api/* response across users — see middleware/no_cache.py docstring.
    app.add_middleware(NoCacheMiddleware)

    # CORS — must be registered before routers
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.get_cors_origins(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    # Trusted host protection in production
    if settings.environment == "production":
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=settings.get_allowed_hosts(),
        )

    # ── Exception handlers ─────────────────────────────────────────────────────
    register_exception_handlers(app)

    # ── Routers ────────────────────────────────────────────────────────────────
    api_prefix = "/api"

    app.include_router(health.router)                                  # /health
    app.include_router(auth.router, prefix=api_prefix)                 # /api/auth/...
    app.include_router(conversations.router, prefix=api_prefix)        # /api/conversations/...
    app.include_router(chat.router, prefix=api_prefix)                 # /api/chat/...

    return app


app = create_app()