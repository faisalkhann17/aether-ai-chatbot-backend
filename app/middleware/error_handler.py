"""
middleware/error_handler.py — Global exception handler for FastAPI.

Maps every known AppException subclass and common framework exceptions to a
consistent JSON response envelope:

    {"success": false, "message": "<human-readable>", "data": null}
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppException

logger = logging.getLogger(__name__)


def _error_response(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"success": False, "message": message, "data": None},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all exception handlers to the FastAPI application."""

    # ── Application-level exceptions ──────────────────────────────────────────

    @app.exception_handler(AppException)
    async def handle_app_exception(request: Request, exc: AppException) -> JSONResponse:
        if exc.status_code >= 500:
            logger.error(
                "AppException %s: %s | detail: %s | path: %s",
                type(exc).__name__,
                exc.message,
                exc.detail,
                request.url.path,
            )
        else:
            logger.info(
                "AppException %s: %s | path: %s",
                type(exc).__name__,
                exc.message,
                request.url.path,
            )
        return _error_response(exc.status_code, exc.message)

    # ── Pydantic / FastAPI validation ─────────────────────────────────────────

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        # Build a concise user-facing summary
        messages = []
        for err in errors[:5]:  # cap at 5
            loc = " → ".join(str(l) for l in err.get("loc", []) if l != "body")
            msg = err.get("msg", "validation error")
            messages.append(f"{loc}: {msg}" if loc else msg)
        human = "; ".join(messages) or "Request validation failed."
        logger.debug("Validation error on %s: %s", request.url.path, errors)
        return _error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, human)

    @app.exception_handler(ValidationError)
    async def handle_pydantic_error(
        request: Request, exc: ValidationError
    ) -> JSONResponse:
        logger.debug("Pydantic ValidationError on %s: %s", request.url.path, exc)
        return _error_response(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Data validation failed. Please check your input.",
        )

    # ── Starlette / HTTP exceptions ───────────────────────────────────────────

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        logger.debug("HTTPException %d on %s: %s", exc.status_code, request.url.path, exc.detail)
        return _error_response(exc.status_code, str(exc.detail))

    # ── Catch-all for unexpected exceptions ───────────────────────────────────

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception(
            "Unhandled exception on %s: %s",
            request.url.path,
            exc,
        )
        return _error_response(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "An internal server error occurred. Please try again.",
        )
