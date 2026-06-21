"""
core/exceptions.py — Custom application exceptions.

Every exception maps to a specific HTTP status code and carries a
human-readable message safe to return to the client.
"""

from http import HTTPStatus


class AppException(Exception):
    """Base class for all application-level exceptions."""

    status_code: int = HTTPStatus.INTERNAL_SERVER_ERROR
    default_message: str = "An unexpected error occurred."

    def __init__(self, message: str | None = None, detail: str | None = None) -> None:
        self.message = message or self.default_message
        self.detail = detail  # extra context for logging — NOT sent to the client
        super().__init__(self.message)


# ── Authentication ────────────────────────────────────────────────────────────

class AuthenticationError(AppException):
    status_code = HTTPStatus.UNAUTHORIZED
    default_message = "Authentication required."


class InvalidTokenError(AppException):
    status_code = HTTPStatus.UNAUTHORIZED
    default_message = "Invalid or expired token."


class PermissionDeniedError(AppException):
    status_code = HTTPStatus.FORBIDDEN
    default_message = "You do not have permission to perform this action."


# ── Resource ──────────────────────────────────────────────────────────────────

class NotFoundError(AppException):
    status_code = HTTPStatus.NOT_FOUND
    default_message = "The requested resource was not found."


class ConflictError(AppException):
    status_code = HTTPStatus.CONFLICT
    default_message = "A conflict occurred with the current state of the resource."


# ── Validation ────────────────────────────────────────────────────────────────

class ValidationError(AppException):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    default_message = "Input validation failed."


class InvalidModelError(AppException):
    status_code = HTTPStatus.BAD_REQUEST
    default_message = "The requested AI model is not supported."


# ── Moderation ────────────────────────────────────────────────────────────────

class ModerationError(AppException):
    """Raised when content violates the platform's safety policy."""
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    default_message = "Your message was flagged by our content moderation system."


class InputModerationError(ModerationError):
    default_message = "Your message contains content that is not allowed on this platform."


class OutputModerationError(ModerationError):
    default_message = "The AI response contained disallowed content and was not delivered."


# ── External Services ─────────────────────────────────────────────────────────

class OpenRouterError(AppException):
    status_code = HTTPStatus.BAD_GATEWAY
    default_message = "The AI service returned an error. Please try again."


class OpenRouterTimeoutError(AppException):
    status_code = HTTPStatus.GATEWAY_TIMEOUT
    default_message = "The AI service took too long to respond. Please try again."


class OpenRouterRateLimitError(AppException):
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    default_message = "AI service rate limit reached. Please wait a moment and try again."


class SupabaseError(AppException):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    default_message = "A database error occurred. Please try again."


# ── Rate Limiting ─────────────────────────────────────────────────────────────

class RateLimitError(AppException):
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    default_message = "Too many requests. Please slow down."
