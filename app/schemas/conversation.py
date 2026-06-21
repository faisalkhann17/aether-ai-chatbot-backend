"""
schemas/conversation.py — Conversation and Message request/response models.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


# ── Message ───────────────────────────────────────────────────────────────────

class MessageOut(BaseModel):
    id: UUID
    conversation_id: UUID
    role: str
    content: str
    created_at: datetime


# ── Conversation ──────────────────────────────────────────────────────────────

class ConversationCreate(BaseModel):
    title: str = Field(default="New Conversation", max_length=255)
    model_name: str = Field(default="deepseek", max_length=64)


class ConversationUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    model_name: str | None = Field(default=None, max_length=64)


class ConversationOut(BaseModel):
    id: UUID
    user_id: UUID
    title: str
    model_name: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationDetail(ConversationOut):
    messages: list[MessageOut] = []


class ConversationSearchResult(BaseModel):
    conversation: ConversationOut
    matched_messages: list[MessageOut] = []
