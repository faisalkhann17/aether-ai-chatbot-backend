"""
tests/test_middleware.py — Tests for cross-cutting middleware behavior.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


class TestRequestIDMiddleware:
    def test_request_id_header_present(self):
        response = client.get("/health")
        assert "X-Request-ID" in response.headers

    def test_request_id_is_echoed_back(self):
        custom_id = "test-correlation-id-123"
        response = client.get("/health", headers={"X-Request-ID": custom_id})
        assert response.headers["X-Request-ID"] == custom_id

    def test_request_id_unique_per_request_when_not_supplied(self):
        r1 = client.get("/health")
        r2 = client.get("/health")
        assert r1.headers["X-Request-ID"] != r2.headers["X-Request-ID"]
