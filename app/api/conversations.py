"""
api/conversations.py — Conversation management endpoints.

All routes require authentication. Every operation is scoped to the
authenticated user — no cross-user data access is possible.
"""

from __future__ import annotations

import math
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.config import Settings, get_settings
from app.core.security import CurrentUser, get_current_user
from app.schemas.common import APIResponse, PaginatedResponse, PaginationMeta
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
)
from app.services.conversation_service import ConversationService

router = APIRouter(prefix="/conversations", tags=["Conversations"])
logger = logging.getLogger(__name__)


def _conv_service() -> ConversationService:
    return ConversationService()


# ── Create ─────────────────────────────────────────────────────────────────────

@router.post(
    "",
    response_model=APIResponse[ConversationOut],
    status_code=201,
    summary="Start a new conversation",
)
async def create_conversation(
    body: ConversationCreate,
    current_user: CurrentUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(_conv_service),
) -> APIResponse:
    if body.model_name and not settings.is_valid_model(body.model_name):
        body.model_name = settings.default_model
    conversation = await service.create_conversation(current_user.id, body)
    return APIResponse.ok(data=conversation, message="Conversation created.")


# ── List ───────────────────────────────────────────────────────────────────────

@router.get(
    "",
    response_model=APIResponse[PaginatedResponse[ConversationOut]],
    summary="List all conversations for the authenticated user",
)
async def list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: CurrentUser = Depends(get_current_user),
    service: ConversationService = Depends(_conv_service),
) -> APIResponse:
    conversations, total = await service.list_conversations(
        user_id=current_user.id,
        page=page,
        page_size=page_size,
    )
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return APIResponse.ok(
        data=PaginatedResponse(
            items=conversations,
            pagination=PaginationMeta(
                total=total,
                page=page,
                page_size=page_size,
                total_pages=total_pages,
            ),
        ),
        message="Conversations retrieved.",
    )


# ── Search ─────────────────────────────────────────────────────────────────────

@router.get(
    "/search",
    response_model=APIResponse[PaginatedResponse[ConversationOut]],
    summary="Search conversations by title or message content",
)
async def search_conversations(
    q: str = Query(min_length=2, max_length=200, description="Search query"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: CurrentUser = Depends(get_current_user),
    service: ConversationService = Depends(_conv_service),
) -> APIResponse:
    conversations, total = await service.search_conversations(
        user_id=current_user.id,
        query=q,
        page=page,
        page_size=page_size,
    )
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return APIResponse.ok(
        data=PaginatedResponse(
            items=conversations,
            pagination=PaginationMeta(
                total=total,
                page=page,
                page_size=page_size,
                total_pages=total_pages,
            ),
        ),
        message=f"Found {total} matching conversation(s).",
    )


# ── Get ────────────────────────────────────────────────────────────────────────

@router.get(
    "/{conversation_id}",
    response_model=APIResponse[ConversationDetail],
    summary="Load a conversation with its full message history",
)
async def get_conversation(
    conversation_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    service: ConversationService = Depends(_conv_service),
) -> APIResponse:
    conversation = await service.get_conversation(
        conversation_id=conversation_id,
        user_id=current_user.id,
    )
    return APIResponse.ok(data=conversation, message="Conversation loaded.")


# ── Update ─────────────────────────────────────────────────────────────────────

@router.put(
    "/{conversation_id}",
    response_model=APIResponse[ConversationOut],
    summary="Rename a conversation or change its model",
)
async def update_conversation(
    conversation_id: UUID,
    body: ConversationUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(_conv_service),
) -> APIResponse:
    if body.model_name and not settings.is_valid_model(body.model_name):
        body.model_name = None  # Ignore invalid model, keep existing
    conversation = await service.update_conversation(
        conversation_id=conversation_id,
        user_id=current_user.id,
        payload=body,
    )
    return APIResponse.ok(data=conversation, message="Conversation updated.")


# ── Delete ─────────────────────────────────────────────────────────────────────

@router.delete(
    "/{conversation_id}",
    response_model=APIResponse[None],
    summary="Delete a conversation and all its messages",
)
async def delete_conversation(
    conversation_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    service: ConversationService = Depends(_conv_service),
) -> APIResponse:
    await service.delete_conversation(
        conversation_id=conversation_id,
        user_id=current_user.id,
    )
    return APIResponse.ok(message="Conversation deleted.")
