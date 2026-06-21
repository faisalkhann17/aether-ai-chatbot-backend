"""
tests/test_rate_limiter.py — Unit tests for the in-process rate limiter.
"""

from __future__ import annotations

import asyncio

import pytest

from app.core.config import Settings
from app.core.exceptions import RateLimitError
from app.core.security import CurrentUser
from app.middleware.rate_limiter import _buckets, _check_and_record, enforce_rate_limit


class TestCheckAndRecord:
    def setup_method(self):
        _buckets.clear()

    def test_allows_requests_under_limit(self):
        for _ in range(3):
            assert _check_and_record("user-a", limit=3, window_seconds=60) is None

    def test_blocks_requests_over_limit(self):
        for _ in range(3):
            _check_and_record("user-b", limit=3, window_seconds=60)
        retry_after = _check_and_record("user-b", limit=3, window_seconds=60)
        assert retry_after is not None
        assert retry_after >= 0

    def test_limits_are_isolated_per_key(self):
        for _ in range(3):
            _check_and_record("user-c", limit=3, window_seconds=60)
        # A different key/user must not be affected by user-c's bucket.
        assert _check_and_record("user-d", limit=3, window_seconds=60) is None


class TestEnforceRateLimitDependency:
    def setup_method(self):
        _buckets.clear()

    def test_raises_rate_limit_error_once_exceeded(self):
        settings = Settings(rate_limit_requests=1, rate_limit_window_seconds=60)
        user = CurrentUser(
            user_id="11111111-1111-1111-1111-111111111111",
            email="ratelimit-test@example.com",
        )

        async def run() -> None:
            # First call is within the limit and should pass through.
            result = await enforce_rate_limit(current_user=user, settings=settings)
            assert result is user

            # Second call within the same window must be rejected.
            with pytest.raises(RateLimitError):
                await enforce_rate_limit(current_user=user, settings=settings)

        asyncio.run(run())
