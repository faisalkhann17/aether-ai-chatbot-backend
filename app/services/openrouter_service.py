"""
services/openrouter_service.py — Async OpenRouter API client.

Handles both regular and streaming completions. Uses HTTPX AsyncClient
with retry logic, structured logging, and proper exception mapping.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncGenerator

import httpx

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    OpenRouterError,
    OpenRouterRateLimitError,
    OpenRouterTimeoutError,
)

logger = logging.getLogger(__name__)

_HTTP_REFERER = "https://ai-chatbot-platform.app"
_APP_TITLE = "AI Chatbot Platform"


class OpenRouterService:
    """
    Async wrapper around the OpenRouter /chat/completions endpoint.

    Designed to be instantiated once per application lifetime and shared
    via FastAPI dependency injection.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=str(self._settings.openrouter_base_url),
                headers={
                    "Authorization": f"Bearer {self._settings.openrouter_api_key}",
                    "HTTP-Referer": _HTTP_REFERER,
                    "X-Title": _APP_TITLE,
                    "Content-Type": "application/json",
                },
                timeout=httpx.Timeout(
                    connect=10.0,
                    read=self._settings.openrouter_timeout,
                    write=30.0,
                    pool=10.0,
                ),
            )
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    def _build_payload(
        self,
        model: str,
        messages: list[dict],
        stream: bool = False,
        max_tokens: int = 2048,
        temperature: float = 0.7,
        exclude_reasoning: bool = False,
    ) -> dict:
        payload: dict = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if exclude_reasoning:
            # OpenRouter's actual API shape for this is a top-level `reasoning`
            # object, not a flat kwarg — see:
            # https://openrouter.ai/docs/guides/best-practices/reasoning-tokens
            # The model still reasons internally (often improving answer
            # quality), but thinking-tokens are stripped from the response
            # rather than leaking into things like generated titles.
            payload["reasoning"] = {"exclude": True}
        return payload

    # ── Non-streaming completion ───────────────────────────────────────────────

    async def chat_completion(
        self,
        model_alias: str,
        messages: list[dict],
        max_tokens: int = 2048,
        temperature: float = 0.7,
        exclude_reasoning: bool = False,
    ) -> str:
        """
        Send a chat completion request and return the assistant content string.

        Retries up to settings.openrouter_max_retries times on transient errors.

        exclude_reasoning: many of the free-tier models (DeepSeek/GLM/Kimi
        thinking variants) emit chain-of-thought as part of the response.
        Set this for use cases like title generation where you only want
        the final answer, not the model's internal reasoning trace.
        """
        model = self._settings.resolve_model(model_alias)
        payload = self._build_payload(
            model, messages, stream=False, max_tokens=max_tokens,
            temperature=temperature, exclude_reasoning=exclude_reasoning,
        )

        for attempt in range(1, self._settings.openrouter_max_retries + 2):
            try:
                client = await self._get_client()
                response = await client.post("/chat/completions", json=payload)
                return self._parse_completion_response(response)

            except OpenRouterTimeoutError:
                raise
            except (OpenRouterError, OpenRouterRateLimitError):
                raise
            except httpx.TimeoutException as exc:
                if attempt > self._settings.openrouter_max_retries:
                    logger.error("OpenRouter timeout after %d attempts: %s", attempt, exc)
                    raise OpenRouterTimeoutError()
                wait = 2 ** attempt
                logger.warning("OpenRouter timeout attempt %d, retrying in %ds", attempt, wait)
                await asyncio.sleep(wait)
            except httpx.HTTPError as exc:
                if attempt > self._settings.openrouter_max_retries:
                    logger.error("OpenRouter HTTP error after %d attempts: %s", attempt, exc)
                    raise OpenRouterError(detail=str(exc))
                wait = 2 ** attempt
                logger.warning("OpenRouter HTTP error attempt %d, retrying in %ds", attempt, wait)
                await asyncio.sleep(wait)

    def _parse_completion_response(self, response: httpx.Response) -> str:
        if response.status_code == 429:
            raise OpenRouterRateLimitError()
        if response.status_code == 408:
            raise OpenRouterTimeoutError()
        if response.status_code >= 400:
            logger.error(
                "OpenRouter error %d: %s",
                response.status_code,
                response.text[:500],
            )
            raise OpenRouterError(
                message=f"AI service error (HTTP {response.status_code}).",
                detail=response.text,
            )

        try:
            data = response.json()
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, json.JSONDecodeError) as exc:
            logger.error("OpenRouter response parse error: %s | body: %s", exc, response.text[:500])
            raise OpenRouterError(message="Unexpected response format from AI service.", detail=str(exc))

    # ── Streaming completion ───────────────────────────────────────────────────

    async def stream_chat_completion(
        self,
        model_alias: str,
        messages: list[dict],
        max_tokens: int = 2048,
        temperature: float = 0.7,
    ) -> AsyncGenerator[str, None]:
        """
        Async generator that yields text tokens from a streaming completion.

        Each yielded value is a partial string (one or more tokens from the model).
        The caller is responsible for assembling the full response.

        Usage:
            async for token in service.stream_chat_completion(model, messages):
                yield f"data: {token}\\n\\n"
        """
        model = self._settings.resolve_model(model_alias)
        payload = self._build_payload(model, messages, stream=True, max_tokens=max_tokens, temperature=temperature)

        try:
            client = await self._get_client()
            async with client.stream("POST", "/chat/completions", json=payload) as response:
                if response.status_code == 429:
                    raise OpenRouterRateLimitError()
                if response.status_code >= 400:
                    body = await response.aread()
                    raise OpenRouterError(
                        message=f"AI service error (HTTP {response.status_code}).",
                        detail=body.decode(errors="replace")[:500],
                    )

                async for line in response.aiter_lines():
                    token = _parse_sse_line(line)
                    if token is not None:
                        yield token

        except (OpenRouterError, OpenRouterRateLimitError, OpenRouterTimeoutError):
            raise
        except httpx.TimeoutException as exc:
            logger.error("OpenRouter stream timeout: %s", exc)
            raise OpenRouterTimeoutError()
        except httpx.HTTPError as exc:
            logger.error("OpenRouter stream HTTP error: %s", exc)
            raise OpenRouterError(detail=str(exc))


def _parse_sse_line(line: str) -> str | None:
    """
    Parse a single Server-Sent Events line from OpenRouter.

    OpenRouter streams using the OpenAI SSE format:
        data: {"choices": [{"delta": {"content": "Hello"}}]}
        data: [DONE]
    """
    if not line.startswith("data:"):
        return None

    payload = line[len("data:"):].strip()

    if payload == "[DONE]":
        return None

    try:
        data = json.loads(payload)
        delta = data["choices"][0].get("delta", {})
        return delta.get("content")  # May be None if no content in this chunk
    except (json.JSONDecodeError, KeyError, IndexError):
        return None


# ── Dependency factory ────────────────────────────────────────────────────────

_openrouter_service: OpenRouterService | None = None


def get_openrouter_service() -> OpenRouterService:
    global _openrouter_service
    if _openrouter_service is None:
        _openrouter_service = OpenRouterService()
    return _openrouter_service