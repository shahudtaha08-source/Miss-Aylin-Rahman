"""Local Ollama provider (temporary emergency fallback for OpenRouter).

Speaks Ollama's local HTTP API (default http://127.0.0.1:11434) so no extra
process is spawned per message. This provider receives the exact same message
list (system prompt, memory, context hierarchy) that would have been sent to
OpenRouter — it is a transport swap only, never a second personality or
conversation architecture.
"""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from brain.llm_client import LLMMessage, LLMResponse
from config.settings import Settings

logger = logging.getLogger("aylin.brain.ollama")


@dataclass
class OllamaHealth:
    """Result of the lightweight Ollama availability probe."""

    configured: bool
    reachable: bool
    model_available: Optional[bool] = None
    can_answer: Optional[bool] = None
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        if not self.configured or not self.reachable:
            return False
        if self.model_available is False:
            return False
        if self.can_answer is False:
            return False
        return True


class OllamaClient:
    """Async HTTP client for Ollama's local /api/chat endpoint."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.ollama_base_url,
            headers={"Content-Type": "application/json"},
            timeout=httpx.Timeout(
                settings.ollama_timeout, connect=settings.ollama_health_timeout
            ),
            transport=transport,
        )

    @property
    def configured(self) -> bool:
        """Fallback is only active when a concrete model name is configured."""
        return bool(self._settings.ollama_model.strip())

    async def close(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------------ #
    # Health check (startup only — never per message)
    # ------------------------------------------------------------------ #
    async def health_check(self, *, probe: bool = True) -> OllamaHealth:
        """Lightweight availability check: reachable / model exists / answers."""
        if not self.configured:
            return OllamaHealth(configured=False, reachable=False)

        health = OllamaHealth(configured=True, reachable=False)
        try:
            response = await self._client.get(
                "/api/tags",
                timeout=self._settings.ollama_health_timeout,
            )
            response.raise_for_status()
            health.reachable = True
        except (httpx.HTTPStatusError, httpx.RequestError, ValueError) as exc:
            health.error = f"{type(exc).__name__}: {exc}"
            return health

        try:
            names = [m.get("name", "") for m in response.json().get("models", [])]
        except (ValueError, AttributeError):
            names = []
        wanted = self._settings.ollama_model
        health.model_available = any(
            name == wanted or name.split(":")[0] == wanted.split(":")[0]
            for name in names
        )

        if health.model_available and probe:
            try:
                probe_response = await self._client.post(
                    "/api/generate",
                    json={
                        "model": wanted,
                        "prompt": "hi",
                        "stream": False,
                        "options": {"num_predict": 4},
                        "keep_alive": self._settings.ollama_keep_alive,
                    },
                    timeout=self._settings.ollama_timeout,
                )
                probe_response.raise_for_status()
                health.can_answer = True
            except (httpx.HTTPStatusError, httpx.RequestError, ValueError) as exc:
                health.can_answer = False
                health.error = f"{type(exc).__name__}: {exc}"

        return health

    # ------------------------------------------------------------------ #
    # Chat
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
        """Send the identical message list to the local Ollama model.

        ``seed`` defaults to None, which leaves generation on Ollama's
        deterministic default. Conversational calls pass an explicit random
        seed so replies are not locked to one deterministic rollout; memory
        extraction and summarization stay deterministic by omitting it.
        """
        if not self.configured:
            raise RuntimeError(
                "Ollama fallback is not configured (OLLAMA_MODEL is empty)"
            )

        ollama_messages = [await self._to_ollama_message(m) for m in messages]

        options: dict[str, Any] = {
            "temperature": (
                temperature
                if temperature is not None
                else self._settings.openrouter_temperature
            ),
            "top_p": top_p if top_p is not None else 0.9,
            "num_predict": max_tokens or self._settings.openrouter_max_tokens,
            "num_ctx": self._settings.ollama_num_ctx,
        }
        if seed is not None:
            options["seed"] = seed

        payload: dict[str, Any] = {
            "model": model or self._settings.ollama_model,
            "messages": ollama_messages,
            "stream": False,
            "options": options,
            "keep_alive": self._settings.ollama_keep_alive,
        }
        # JSON-mode mapping so memory extraction keeps working on fallback.
        if response_format and response_format.get("type") == "json_object":
            payload["format"] = "json"

        logger.info(
            "[OLLAMA REQUEST] model=%s messages=%d temperature=%s top_p=%s "
            "num_predict=%s num_ctx=%s seed=%s keep_alive=%s",
            payload["model"],
            len(payload["messages"]),
            payload["options"]["temperature"],
            payload["options"]["top_p"],
            payload["options"]["num_predict"],
            payload["options"]["num_ctx"],
            payload["options"].get("seed"),
            payload["keep_alive"],
        )

        try:
            response = await self._client.post("/api/chat", json=payload)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            logger.error(
                "[OLLAMA HTTP ERROR] status_code=%d response_text=%s",
                exc.response.status_code,
                exc.response.text,
            )
            raise
        except (httpx.RequestError, ValueError) as exc:
            logger.error(
                "[OLLAMA REQUEST ERROR] error=%s type=%s",
                str(exc),
                type(exc).__name__,
            )
            raise

        if isinstance(data, dict) and data.get("error"):
            raise RuntimeError(f"Ollama error: {data['error']}")
        if not isinstance(data, dict):
            raise ValueError(f"Unexpected Ollama response shape: {type(data).__name__}")

        self._log_native_metrics(data)

        content = (data.get("message") or {}).get("content") or ""
        if not isinstance(content, str):
            content = str(content)

        return LLMResponse(
            content=content.strip(),
            model=data.get("model", payload["model"]),
            prompt_tokens=data.get("prompt_eval_count", 0),
            completion_tokens=data.get("eval_count", 0),
            raw=data,
            provider="ollama",
        )

    async def chat_with_vision(
        self,
        text: str,
        image_urls: list[str],
        system_prompt: str,
    ) -> LLMResponse:
        """Image turn via Ollama (base64 images, identical system prompt)."""
        images = [await self._to_base64(url) for url in image_urls]
        messages = [
            LLMMessage(role="system", content=system_prompt),
            LLMMessage(
                role="user",
                content=[{"type": "text", "text": text}, *(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{b64}"},
                    }
                    for b64 in images
                )],
            ),
        ]
        return await self.chat_completion(messages)

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _nanoseconds_to_seconds(value: Any) -> float:
        """Convert an Ollama nanosecond duration to seconds (0.0 if absent)."""
        try:
            return round(float(value) / 1_000_000_000.0, 3)
        except (TypeError, ValueError):
            return 0.0

    def _log_native_metrics(self, data: dict[str, Any]) -> None:
        """Surface Ollama's native timing breakdown for the round-trip.

        Ollama reports durations in nanoseconds. Since the request is
        non-streaming, this splits the single awaited call into model load,
        prompt evaluation and token generation so latency work stays
        evidence-based instead of guessed.
        """
        logger.info(
            "[OLLAMA METRICS] model=%s total=%ss load=%ss prompt_eval=%ss "
            "prompt_tokens=%s eval=%ss completion_tokens=%s",
            data.get("model"),
            self._nanoseconds_to_seconds(data.get("total_duration")),
            self._nanoseconds_to_seconds(data.get("load_duration")),
            self._nanoseconds_to_seconds(data.get("prompt_eval_duration")),
            data.get("prompt_eval_count", 0),
            self._nanoseconds_to_seconds(data.get("eval_duration")),
            data.get("eval_count", 0),
        )

    async def _to_ollama_message(
        self, message: LLMMessage | dict[str, Any]
    ) -> dict[str, Any]:
        role = message.role if isinstance(message, LLMMessage) else message.get("role")
        content = (
            message.content
            if isinstance(message, LLMMessage)
            else message.get("content")
        )

        if isinstance(content, str):
            return {"role": role, "content": content}

        text_parts: list[str] = []
        images: list[str] = []
        for part in content or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                text_parts.append(part.get("text", ""))
            elif part.get("type") == "image_url":
                url = (part.get("image_url") or {}).get("url", "")
                if url:
                    images.append(await self._to_base64(url))

        result: dict[str, Any] = {"role": role, "content": "\n".join(text_parts)}
        if images:
            result["images"] = images
        return result

    async def _to_base64(self, url: str) -> str:
        """Ollama accepts base64 image data only — resolve data: or remote URLs."""
        if url.startswith("data:"):
            return url.split(",", 1)[-1]
        response = await self._client.get(url)
        response.raise_for_status()
        return base64.b64encode(response.content).decode("ascii")
