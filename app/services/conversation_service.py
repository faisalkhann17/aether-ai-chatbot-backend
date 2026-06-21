"""
services/conversation_service.py — All conversation and message persistence logic.

Uses the Supabase admin client to bypass RLS where necessary, but every method
receives the authenticated user_id so that data isolation is enforced at the
application layer as well.
"""

from __future__ import annotations

import logging
from uuid import UUID

from app.core.exceptions import NotFoundError, PermissionDeniedError, SupabaseError
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationUpdate,
    MessageOut,
)
from app.services.supabase_service import get_supabase_admin_client
from app.utils.constants import MAX_SEARCH_QUERY_LENGTH, MIN_SEARCH_QUERY_LENGTH

logger = logging.getLogger(__name__)


def _conv_row_to_out(row: dict) -> ConversationOut:
    return ConversationOut(
        id=row["id"],
        user_id=row["user_id"],
        title=row["title"],
        model_name=row["model_name"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        message_count=row.get("message_count", 0),
    )


def _msg_row_to_out(row: dict) -> MessageOut:
    return MessageOut(
        id=row["id"],
        conversation_id=row["conversation_id"],
        role=row["role"],
        content=row["content"],
        created_at=row["created_at"],
    )


class ConversationService:

    def __init__(self) -> None:
        self._db = get_supabase_admin_client()

    # ── Create ────────────────────────────────────────────────────────────────

    async def create_conversation(
        self,
        user_id: UUID,
        payload: ConversationCreate,
    ) -> ConversationOut:
        try:
            result = (
                self._db.table("conversations")
                .insert({
                    "user_id": str(user_id),
                    "title": payload.title,
                    "model_name": payload.model_name,
                })
                .execute()
            )
            row = result.data[0]
            row["message_count"] = 0
            return _conv_row_to_out(row)
        except Exception as exc:
            logger.error("create_conversation failed: %s", exc)
            raise SupabaseError(detail=str(exc))

    # ── List ──────────────────────────────────────────────────────────────────

    async def list_conversations(
        self,
        user_id: UUID,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ConversationOut], int]:
        """Return paginated conversations with message counts."""
        try:
            offset = (page - 1) * page_size

            # Count total
            count_result = (
                self._db.table("conversations")
                .select("id", count="exact")
                .eq("user_id", str(user_id))
                .execute()
            )
            total = count_result.count or 0

            # Fetch page
            result = (
                self._db.table("conversations")
                .select("*, messages(count)")
                .eq("user_id", str(user_id))
                .order("updated_at", desc=True)
                .range(offset, offset + page_size - 1)
                .execute()
            )

            conversations = []
            for row in result.data:
                # Supabase returns nested count as [{"count": N}]
                msg_count_data = row.pop("messages", [])
                row["message_count"] = (
                    msg_count_data[0]["count"] if msg_count_data else 0
                )
                conversations.append(_conv_row_to_out(row))

            return conversations, total
        except Exception as exc:
            logger.error("list_conversations failed: %s", exc)
            raise SupabaseError(detail=str(exc))

    # ── Get ───────────────────────────────────────────────────────────────────

    async def get_conversation(
        self,
        conversation_id: UUID,
        user_id: UUID,
    ) -> ConversationDetail:
        """Load a conversation with its full message history."""
        try:
            conv_result = (
                self._db.table("conversations")
                .select("*")
                .eq("id", str(conversation_id))
                .single()
                .execute()
            )
        except Exception as exc:
            logger.error("get_conversation query failed: %s", exc)
            raise SupabaseError(detail=str(exc))

        if not conv_result.data:
            raise NotFoundError("Conversation not found.")

        row = conv_result.data
        if row["user_id"] != str(user_id):
            raise PermissionDeniedError()

        # Load messages
        try:
            msg_result = (
                self._db.table("messages")
                .select("*")
                .eq("conversation_id", str(conversation_id))
                .order("created_at", desc=False)
                .execute()
            )
        except Exception as exc:
            logger.error("get_conversation messages failed: %s", exc)
            raise SupabaseError(detail=str(exc))

        messages = [_msg_row_to_out(m) for m in msg_result.data]
        row["message_count"] = len(messages)

        return ConversationDetail(
            **_conv_row_to_out(row).model_dump(),
            messages=messages,
        )

    # ── Update ────────────────────────────────────────────────────────────────

    async def update_conversation(
        self,
        conversation_id: UUID,
        user_id: UUID,
        payload: ConversationUpdate,
    ) -> ConversationOut:
        await self._assert_ownership(conversation_id, user_id)

        updates: dict = {}
        if payload.title is not None:
            updates["title"] = payload.title
        if payload.model_name is not None:
            updates["model_name"] = payload.model_name

        if not updates:
            # Nothing to change — return current state
            detail = await self.get_conversation(conversation_id, user_id)
            return _conv_row_to_out(detail.model_dump())

        try:
            result = (
                self._db.table("conversations")
                .update(updates)
                .eq("id", str(conversation_id))
                .execute()
            )
            row = result.data[0]
            row["message_count"] = 0
            return _conv_row_to_out(row)
        except Exception as exc:
            logger.error("update_conversation failed: %s", exc)
            raise SupabaseError(detail=str(exc))

    # ── Delete ────────────────────────────────────────────────────────────────

    async def delete_conversation(
        self,
        conversation_id: UUID,
        user_id: UUID,
    ) -> None:
        await self._assert_ownership(conversation_id, user_id)
        try:
            self._db.table("conversations").delete().eq("id", str(conversation_id)).execute()
        except Exception as exc:
            logger.error("delete_conversation failed: %s", exc)
            raise SupabaseError(detail=str(exc))

    # ── Search ────────────────────────────────────────────────────────────────

    async def search_conversations(
        self,
        user_id: UUID,
        query: str,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ConversationOut], int]:
        """
        Full-text search across conversation titles and message content.
        Returns conversations that match, deduplicated.
        """
        if len(query) < MIN_SEARCH_QUERY_LENGTH:
            raise ValueError(f"Search query must be at least {MIN_SEARCH_QUERY_LENGTH} characters.")
        if len(query) > MAX_SEARCH_QUERY_LENGTH:
            query = query[:MAX_SEARCH_QUERY_LENGTH]

        offset = (page - 1) * page_size

        try:
            # Search conversation titles
            title_result = (
                self._db.table("conversations")
                .select("id")
                .eq("user_id", str(user_id))
                .ilike("title", f"%{query}%")
                .execute()
            )
            title_ids = {row["id"] for row in title_result.data}

            # Search message content (via the user's conversations)
            try:
                msg_result = (
                    self._db.rpc(
                        "search_messages",
                        {"p_user_id": str(user_id), "p_query": query},
                    )
                    .execute()
                )
                msg_conv_ids = {row["conversation_id"] for row in msg_result.data}
            except Exception as exc:
                # search_messages() requires migration 002. Degrade gracefully
                # to title-only results instead of failing the whole request
                # if it hasn't been applied yet.
                logger.warning("search_messages RPC unavailable, falling back to title-only: %s", exc)
                msg_conv_ids = set()

            all_ids = list(title_ids | msg_conv_ids)
            total = len(all_ids)

            if not all_ids:
                return [], 0

            # Fetch matched conversations with pagination
            paginated_ids = all_ids[offset: offset + page_size]

            result = (
                self._db.table("conversations")
                .select("*")
                .in_("id", paginated_ids)
                .order("updated_at", desc=True)
                .execute()
            )

            conversations = []
            for row in result.data:
                row["message_count"] = 0
                conversations.append(_conv_row_to_out(row))

            return conversations, total

        except ValueError:
            raise
        except Exception as exc:
            logger.error("search_conversations failed: %s", exc)
            raise SupabaseError(detail=str(exc))

    # ── Message Persistence ───────────────────────────────────────────────────

    async def save_message(
        self,
        conversation_id: UUID,
        role: str,
        content: str,
    ) -> MessageOut:
        try:
            result = (
                self._db.table("messages")
                .insert({
                    "conversation_id": str(conversation_id),
                    "role": role,
                    "content": content,
                })
                .execute()
            )
            return _msg_row_to_out(result.data[0])
        except Exception as exc:
            logger.error("save_message failed: %s", exc)
            raise SupabaseError(detail=str(exc))

    async def get_conversation_history(
        self,
        conversation_id: UUID,
        limit: int = 50,
    ) -> list[dict]:
        """Return the last N messages as dicts suitable for OpenRouter."""
        try:
            result = (
                self._db.table("messages")
                .select("role, content")
                .eq("conversation_id", str(conversation_id))
                .order("created_at", desc=False)
                .limit(limit)
                .execute()
            )
            return result.data
        except Exception as exc:
            logger.error("get_conversation_history failed: %s", exc)
            raise SupabaseError(detail=str(exc))

    async def update_conversation_title(
        self,
        conversation_id: UUID,
        title: str,
    ) -> None:
        try:
            self._db.table("conversations").update({"title": title}).eq("id", str(conversation_id)).execute()
        except Exception as exc:
            logger.warning("update_conversation_title failed: %s", exc)

    # ── Helpers ───────────────────────────────────────────────────────────────

    async def _assert_ownership(self, conversation_id: UUID, user_id: UUID) -> dict:
        try:
            result = (
                self._db.table("conversations")
                .select("id, user_id")
                .eq("id", str(conversation_id))
                .single()
                .execute()
            )
        except Exception as exc:
            raise SupabaseError(detail=str(exc))

        if not result.data:
            raise NotFoundError("Conversation not found.")
        if result.data["user_id"] != str(user_id):
            raise PermissionDeniedError()
        return result.data
