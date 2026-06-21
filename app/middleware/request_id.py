"""
middleware/request_id.py — Attach a correlation ID to every request/response.

A unique X-Request-ID is generated per request (or reused if the caller
already supplied one) and echoed back on the response. This is what the
CORS `expose_headers=["X-Request-ID"]` setting in main.py is for, and it
gives every log line emitted during a request a shared key to group by —
useful when debugging a specific failed chat completion or auth error.
"""

from __future__ import annotations

import logging
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.types import ASGIApp

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Generates/propagates a request ID and stores it on `request.state`."""

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
