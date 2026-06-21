"""
api/health.py — System health check endpoint.

GET /health returns the status of:
  - The API itself
  - Supabase connectivity
  - OpenRouter connectivity
"""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.common import APIResponse, HealthStatus
from app.services.supabase_service import get_supabase_admin_client

router = APIRouter(tags=["Health"])
logger = logging.getLogger(__name__)


@router.get(
    "/health",
    response_model=APIResponse[dict],
    summary="System health check",
    include_in_schema=True,
)
async def health_check(
    settings: Settings = Depends(get_settings),
) -> APIResponse:
    """
    Returns the health status of the API and its upstream dependencies.

    This endpoint does NOT require authentication so that load balancers
    and monitoring services can poll it freely.
    """
    results: dict[str, HealthStatus] = {}

    # ── API ────────────────────────────────────────────────────────────────────
    results["api"] = HealthStatus(status="ok")

    # ── Supabase ───────────────────────────────────────────────────────────────
    try:
        db = get_supabase_admin_client()
        # Lightweight ping: count profiles rows (RLS-bypassed by service role)
        db.table("profiles").select("id", count="exact").limit(1).execute()
        results["supabase"] = HealthStatus(status="ok")
    except Exception as exc:
        logger.warning("Supabase health check failed: %s", exc)
        results["supabase"] = HealthStatus(status="down", message=str(exc)[:100])

    # ── OpenRouter ─────────────────────────────────────────────────────────────
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                "https://openrouter.ai/api/v1/models",
                headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
            )
        if response.status_code == 200:
            results["openrouter"] = HealthStatus(status="ok")
        else:
            results["openrouter"] = HealthStatus(
                status="degraded",
                message=f"HTTP {response.status_code}",
            )
    except Exception as exc:
        logger.warning("OpenRouter health check failed: %s", exc)
        results["openrouter"] = HealthStatus(status="down", message=str(exc)[:100])

    # ── Overall status ─────────────────────────────────────────────────────────
    statuses = [r.status for r in results.values()]
    overall = "ok" if all(s == "ok" for s in statuses) else (
        "degraded" if any(s == "ok" for s in statuses) else "down"
    )

    return APIResponse.ok(
        data={
            "status": overall,
            "version": settings.app_version,
            "environment": settings.environment,
            "services": {k: v.model_dump() for k, v in results.items()},
        },
        message=f"API is {overall}.",
    )
