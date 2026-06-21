"""
services/title_service.py — Auto-generate conversation titles from the first user message.

Uses a lightweight OpenRouter call with a constrained prompt to produce
a short, descriptive title (max 8 words).
"""

from __future__ import annotations

import logging
import re

from app.core.config import get_settings
from app.services.openrouter_service import OpenRouterService, get_openrouter_service
from app.utils.constants import MAX_TITLE_LENGTH, TITLE_GENERATION_MAX_TOKENS

logger = logging.getLogger(__name__)

_TITLE_SYSTEM_PROMPT = (
    "You generate very short conversation titles. "
    "Rules: max 6 words, Title Case, no quotes, no punctuation at end, no filler words. "
    "Reply with ONLY the title."
)

_DEFAULT_TITLE = "New Conversation"


class TitleService:
    """Generate short AI-powered titles from first user messages."""

    def __init__(
        self,
        openrouter: OpenRouterService | None = None,
    ) -> None:
        self._openrouter = openrouter or get_openrouter_service()
        self._settings = get_settings()

    async def generate_title(self, first_user_message: str) -> str:
        """
        Generate a conversation title from the first user message.

        Falls back to a truncated version of the message on any error,
        so title generation never blocks the chat flow.
        """
        # Truncate long inputs for the title prompt
        snippet = first_user_message[:500].strip()
        if not snippet:
            return _DEFAULT_TITLE

        messages = [
            {"role": "system", "content": _TITLE_SYSTEM_PROMPT},
            {"role": "user", "content": f"Generate a title for this message: {snippet}"},
        ]

        try:
            raw = await self._openrouter.chat_completion(
                model_alias=self._settings.default_model,
                messages=messages,
                max_tokens=TITLE_GENERATION_MAX_TOKENS,
                temperature=0.3,
                exclude_reasoning=True,
            )
            title = _clean_title(raw)
            if not _looks_like_a_title(title):
                logger.warning("Title generation produced non-title output, using fallback: %r", title)
                return _fallback_title(first_user_message)
            return title or _fallback_title(first_user_message)
        except Exception as exc:
            logger.warning("Title generation failed (using fallback): %s", exc)
            return _fallback_title(first_user_message)


def _clean_title(raw: str) -> str:
    """Strip quotes, extra whitespace, and punctuation from a raw title string."""
    if not raw:
        return ""
    # Remove surrounding quotes
    title = re.sub(r'^["\']|["\']$', "", raw.strip())
    # Collapse whitespace
    title = " ".join(title.split())
    # Truncate to max length
    return title[:MAX_TITLE_LENGTH] or ""


def _fallback_title(message: str) -> str:
    """
    Produce a readable title from the raw message when AI generation fails.
    Truncate to the first ~60 chars at a word boundary.
    """
    words = message.strip().split()
    fallback = ""
    for word in words:
        candidate = f"{fallback} {word}".strip() if fallback else word
        if len(candidate) > 60:
            break
        fallback = candidate
    return fallback[:MAX_TITLE_LENGTH] or _DEFAULT_TITLE


def _looks_like_a_title(text: str) -> bool:
    """
    Heuristic backstop against reasoning/meta-commentary leaking into the
    stored title (e.g. a truncated chain-of-thought preamble like
    "The user wants a very short conversation title..."). A real title is
    short and doesn't talk *about* the task of titling.
    """
    if not text:
        return False
    word_count = len(text.split())
    if word_count > 8:
        return False
    lowered = text.lower()
    meta_phrases = ("the user wants", "i will", "here is", "here's a title", "let me", "i need to", "i should")
    return not any(lowered.startswith(p) for p in meta_phrases)


# ── Singleton ─────────────────────────────────────────────────────────────────

_title_service: TitleService | None = None


def get_title_service() -> TitleService:
    global _title_service
    if _title_service is None:
        _title_service = TitleService()
    return _title_service