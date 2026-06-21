"""
tests/test_auth.py — Tests for authentication endpoint validation and access control.

These tests avoid hitting Supabase's network entirely: FastAPI/Pydantic
validates the request body before the route body executes, so invalid
payloads return 422 without any outbound call. Auth-required routes are
exercised with no token / a malformed token, which fail locally inside
core/security.py's JWT verification — also no network involved.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


class TestMeEndpoint:
    def test_me_requires_auth(self):
        response = client.get("/api/auth/me")
        assert response.status_code == 401
        assert response.json()["success"] is False

    def test_me_rejects_garbage_token(self):
        response = client.get(
            "/api/auth/me", headers={"Authorization": "Bearer not-a-real-jwt"}
        )
        assert response.status_code == 401


class TestResetPasswordValidation:
    def test_rejects_short_password(self):
        response = client.post(
            "/api/auth/reset-password",
            json={"access_token": "dummy", "new_password": "short"},
        )
        assert response.status_code == 422

    def test_requires_access_token_field(self):
        response = client.post(
            "/api/auth/reset-password",
            json={"new_password": "a-valid-long-password"},
        )
        assert response.status_code == 422


class TestSignupValidation:
    def test_rejects_invalid_email(self):
        response = client.post(
            "/api/auth/signup",
            json={"email": "not-an-email", "password": "validpassword123"},
        )
        assert response.status_code == 422

    def test_rejects_short_password(self):
        response = client.post(
            "/api/auth/signup",
            json={"email": "valid@example.com", "password": "short"},
        )
        assert response.status_code == 422


class TestLoginValidation:
    def test_rejects_missing_password(self):
        response = client.post(
            "/api/auth/login",
            json={"email": "valid@example.com"},
        )
        assert response.status_code == 422
