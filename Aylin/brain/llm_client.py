"""OpenRouter API client for chat completions."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol, runtime_checkable

import httpx

from config.settings import Settings

logger = logging.getLogger("aylin.brain.llm")


@dataclass
class LLMMessage:
    """Single message in LLM conversation."""

    role: str
    content: str | list[dict[str, Any]]


@dataclass
class LLMResponse:
    """Parsed LLM completion response."""

    content: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw: dict[str, Any] = field(default_factory=dict)
    # Diagnostic only ("openrouter" | "ollama"). Never surfaced to conversation.
    provider: str = "openrouter"


@runtime_checkable
class LLMProvider(Protocol):
    """Interface every LLM provider (OpenRouter, Ollama) must satisfy.

    ConversationManager/ResponseGenerator only ever see this interface, so the
    inference provider is an implementation detail of the brain.
    """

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
    ) -> LLMResponse: ...

    async def chat_with_vision(
        self,
        text: str,
        image_urls: list[str],
        system_prompt: str,
    ) -> LLMResponse: ...

    async def close(self) -> None: ...


class LLMClient:
    """Async HTTP client for OpenRouter chat completions."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.openrouter_base_url,
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "HTTP-Referer": "https://github.com/aylin-rahman",
                "X-Title": "Aylin Rahman AI Companion",
                "Content-Type": "application/json",
            },
            timeout=httpx.Timeout(60.0, connect=10.0),
        )

    async def close(self) -> None:
        await self._client.aclose()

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
        """Send chat completion request to OpenRouter.

        ``seed`` is accepted for interface parity with the Ollama primary and
        is intentionally ignored — OpenRouter has no seed parameter, and the
        emergency fallback must stay a pure transport swap.
        """
        
        # Log configuration values (never the key itself)
        logger.info(
            "[OPENROUTER CONFIG] base_url=%s model=%s api_key_present=%s",
            self._settings.openrouter_base_url,
            self._settings.openrouter_model,
            bool(self._settings.openrouter_api_key),
        )
        
        payload: dict[str, Any] = {
            "model": model or self._settings.openrouter_model,
            "messages": [
                {
                    "role": m.role if isinstance(m, LLMMessage) else m.get("role"),
                    "content": m.content if isinstance(m, LLMMessage) else m.get("content"),
                }
                for m in messages
            ],
            "temperature": temperature if temperature is not None else self._settings.openrouter_temperature,
            "max_tokens": max_tokens or self._settings.openrouter_max_tokens,
            "top_p": top_p if top_p is not None else 0.9,  # Add top_p for randomness
        }
        if response_format:
            payload["response_format"] = response_format

        logger.info(
            "[OPENROUTER REQUEST] model=%s temperature=%s top_p=%s max_tokens=%s messages=%d",
            payload["model"],
            payload["temperature"],
            payload["top_p"],
            payload["max_tokens"],
            len(payload["messages"]),
        )
        
        # Log the actual message content for debugging
        for i, msg in enumerate(payload["messages"][:3]):  # First 3 messages
            logger.debug(
                "[MESSAGE %d] role=%s content_length=%d content_preview=%s",
                i,
                msg["role"],
                len(str(msg["content"])),
                str(msg["content"])[:150] + "..." if len(str(msg["content"])) > 150 else str(msg["content"]),
            )

        try:
            logger.info("[OPENROUTER HTTP] Sending POST request to /chat/completions")
            response = await self._client.post("/chat/completions", json=payload)
            
            logger.info(
                "[OPENROUTER HTTP RESPONSE] status_code=%d headers=%s",
                response.status_code,
                dict(response.headers),
            )
            
            response.raise_for_status()
            data = response.json()
            
            logger.info(
                "[OPENROUTER RAW RESPONSE] response_keys=%s choices_count=%s",
                list(data.keys()) if isinstance(data, dict) else "not_a_dict",
                len(data.get("choices", [])) if isinstance(data, dict) else "N/A",
            )
            logger.debug("OpenRouter raw response: %s", data)
            
        except httpx.HTTPStatusError as exc:
            logger.error(
                "[OPENROUTER HTTP ERROR] status_code=%d response_text=%s",
                exc.response.status_code,
                exc.response.text,
            )
            raise
        except (httpx.RequestError, ValueError) as exc:
            logger.error("[OPENROUTER REQUEST ERROR] error=%s type=%s", str(exc), type(exc).__name__)
            raise

        content = ""
        logger.info("[OPENROUTER PARSING] Starting response parsing")
        
        if isinstance(data, dict):
            choices = data.get("choices")
            logger.info("[OPENROUTER PARSING] choices=%s is_list=%s", choices, isinstance(choices, list))
            
            if isinstance(choices, list) and choices:
                first_choice = choices[0]
                logger.info("[OPENROUTER PARSING] first_choice_keys=%s", list(first_choice.keys()) if isinstance(first_choice, dict) else "not_a_dict")
                
                if isinstance(first_choice, dict):
                    message = first_choice.get("message")
                    logger.info("[OPENROUTER PARSING] message=%s is_dict=%s", message, isinstance(message, dict))
                    
                    if isinstance(message, dict):
                        content = message.get("content", "")
                        reasoning = message.get("reasoning", "")
                        reasoning_content = message.get("reasoning_content", "")
                        
                        # Prefer content over reasoning - reasoning should never be shown to user
                        if not content or content is None:
                            if reasoning_content:
                                content = reasoning_content
                            elif reasoning:
                                # If only reasoning exists, this is invalid for conversational use
                                logger.warning("[OPENROUTER PARSING] Model returned only reasoning, no content - treating as invalid")
                                content = ""
                        
                        if content is None:
                            content = ""
                        logger.info("[OPENROUTER PARSING] extracted_content_length=%d reasoning_length=%d", len(content), len(reasoning) if reasoning else 0)
                    else:
                        content = first_choice.get("content") or first_choice.get("text") or ""
                        if content is None:
                            content = ""
                        logger.info("[OPENROUTER PARSING] fallback_content_length=%d", len(content))
            if not content:
                content = data.get("output_text") or data.get("generated_text") or ""
                if content is None:
                    content = ""
                logger.info("[OPENROUTER PARSING] alternative_content_length=%d", len(content))

        if not isinstance(content, str):
            content = str(content)
            logger.info("[OPENROUTER PARSING] converted_to_string length=%d", len(content))

        if not content or not content.strip():
            logger.warning("[OPENROUTER PARSING] EMPTY CONTENT - data=%s", data)
            # Return empty content but don't raise - let caller handle fallback
            content = ""

        usage = data.get("usage", {})
        logger.info(
            "[OPENROUTER PARSING COMPLETE] final_content_length=%d prompt_tokens=%s completion_tokens=%s",
            len(content),
            usage.get("prompt_tokens", "N/A"),
            usage.get("completion_tokens", "N/A"),
        )

        return LLMResponse(
            content=content.strip(),
            model=data.get("model", payload["model"]),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            raw=data,
        )

    async def chat_with_vision(
        self,
        text: str,
        image_urls: list[str],
        system_prompt: str,
    ) -> LLMResponse:
        """Future-ready multimodal completion."""
        content: list[dict[str, Any]] = [{"type": "text", "text": text}]
        for url in image_urls:
            content.append({"type": "image_url", "image_url": {"url": url}})

        messages = [
            LLMMessage(role="system", content=system_prompt),
            LLMMessage(role="user", content=content),
        ]
        return await self.chat_completion(
            messages,
            model=self._settings.openrouter_vision_model,
        )
