"""
services/model_catalog_service.py — Live catalog of free OpenRouter models.

Why this exists: the previous approach pinned exact OpenRouter model strings
in Settings.model_registry at deploy time (e.g. "deepseek" -> a specific
model id). Those pins go stale — OpenRouter's free-tier lineup changes as
providers add/remove free access — and a wrong/deprecated pin causes hard
failures or, worse, silently resolves to the wrong model entirely (this is
what caused the earlier title-generation bug: the "deepseek" alias was
pinned to an unrelated reasoning model).

This service instead fetches GET /models from OpenRouter directly, filters
to models with zero prompt AND completion cost, and caches the result
in-process with a TTL. The cache is refreshed proactively by a background
task (see main.py's lifespan) so normal requests never pay the network cost.

If OpenRouter is ever unreachable, refresh() logs and leaves the previous
cache untouched — and if there's no previous cache yet (e.g. failure on the
very first boot), get_models() falls back to a small static pin list so the
app never has zero selectable models.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, asdict

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
CACHE_TTL_SECONDS = 60 * 60  # the free catalog doesn't change minute to minute

# Legacy short aliases the rest of the codebase (and older clients) may still
# send instead of a full OpenRouter model id. Required by the assignment spec
# — these three families must always resolve to *something* selectable, even
# if OpenRouter is completely unreachable.
REQUIRED_FAMILIES = ("deepseek", "qwen", "gemma")

# Last-resort static fallback, only used if the live fetch has never
# succeeded. Picked to match real, currently-known-free OpenRouter slugs for
# each required family (corrected from the previous hardcoded registry,
# which had drifted to unrelated models).
_FALLBACK_MODELS: list[dict] = [
    {"id": "deepseek/deepseek-chat-v3.1:free", "name": "DeepSeek Chat V3.1", "family": "deepseek", "context_length": 64000},
    {"id": "qwen/qwen3-235b-a22b:free", "name": "Qwen3 235B", "family": "qwen", "context_length": 131072},
    {"id": "google/gemma-3-27b-it:free", "name": "Gemma 3 27B", "family": "gemma", "context_length": 96000},
]


@dataclass
class FreeModel:
    id: str
    name: str
    context_length: int | None
    family: str | None  # "deepseek" / "qwen" / "gemma" / None for everything else


def _detect_family(model_id: str) -> str | None:
    head = model_id.lower().split("/")[0]
    for family in REQUIRED_FAMILIES:
        if family == head or family in model_id.lower():
            return family
    return None


class ModelCatalogService:
    """Fetches and caches the live list of free OpenRouter models."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._cache: list[FreeModel] = []
        self._last_refreshed: float = 0.0

    @property
    def is_stale(self) -> bool:
        return (time.monotonic() - self._last_refreshed) > CACHE_TTL_SECONDS

    async def refresh(self) -> None:
        """
        Fetch the live free-model list from OpenRouter.

        Never raises — any failure is logged and the existing cache (or the
        static fallback, if the cache is still empty) is left in place, so a
        transient OpenRouter outage never breaks model selection.
        """
        try:
            headers = {}
            if self._settings.openrouter_api_key:
                headers["Authorization"] = f"Bearer {self._settings.openrouter_api_key}"

            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(OPENROUTER_MODELS_URL, headers=headers)
                response.raise_for_status()
                payload = response.json()

            free_models: list[FreeModel] = []
            for m in payload.get("data", []):
                pricing = m.get("pricing") or {}
                is_free = pricing.get("prompt") == "0" and pricing.get("completion") == "0"
                if not is_free:
                    continue
                model_id = m.get("id", "")
                if not model_id:
                    continue
                free_models.append(
                    FreeModel(
                        id=model_id,
                        name=m.get("name") or model_id,
                        context_length=m.get("context_length"),
                        family=_detect_family(model_id),
                    )
                )

            if free_models:
                self._cache = free_models
                self._last_refreshed = time.monotonic()
                logger.info("Model catalog refreshed: %d free models available", len(free_models))
            else:
                logger.warning("OpenRouter returned zero free models on refresh; keeping previous list")

        except Exception as exc:  # noqa: BLE001 — refresh must never propagate
            logger.warning("Model catalog refresh failed, using cached/fallback list: %s", exc)

    def get_models(self) -> list[dict]:
        """Current free-model list (live cache, or the static fallback if empty)."""
        if not self._cache:
            return [dict(m) for m in _FALLBACK_MODELS]
        return [asdict(m) for m in self._cache]

    def resolve_alias(self, alias_or_id: str) -> str:
        """
        Resolve anything the rest of the app might pass in as a "model":
        - a legacy family alias ("deepseek"/"qwen"/"gemma") -> the current
          best live match for that family (or the static pin as a backstop)
        - an exact id already present in the live/fallback list -> passthrough
        - anything unrecognized -> falls back to the default family
        """
        value = (alias_or_id or "").strip()
        models = self.get_models()

        if value in REQUIRED_FAMILIES:
            match = next((m for m in models if m.get("family") == value), None)
            if match:
                return match["id"]
            return next(m["id"] for m in _FALLBACK_MODELS if m["family"] == value)

        if any(m["id"] == value for m in models):
            return value

        default_family = self._settings.default_model
        if value != default_family:
            return self.resolve_alias(default_family)
        # default_family itself isn't resolvable from any source — last resort
        return _FALLBACK_MODELS[0]["id"]

    def is_valid_model(self, alias_or_id: str) -> bool:
        value = (alias_or_id or "").strip()
        if value in REQUIRED_FAMILIES:
            return True
        return any(m["id"] == value for m in self.get_models())


_model_catalog_service: ModelCatalogService | None = None


def get_model_catalog_service() -> ModelCatalogService:
    global _model_catalog_service
    if _model_catalog_service is None:
        _model_catalog_service = ModelCatalogService()
    return _model_catalog_service
