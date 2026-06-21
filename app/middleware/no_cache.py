"""
middleware/no_cache.py — Prevent caching of authenticated API responses.

Every /api/* response carries user-specific data, but no individual route
was setting Cache-Control — so a GET to a fixed URL like
`/api/conversations?page=1&page_size=50` was cacheable by default per
standard HTTP semantics. Without a `Vary: Authorization` header, a browser's
HTTP cache keys purely on the URL, so a second user hitting the *same* URL
with a *different* bearer token could be served the first user's cached
response without a network round-trip — a real cross-account data leak,
not just a UI bug.

This middleware closes that off unconditionally for every /api/* response:
caches (browser, intermediate proxies, CDNs) are told never to store the
response, and even if something ignores that, Vary: Authorization makes the
Authorization header part of the cache key.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp


class NoCacheMiddleware(BaseHTTPMiddleware):
    """Stamps every /api/* response as private and non-cacheable."""

    def __init__(self, app: ASGIApp, prefix: str = "/api") -> None:
        super().__init__(app)
        self._prefix = prefix

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        if request.url.path.startswith(self._prefix):
            response.headers["Cache-Control"] = "no-store, private, max-age=0"
            response.headers["Vary"] = "Authorization"

        return response