"""Primary + fallback LLM routing (local Ollama first, OpenRouter second).

ConversationManager and ResponseGenerator talk to this router through the same
LLMProvider interface they would use for a single client. The router is a pure
transport concern:

- Local Ollama (qwen3:4b-instruct) is ALWAYS the primary. Normal successful
  messages never touch OpenRouter.
- OpenRouter (qwen/qwen3.7-flash) is attempted ONLY for provider-availability
  failures at the primary (connection failure, timeout, unavailable
  model/service, HTTP 402/404/408/429, 5xx upstream). Ordinary application
  errors (bad request, auth/config errors, coding exceptions) are re-raised
  unchanged so bugs still surface.
- The exact same message list — Aylin's full prompt, memory, context
  hierarchy — is handed to the fallback. No second conversation state,
  no separate history, no provider-specific prompt.

Provider usage per turn is recorded as diagnostic metadata only
(`LLMResponse.provider`, router.last_provider). It is never shown to Taha.
"""

from __future__ import annotations

import logging
from typing import Awaitable, Callable, Optional

import httpx

from brain.llm_client import LLMMessage, LLMResponse
from config.settings import Settings

logger = logging.getLogger("aylin.brain.router")

# Provider-availability failures only. Everything else (400/401/403/422,
# ValueError, bugs) must surface as an application error.
# 404 = requested model/service unavailable at the primary (e.g. Ollama model
# not pulled). 402 is OpenRouter's out-of-credits signal.
FALLBACK_STATUS_CODES = frozenset({402, 404, 408, 429, 500, 502, 503, 504, 522, 529})


