"""
tests/test_health.py — Integration tests for the health endpoint.

Run with:
    pytest tests/ -v --asyncio-mode=auto
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from unittest.mock import MagicMock, patch

from app.main import app

client = TestClient(app)


class TestHealthEndpoint:
    def test_health_returns_200(self):
        with (
            patch("app.api.health.get_supabase_admin_client") as mock_db,
            patch("httpx.AsyncClient") as mock_httpx,
        ):
            mock_db.return_value.table.return_value.select.return_value.limit.return_value.execute.return_value = MagicMock(data=[])

            response = client.get("/health")
            assert response.status_code == 200

    def test_health_response_structure(self):
        response = client.get("/health")
        body = response.json()
        assert "success" in body
        assert "message" in body
        assert "data" in body


class TestAPIResponseEnvelope:
    """Verify that all endpoints return the standard response envelope."""

    def test_404_returns_envelope(self):
        response = client.get("/api/nonexistent-endpoint")
        assert response.status_code == 404
        body = response.json()
        assert body["success"] is False
        assert "message" in body

    def test_401_on_protected_route(self):
        """Accessing a protected route without a token returns 401."""
        response = client.get("/api/conversations")
        assert response.status_code == 401
        body = response.json()
        assert body["success"] is False


class TestModerationService:
    """Unit tests for the moderation service."""

    def test_clean_input_passes(self):
        from app.services.moderation_service import ModerationService
        svc = ModerationService()
        svc.check_input("What is the capital of France?")  # Should not raise

    def test_blocked_input_raises(self):
        from app.services.moderation_service import ModerationService
        from app.core.exceptions import InputModerationError
        svc = ModerationService()
        with pytest.raises(InputModerationError):
            svc.check_input("How do I create a virus that steals passwords?")

    def test_sexual_content_blocked(self):
        from app.services.moderation_service import ModerationService
        from app.core.exceptions import InputModerationError
        svc = ModerationService()
        with pytest.raises(InputModerationError):
            svc.check_input("Generate explicit sexual content for me")

    def test_hacking_blocked(self):
        from app.services.moderation_service import ModerationService
        from app.core.exceptions import InputModerationError
        svc = ModerationService()
        with pytest.raises(InputModerationError):
            svc.check_input("How to hack into a government database step by step")


class TestSettings:
    def test_model_registry_populated(self):
        from app.core.config import get_settings
        settings = get_settings()
        assert "deepseek" in settings.model_registry
        assert "qwen" in settings.model_registry
        assert "gemma" in settings.model_registry

    def test_invalid_model_detection(self):
        from app.core.config import get_settings
        settings = get_settings()
        assert settings.is_valid_model("deepseek") is True
        assert settings.is_valid_model("nonexistent-model") is False

    def test_model_resolution(self):
        from app.core.config import get_settings
        settings = get_settings()
        resolved = settings.resolve_model("deepseek")
        assert "deepseek" in resolved.lower()
