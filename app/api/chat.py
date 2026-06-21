"""
api/chat.py — Chat endpoints including SSE streaming.

This module implements:
  POST /api/chat/stream  — Server-Sent Events (token-by-token streaming)
  POST /api/chat         — Standard non-streaming chat completion

Both endpoints apply two-layer moderation and persist messages after completion.
"""

from __future__ import annotations

import asyncio
import json
import logging
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.core.config import Settings, get_settings
from app.core.security import CurrentUser, get_current_user
from app.middleware.rate_limiter import enforce_rate_limit
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.common import APIResponse
from app.services.conversation_service import ConversationService
from app.services.model_catalog_service import get_model_catalog_service
from app.services.moderation_service import ModerationService, get_moderation_service
from app.services.openrouter_service import OpenRouterService, get_openrouter_service
from app.services.title_service import TitleService, get_title_service
from app.utils.constants import SAFETY_SYSTEM_PROMPT, MODEL_IDENTITY_NOTE_TEMPLATE, MessageRole

router = APIRouter(prefix="/chat", tags=["Chat"])
logger = logging.getLogger(__name__)


def _conv_service() -> ConversationService:
    return ConversationService()


def _resolve_model_display_name(settings: Settings, model_alias: str) -> str:
    """
    Map a model alias/id to the human-readable name the live catalog has for
    it (e.g. "Nex AGI: Nex-N2-Pro (free)"), falling back to the raw resolved
    id if it's not found in the catalog for any reason. Used to tell the
    model its own real identity for this request — see
    MODEL_IDENTITY_NOTE_TEMPLATE in utils/constants.py.
    """
    catalog = get_model_catalog_service()
    resolved_id = settings.resolve_model(model_alias)
    return next(
        (m["name"] for m in catalog.get_models() if m["id"] == resolved_id),
        resolved_id,
    )


# ── Shared helpers ─────────────────────────────────────────────────────────────

async def _build_messages_payload(
    conversation_history: list[dict],
    user_message: str,
    model_display_name: str,
) -> list[dict]:
    """Prepend the safety + identity system prompts and append the new user message."""
    identity_note = MODEL_IDENTITY_NOTE_TEMPLATE.format(model_display_name=model_display_name)
    messages = [
        {"role": MessageRole.SYSTEM, "content": SAFETY_SYSTEM_PROMPT},
        {"role": MessageRole.SYSTEM, "content": identity_note},
    ]
    messages.extend(conversation_history)
    messages.append({"role": MessageRole.USER, "content": user_message})
    return messages


async def _maybe_generate_title(
    service: ConversationService,
    title_service: TitleService,
    conversation_id: UUID,
    user_message: str,
    history_length: int,
) -> None:
    """Generate and save a title only on the first message of a conversation."""
    if history_length == 0:
        try:
            title = await title_service.generate_title(user_message)
            await service.update_conversation_title(conversation_id, title)
        except Exception as exc:
            logger.warning("Title generation skipped: %s", exc)


# ── SSE Streaming ──────────────────────────────────────────────────────────────

@router.post(
    "/stream",
    summary="Stream an AI response via Server-Sent Events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "SSE stream of text tokens",
            "content": {"text/event-stream": {}},
        },
        422: {"description": "Moderation rejection or validation error"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def stream_chat(
    body: ChatRequest,
    current_user: CurrentUser = Depends(enforce_rate_limit),
    settings: Settings = Depends(get_settings),
    openrouter: OpenRouterService = Depends(get_openrouter_service),
    moderation: ModerationService = Depends(get_moderation_service),
    title_service: TitleService = Depends(get_title_service),
) -> StreamingResponse:
    """
    Stream a chat completion token-by-token using Server-Sent Events.

    SSE event format:
        event: token           → partial text token
        event: start           → stream open metadata
        event: done            → stream complete, includes message IDs
        event: error           → something went wrong
        event: moderation      → content policy violation
    """
    conv_service = ConversationService()

    # 1. Input moderation
    moderation.check_input(body.message)

    # 2. Verify conversation ownership
    conversation = await conv_service.get_conversation(body.conversation_id, current_user.id)

    # 3. Resolve model (request override → conversation default)
    model_alias = body.model or conversation.model_name
    if not settings.is_valid_model(model_alias):
        model_alias = settings.default_model

    # 4. Load history + save user message
    history = await conv_service.get_conversation_history(body.conversation_id, limit=50)
    user_msg = await conv_service.save_message(
        conversation_id=body.conversation_id,
        role=MessageRole.USER,
        content=body.message,
    )

    # 5. Build OpenRouter payload — include the model's real current
    #    identity so it can answer "which model are you" truthfully.
    model_display_name = _resolve_model_display_name(settings, model_alias)
    messages_payload = await _build_messages_payload(history, body.message, model_display_name)

    # 6. Generate title on first message. Kicked off concurrently with the
    #    stream below, then awaited just before the "done" event so the title
    #    is guaranteed to be persisted by the time the client refetches it.
    title_task = (
        asyncio.create_task(
            _maybe_generate_title(
                conv_service, title_service,
                body.conversation_id, body.message, len(history),
            )
        )
        if len(history) == 0
        else None
    )

    async def event_generator():
        assembled_content: list[str] = []

        # Send start event
        start_event = {
            "conversation_id": str(body.conversation_id),
            "user_message_id": str(user_msg.id),
            "model": model_alias,
        }
        yield f"event: start\ndata: {json.dumps(start_event)}\n\n"

        try:
            async for token in openrouter.stream_chat_completion(
                model_alias=model_alias,
                messages=messages_payload,
            ):
                if token:
                    assembled_content.append(token)
                    yield f"event: token\ndata: {json.dumps({'token': token})}\n\n"

            # Assemble full response
            full_response = "".join(assembled_content)

            # Output moderation
            try:
                moderation.check_output(full_response)
            except Exception as exc:
                yield f"event: moderation\ndata: {json.dumps({'message': str(exc)})}\n\n"
                return

            # Persist assistant message
            assistant_msg = await conv_service.save_message(
                conversation_id=body.conversation_id,
                role=MessageRole.ASSISTANT,
                content=full_response,
            )

            # Make sure any in-flight title generation has finished and been
            # saved before telling the client the turn is complete.
            if title_task is not None:
                await title_task

            # Send done event
            done_event = {
                "conversation_id": str(body.conversation_id),
                "user_message_id": str(user_msg.id),
                "assistant_message_id": str(assistant_msg.id),
                "content_length": len(full_response),
            }
            yield f"event: done\ndata: {json.dumps(done_event)}\n\n"

        except Exception as exc:
            logger.error("Stream error: %s", exc)
            error_payload = {"message": _safe_error_message(exc)}
            yield f"event: error\ndata: {json.dumps(error_payload)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # Nginx: disable response buffering
            "Connection": "keep-alive",
        },
    )


