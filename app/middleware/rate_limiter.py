"""
middleware/rate_limiter.py — Per-user sliding-window rate limiting.

This is a lightweight, dependency-free limiter that lives in process memory.
It is intentionally simple for a single-instance deployment such as the
Render free tier (one worker, one dyno). If the app is later scaled to
multiple instances or workers, swap the in-memory bucket below for a
Redis-backed counter (e.g. INCR + EXPIRE) so all instances share one view
of the limit — that swap is the only thing that would need to change since
this module is consumed purely as a FastAPI dependency.

Usage:

    @router.post("/chat")
    async def chat(
        body: ChatRequest,
        current_user: CurrentUser = Depends(enforce_rate_limit),
    ):
        ...

`enforce_rate_limit` resolves the same `CurrentUser` that `get_current_user`
would, so it can be swapped in directly wherever a route already depends on
authentication.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import RateLimitError
from app.core.security import CurrentUser, get_current_user

# user_id (str) -> deque of monotonic timestamps for requests within the window
_buckets: dict[str, deque[float]] = defaultdict(deque)
_lock = Lock()


def _check_and_record(key: str, limit: int, window_seconds: int) -> float | None:
    """
    Records a request for `key` if under the limit.

    Returns None if the request is allowed, or the number of seconds the
    caller should wait before retrying if the limit has been exceeded.
    """
    now = time.monotonic()
    with _lock:
        bucket = _buckets[key]
        while bucket and now - bucket[0] > window_seconds:
            bucket.popleft()

        if len(bucket) >= limit:
            retry_after = window_seconds - (now - bucket[0])
            return max(retry_after, 0.0)

        bucket.append(now)
        return None


async def enforce_rate_limit(
    current_user: CurrentUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> CurrentUser:
    """
    FastAPI dependency that enforces a per-user request rate limit.

    Raises RateLimitError (-> HTTP 429) if the caller has exceeded
    `settings.rate_limit_requests` requests within
    `settings.rate_limit_window_seconds`. Otherwise returns the resolved
    CurrentUser so this dependency can be used as a drop-in replacement
    for get_current_user in route signatures.
    """
    retry_after = _check_and_record(
        key=str(current_user.id),
        limit=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )

    if retry_after is not None:
        raise RateLimitError(
            f"Rate limit exceeded: max {settings.rate_limit_requests} requests "
            f"per {settings.rate_limit_window_seconds}s. Retry in "
            f"{int(retry_after) + 1}s.",
            detail=f"user_id={current_user.id}",
        )

    return current_user
