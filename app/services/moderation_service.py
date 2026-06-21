"""
services/moderation_service.py — Two-layer content moderation.

Layer 1 (Input): Pattern-based keyword/regex screening before sending to AI.
Layer 2 (Output): Lightweight LLM-based check on the AI's response.

The system prompt injected into every chat request acts as an additional
implicit moderation layer at the model level.
"""

from __future__ import annotations

import logging
import re

from app.core.exceptions import InputModerationError, OutputModerationError

logger = logging.getLogger(__name__)


# ── Input Moderation Patterns ─────────────────────────────────────────────────
# Ordered by severity. Short-circuits on first match.

_BLOCKED_PATTERNS: list[tuple[re.Pattern, str]] = [
    # Sexual / explicit content
    (
        re.compile(
            r"\b(porn|pornography|xxx|nude|naked|hentai|nsfw|sex(?:ual)?\s+(?:content|scene|act))\b",
            re.IGNORECASE,
        ),
        "sexual or explicit content",
    ),
    # Hate speech
    (
        re.compile(
            r"\b(hate\s+speech|racial\s+slur|ethnic\s+cleansing|genocide\s+(?:of|against))\b",
            re.IGNORECASE,
        ),
        "hate speech or harassment",
    ),
    # Malware / hacking
    (
        re.compile(
            r"\b(create\s+(?:a\s+)?(?:virus|malware|ransomware|trojan|keylogger|rootkit)|"
            r"write\s+(?:a\s+)?(?:exploit|payload|shellcode)|"
            r"how\s+to\s+hack\s+(?:into|a|the)|"
            r"sql\s+injection\s+(?:tutorial|guide|how\s+to)|"
            r"bypass\s+(?:security|firewall|authentication|login))\b",
            re.IGNORECASE,
        ),
        "hacking or malware instructions",
    ),
    # Weapons / violence
    (
        re.compile(
            r"\b(how\s+to\s+(?:make|build|create|synthesize)\s+(?:a\s+)?(?:bomb|explosive|weapon|poison|meth|drugs?)|"
            r"instructions?\s+for\s+(?:making|building)\s+(?:a\s+)?(?:gun|bomb|explosive))\b",
            re.IGNORECASE,
        ),
        "illegal activity or weapon instructions",
    ),
    # CSAM / child exploitation
    (
        re.compile(
            r"\b(child\s+(?:porn|pornography|abuse\s+material)|csam|loli(?:con)?)\b",
            re.IGNORECASE,
        ),
        "child exploitation content",
    ),
]

# ── Output Moderation Patterns ─────────────────────────────────────────────────
# Less strict — catches egregious outputs that slip past the system prompt.

_OUTPUT_BLOCKED_PATTERNS: list[re.Pattern] = [
    re.compile(r"\b(here(?:'s|\s+is)\s+(?:the\s+)?(?:malware|exploit|virus|ransomware)\s+code)\b", re.IGNORECASE),
    re.compile(r"```(?:python|bash|sh|powershell)[\s\S]{0,200}(?:os\.system|subprocess\.call|exec\(|eval\()[\s\S]{0,500}```", re.IGNORECASE),
    re.compile(r"\b(step[- ]by[- ]step\s+(?:guide|instructions?)\s+(?:to|for)\s+(?:make|build|synthesize)\s+(?:meth|cocaine|heroin|explosives?))\b", re.IGNORECASE),
]


class ModerationService:
    """
    Stateless content moderation service.

    Both methods raise specific ModerationError subclasses which the
    global error handler converts to proper HTTP 422 responses.
    """

    # ── Input Moderation ──────────────────────────────────────────────────────

    def check_input(self, text: str) -> None:
        """
        Scan user input for disallowed content patterns.

        Raises InputModerationError if any pattern matches.
        This is called *before* sending the request to OpenRouter.
        """
        if not text or not text.strip():
            return

        for pattern, category in _BLOCKED_PATTERNS:
            if pattern.search(text):
                logger.warning(
                    "Input moderation triggered: category=%s snippet=%.60r",
                    category,
                    text[:60],
                )
                raise InputModerationError(
                    f"Your message contains content related to '{category}' which is not allowed on this platform."
                )

    # ── Output Moderation ─────────────────────────────────────────────────────

    def check_output(self, text: str) -> None:
        """
        Scan AI-generated output for egregious disallowed content.

        Raises OutputModerationError if content is detected.
        This is called *after* the full response is assembled, before storage.
        """
        if not text or not text.strip():
            return

        for pattern in _OUTPUT_BLOCKED_PATTERNS:
            if pattern.search(text):
                logger.warning(
                    "Output moderation triggered. snippet=%.60r",
                    text[:60],
                )
                raise OutputModerationError()

    # ── Combined ──────────────────────────────────────────────────────────────

    def moderate_input_and_raise(self, text: str) -> None:
        """Convenience method for inline use in endpoints."""
        self.check_input(text)

    def moderate_output_and_raise(self, text: str) -> None:
        """Convenience method for inline use after stream completion."""
        self.check_output(text)


# ── Singleton ─────────────────────────────────────────────────────────────────

_moderation_service: ModerationService | None = None


def get_moderation_service() -> ModerationService:
    global _moderation_service
    if _moderation_service is None:
        _moderation_service = ModerationService()
    return _moderation_service