class LLMRouter:
    """Routes each LLM call to local Ollama, falling back to OpenRouter when needed."""

    def __init__(
        self,
        primary: object,
        fallback: object,
        settings: Settings,
        *,
        primary_provider: str = "ollama",
        fallback_provider: str = "openrouter",
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._settings = settings
        self._primary_provider = primary_provider
        self._fallback_provider = fallback_provider
        self._last_provider: Optional[str] = None
        # Set once the fallback returns HTTP 402 (out of credits). 402 is a
        # terminal account state, so re-attempting it every turn only adds
        # latency without ever succeeding. Reset by restarting the process.
        self._fallback_unavailable = False

    # ------------------------------------------------------------------ #
    # Diagnostics (never surfaced to Discord conversation)
    # ------------------------------------------------------------------ #
    @property
    def last_provider(self) -> Optional[str]:
        """Provider used for the most recent turn ("ollama" | "openrouter")."""
        return self._last_provider

    @property
    def fallback_enabled(self) -> bool:
        if self._fallback_provider == "ollama":
            return bool(getattr(self._settings, "ollama_model", "").strip())
        return bool(getattr(self._settings, "openrouter_api_key", "").strip())

    async def health_check(self) -> bool:
        """Startup-only Ollama availability probe. Never called per message."""
        client = (
            self._primary
            if hasattr(self._primary, "health_check")
            else self._fallback
        )
        health = await client.health_check()
        logger.info(
            "[OLLAMA HEALTH] configured=%s reachable=%s model=%s "
            "model_available=%s can_answer=%s error=%s",
            health.configured,
            health.reachable,
            getattr(self._settings, "ollama_model", ""),
            health.model_available,
            health.can_answer,
            health.error,
        )
        if health.configured and not health.ok:
            logger.warning(
                "Ollama primary unavailable — %s remains the emergency fallback",
                self._fallback_provider,
            )
        return health.ok

    async def close(self) -> None:
        for name, client in (("primary", self._primary), ("fallback", self._fallback)):
            close = getattr(client, "close", None)
            if close is None:
                continue
            try:
                await close()
            except Exception as exc:  # pragma: no cover - shutdown best effort
                logger.warning("Error closing %s LLM client: %s", name, exc)

    # ------------------------------------------------------------------ #
    # Calls
    # ------------------------------------------------------------------ #
    async def chat_completion(
        self,
        messages: list[LLMMessage],
        *,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        top_p: Optional[float] = None,
        response_format: Optional[dict[str, str]] = None,
        seed: Optional[int] = None,
    ) -> LLMResponse:
        try:
            response = await self._primary.chat_completion(
                messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                top_p=top_p,
                response_format=response_format,
                seed=seed,
            )
        except Exception as exc:
            if not self._is_provider_availability_error(exc):
                logger.error(
                    "[LLM ROUTER] primary failed with application error "
                    "(no fallback): type=%s error=%s",
                    type(exc).__name__,
                    exc,
                )
                raise
            return await self._fallback_call(
                exc,
                lambda: self._fallback.chat_completion(
                    messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    top_p=top_p,
                    response_format=response_format,
                    seed=seed,
                ),
            )

        response.provider = response.provider or self._primary_provider
        self._last_provider = response.provider
        logger.info(
            "[LLM PROVIDER] provider=%s model=%s", response.provider, response.model
        )
        return response

    async def chat_with_vision(
        self,
        text: str,
        image_urls: list[str],
        system_prompt: str,
    ) -> LLMResponse:
        try:
            response = await self._primary.chat_with_vision(
                text, image_urls, system_prompt
            )
        except Exception as exc:
            if not self._is_provider_availability_error(exc):
                logger.error(
                    "[LLM ROUTER] primary vision call failed with application "
                    "error (no fallback): type=%s error=%s",
                    type(exc).__name__,
                    exc,
                )
                raise
            return await self._fallback_call(
                exc,
                lambda: self._fallback.chat_with_vision(
                    text, image_urls, system_prompt
                ),
            )

        response.provider = response.provider or self._primary_provider
        self._last_provider = response.provider
        logger.info(
            "[LLM PROVIDER] provider=%s model=%s (vision)",
            response.provider,
            response.model,
        )
        return response

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    def _is_provider_availability_error(self, exc: Exception) -> bool:
        if not self.fallback_enabled or self._fallback_unavailable:
            return False
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in FALLBACK_STATUS_CODES
        # Connection failure / timeout / transport-level outage.
        if isinstance(exc, httpx.RequestError):
            return True
        return False

    def _fallback_reason(self, exc: Exception) -> str:
        if isinstance(exc, httpx.HTTPStatusError):
            return f"HTTP {exc.response.status_code}"
        return f"{type(exc).__name__}: {exc}"

    async def _fallback_call(
        self,
        primary_exc: Exception,
        factory: Callable[[], Awaitable[LLMResponse]],
    ) -> LLMResponse:
        reason = self._fallback_reason(primary_exc)
        logger.warning(
            "[LLM ROUTER] %s unavailable (%s) — attempting %s fallback",
            self._primary_provider,
            reason,
            self._fallback_provider,
        )
        try:
            response = await factory()
        except Exception as fallback_exc:
            if (
                isinstance(fallback_exc, httpx.HTTPStatusError)
                and fallback_exc.response.status_code == 402
                and not self._fallback_unavailable
            ):
                self._fallback_unavailable = True
                logger.warning(
                    "[LLM ROUTER] %s fallback disabled for this session "
                    "(HTTP 402: insufficient credits)",
                    self._fallback_provider,
                )
            logger.error(
                "[LLM ROUTER] %s fallback also failed: type=%s error=%s",
                self._fallback_provider,
                type(fallback_exc).__name__,
                fallback_exc,
            )
            # Surface the original provider failure; the app's existing
            # error path (canned fallback reply) stays in control.
            raise primary_exc from fallback_exc

        response.provider = response.provider or self._fallback_provider
        self._last_provider = response.provider
        logger.info(
            "[LLM PROVIDER] provider=%s model=%s fallback_reason=%s",
            response.provider,
            response.model,
            reason,
        )
        return response
