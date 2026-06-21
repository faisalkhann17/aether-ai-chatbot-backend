"""
schemas/chat.py — Chat request/response models.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant|system)$")
    content: str = Field(min_length=1, max_length=32_000)


class ChatRequest(BaseModel):
    conversation_id: UUID
    message: str = Field(min_length=1, max_length=32_000)
    model: str | None = None  # Override conversation model for this message


class ChatResponse(BaseModel):
    conversation_id: UUID
    user_message_id: UUID
    assistant_message_id: UUID
    content: str
    model: str


class StreamStartEvent(BaseModel):
    """Sent as the first SSE event to signal stream open."""
    conversation_id: str
    model: str


class StreamDoneEvent(BaseModel):
    """Sent as the final SSE event with the complete assembled content."""
    conversation_id: str
    assistant_message_id: str
    total_tokens: int | None = None
