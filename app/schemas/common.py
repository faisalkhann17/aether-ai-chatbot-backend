"""
schemas/common.py — Shared response envelope and pagination schemas.

Every API response is wrapped in a consistent envelope so frontends
and API consumers always know what to expect.
"""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):
    """
    Standard API response wrapper.

    Success:  {"success": true,  "message": "...", "data": <payload>}
    Error:    {"success": false, "message": "...", "data": null}
    """

    success: bool
    message: str
    data: T | None = None

    @classmethod
    def ok(cls, data: T | None = None, message: str = "Success") -> "APIResponse[T]":
        return cls(success=True, message=message, data=data)

    @classmethod
    def error(cls, message: str, data: T | None = None) -> "APIResponse[None]":
        return cls(success=False, message=message, data=data)


class PaginationMeta(BaseModel):
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total_pages: int = Field(ge=0)


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    pagination: PaginationMeta


class HealthStatus(BaseModel):
    status: str  # "ok" | "degraded" | "down"
    message: str | None = None