# ── Standard (non-streaming) completion ───────────────────────────────────────

@router.post(
    "",
    response_model=APIResponse[ChatResponse],
    summary="Send a message and get a complete AI response",
    responses={429: {"description": "Rate limit exceeded"}},
)
async def chat(
    body: ChatRequest,
    current_user: CurrentUser = Depends(enforce_rate_limit),
    settings: Settings = Depends(get_settings),
    openrouter: OpenRouterService = Depends(get_openrouter_service),
    moderation: ModerationService = Depends(get_moderation_service),
    title_service: TitleService = Depends(get_title_service),
) -> APIResponse:
    """
    Non-streaming chat completion. Returns the full response at once.
    Use /stream for the ChatGPT-style token-by-token experience.
    """
    conv_service = ConversationService()

    # 1. Input moderation
    moderation.check_input(body.message)

    # 2. Verify conversation ownership
    conversation = await conv_service.get_conversation(body.conversation_id, current_user.id)

    # 3. Resolve model
    model_alias = body.model or conversation.model_name
    if not settings.is_valid_model(model_alias):
        model_alias = settings.default_model

    # 4. Load history + save user message
    history = await conv_service.get_conversation_history(body.conversation_id, limit=50)
    user_msg = await conv_service.save_message(
        conversation_id=body.conversation_id,
        role=MessageRole.USER,
        content=body.message,
    )

    # 5. Build messages payload — include the model's real current identity
    #    so it can answer "which model are you" truthfully.
    model_display_name = _resolve_model_display_name(settings, model_alias)
    messages_payload = await _build_messages_payload(history, body.message, model_display_name)

    # 6. Call OpenRouter
    response_content = await openrouter.chat_completion(
        model_alias=model_alias,
        messages=messages_payload,
    )

    # 7. Output moderation
    moderation.check_output(response_content)

    # 8. Persist assistant message
    assistant_msg = await conv_service.save_message(
        conversation_id=body.conversation_id,
        role=MessageRole.ASSISTANT,
        content=response_content,
    )

    # 9. Generate title (first message only) — awaited so it's guaranteed to
    # be persisted before this response is returned to the client.
    await _maybe_generate_title(
        conv_service, title_service,
        body.conversation_id, body.message, len(history),
    )

    return APIResponse.ok(
        data=ChatResponse(
            conversation_id=body.conversation_id,
            user_message_id=user_msg.id,
            assistant_message_id=assistant_msg.id,
            content=response_content,
            model=model_alias,
        ),
        message="Response generated.",
    )


# ── Models endpoint ────────────────────────────────────────────────────────────

@router.get(
    "/models",
    response_model=APIResponse[dict],
    summary="List available AI models",
)
async def list_models(
    settings: Settings = Depends(get_settings),
    _: CurrentUser = Depends(get_current_user),
) -> APIResponse:
    catalog = get_model_catalog_service()
    models = [
        {
            "alias": m["id"],
            "model_id": m["id"],
            "display_name": m["name"],
            "family": m["family"],
            "context_length": m["context_length"],
        }
        for m in catalog.get_models()
    ]
    return APIResponse.ok(
        data={"models": models, "default": settings.resolve_model(settings.default_model)},
        message="Available models retrieved.",
    )


# ── Internal helpers ───────────────────────────────────────────────────────────

def _safe_error_message(exc: Exception) -> str:
    """Return a user-safe error message, masking implementation details."""
    from app.core.exceptions import AppException
    if isinstance(exc, AppException):
        return exc.message
    return "An error occurred while processing your request. Please try again."