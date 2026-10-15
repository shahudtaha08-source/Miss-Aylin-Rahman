"""Focused fixes for the verified timeout/concurrency issue.

Covers:
- per-user serialization (ordering within a user, independence across users,
  idle-lock cleanup)
- conversational output cap (512 tokens, conversational path only)
- Ollama timeout configuration default
- OpenRouter HTTP 402 fallback circuit breaker

Deterministic, offline (no live Ollama/Discord/OpenRouter calls).
"""

from __future__ import annotations

import asyncio
import unittest

import httpx

from bot.events import EventHandler
from brain.context_builder import BuiltContext, ContextBuilder
from brain.conversation_manager import ConversationResponse
from brain.llm_client import LLMMessage, LLMResponse
from brain.llm_router import LLMRouter
from brain.response_generator import CONVERSATIONAL_MAX_TOKENS, ResponseGenerator
from config.settings import Settings


def make_settings(**overrides) -> Settings:
    base = dict(
        discord_token="test-token",
        discord_owner_id=1,
        openrouter_api_key="test-key",
        dataset_logging_enabled=False,
        memory_extraction_enabled=False,
    )
    base.update(overrides)
    return Settings(**base)


# --------------------------------------------------------------------------- #
# Per-user serialization
# --------------------------------------------------------------------------- #
class _FakeAuthor:
    def __init__(self, uid: int) -> None:
        self.id = uid
        self.display_name = f"user{uid}"

    def __str__(self) -> str:
        return self.display_name


class _FakeChannel:
    def __init__(self) -> None:
        self.id = 0
        self.sent: list[str] = []

    async def send(self, text: str) -> None:
        self.sent.append(text)


class _FakeMessage:
    def __init__(self, uid: int, content: str, channel: _FakeChannel) -> None:
        self.author = _FakeAuthor(uid)
        self.content = content
        self.channel = channel
        self.reference = None
        self.attachments: list = []
        self.guild = None


class _FakeTyping:
    async def simulate_typing(self, channel, text) -> None:  # noqa: ANN001
        return None


class _FakeConversation:
    """Records start/end order; optional per-user block gate for concurrency."""

    def __init__(self) -> None:
        self.events: list[tuple[str, int, str]] = []
        self.block: asyncio.Event | None = None
        self.block_user: int | None = None

    async def handle_message(self, *, user_id, content, **_kwargs):  # noqa: ANN001
        self.events.append(("start", user_id, content))
        await asyncio.sleep(0)  # yield so an unsynchronized overlap would show
        if self.block is not None and user_id == self.block_user:
            await self.block.wait()
        self.events.append(("end", user_id, content))
        return ConversationResponse(text=f"reply:{content}", emotion="neutral")


class _AlwaysRespondHandler(EventHandler):
    def _should_respond(self, message) -> bool:  # noqa: ANN001
        return True


def _handler(conversation: _FakeConversation) -> EventHandler:
    return _AlwaysRespondHandler(
        conversation_manager=conversation,
        typing_simulator=_FakeTyping(),
        owner_id=1,
    )


class PerUserSerializationTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_user_messages_are_serialized_in_order(self) -> None:
        conv = _FakeConversation()
        handler = _handler(conv)
        channel = _FakeChannel()

        await asyncio.gather(
            handler.on_message(None, _FakeMessage(1, "pehla", channel)),
            handler.on_message(None, _FakeMessage(1, "dusra", channel)),
        )

        self.assertEqual(
            conv.events,
            [
                ("start", 1, "pehla"),
                ("end", 1, "pehla"),
                ("start", 1, "dusra"),
                ("end", 1, "dusra"),
            ],
        )
        self.assertEqual(channel.sent, ["reply:pehla", "reply:dusra"])

    async def test_different_users_are_not_blocked_by_each_other(self) -> None:
        conv = _FakeConversation()
        conv.block = asyncio.Event()
        conv.block_user = 1
        handler = _handler(conv)
        ch1, ch2 = _FakeChannel(), _FakeChannel()

        task_a = asyncio.create_task(
            handler.on_message(None, _FakeMessage(1, "a", ch1))
        )
        await asyncio.sleep(0.01)  # let A take its lock and block

        task_b = asyncio.create_task(
            handler.on_message(None, _FakeMessage(2, "b", ch2))
        )
        await asyncio.wait_for(task_b, timeout=1.0)

        self.assertFalse(task_a.done(), "user 1 must still be blocked")
        self.assertEqual(ch2.sent, ["reply:b"], "user 2 must complete independently")

        conv.block.set()
        await asyncio.wait_for(task_a, timeout=1.0)
        self.assertEqual(ch1.sent, ["reply:a"])

    async def test_idle_user_locks_are_cleaned_up(self) -> None:
        conv = _FakeConversation()
        handler = _handler(conv)
        channel = _FakeChannel()

        await handler.on_message(None, _FakeMessage(1, "hi", channel))

        self.assertEqual(handler._user_locks._locks, {})
        self.assertEqual(handler._user_locks._refcounts, {})


# --------------------------------------------------------------------------- #
# Conversational output cap
# --------------------------------------------------------------------------- #
class _RecordingLLM:
    def __init__(self, text: str = "ok") -> None:
        self.text = text
        self.calls: list[dict] = []

    async def chat_completion(self, messages, **kwargs):  # noqa: ANN001
        self.calls.append(kwargs)
        return LLMResponse(content=self.text, model="m", provider="ollama")

    async def chat_with_vision(self, text, image_urls, system_prompt):  # noqa: ANN001
        return LLMResponse(content=self.text, model="m", provider="ollama")


class ConversationalTokenCapTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_reply_caps_conversational_tokens(self) -> None:
        settings = make_settings()
        llm = _RecordingLLM()
        generator = ResponseGenerator(llm, ContextBuilder(), settings)
        built = BuiltContext(
            messages=[
                LLMMessage(role="system", content="system"),
                LLMMessage(role="user", content="kya kar rahi ho?"),
            ],
            metadata={},
        )

        await generator.generate_reply(built)

        self.assertEqual(llm.calls[0]["max_tokens"], CONVERSATIONAL_MAX_TOKENS)
        self.assertEqual(CONVERSATIONAL_MAX_TOKENS, 512)

    async def test_extraction_and_summary_limits_unchanged(self) -> None:
        settings = make_settings()
        llm = _RecordingLLM(text="[]")
        generator = ResponseGenerator(llm, ContextBuilder(), settings)

        await generator.extract_memories("prompt", "user", "assistant", [])
        self.assertEqual(llm.calls[0]["max_tokens"], 512)
        self.assertEqual(llm.calls[0]["temperature"], 0.3)
        self.assertEqual(llm.calls[0]["response_format"], {"type": "json_object"})

        await generator.summarize_conversation(
            "summary", [LLMMessage(role="user", content="hi")]
        )
        self.assertEqual(llm.calls[1]["max_tokens"], 400)


# --------------------------------------------------------------------------- #
# Ollama timeout configuration
# --------------------------------------------------------------------------- #
class OllamaTimeoutConfigTests(unittest.TestCase):
    def test_default_ollama_timeout_is_240(self) -> None:
        self.assertEqual(make_settings().ollama_timeout, 240.0)

    def test_health_timeout_unchanged(self) -> None:
        self.assertEqual(make_settings().ollama_health_timeout, 5.0)

    def test_ollama_timeout_is_configurable(self) -> None:
        self.assertEqual(make_settings(ollama_timeout=300.0).ollama_timeout, 300.0)


# --------------------------------------------------------------------------- #
# OpenRouter 402 fallback circuit breaker
# --------------------------------------------------------------------------- #
def _http_status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    response = httpx.Response(status_code, request=request, text="provider error")
    return httpx.HTTPStatusError(f"{status_code} error", request=request, response=response)


def _read_timeout() -> httpx.ReadTimeout:
    request = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
    return httpx.ReadTimeout("timed out", request=request)


class _RecordingPrimary:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    async def chat_completion(self, messages, **_kwargs):  # noqa: ANN001
        self.calls += 1
        if self.error is not None:
            raise self.error
        return LLMResponse(content="primary", model="qwen3:4b-instruct", provider="ollama")

    async def chat_with_vision(self, text, image_urls, system_prompt):  # noqa: ANN001
        if self.error is not None:
            raise self.error
        return LLMResponse(content="primary", model="qwen3:4b-instruct", provider="ollama")

    async def close(self) -> None:
        return None


class _RecordingFallback:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    async def chat_completion(self, messages, **_kwargs):  # noqa: ANN001
        self.calls += 1
        if self.error is not None:
            raise self.error
        return LLMResponse(content="fallback", model="openrouter")

    async def chat_with_vision(self, text, image_urls, system_prompt):  # noqa: ANN001
        if self.error is not None:
            raise self.error
        return LLMResponse(content="fallback", model="openrouter")

    async def close(self) -> None:
        return None

    async def health_check(self, *, probe: bool = True):  # noqa: ANN001
        from brain.ollama_client import OllamaHealth

        return OllamaHealth(configured=True, reachable=True, model_available=True)


def _messages() -> list[LLMMessage]:
    return [LLMMessage(role="user", content="kahan the jaan aap")]


class FallbackCircuitBreakerTests(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_402_disables_further_fallback_attempts(self) -> None:
        primary = _RecordingPrimary(error=_read_timeout())
        fallback = _RecordingFallback(error=_http_status_error(402))
        router = LLMRouter(primary, fallback, make_settings())

        for _ in range(3):
            with self.assertRaises(httpx.RequestError):
                await router.chat_completion(_messages())

        self.assertEqual(fallback.calls, 1, "402 must not be retried every turn")
        self.assertEqual(primary.calls, 3, "primary is still attempted each turn")

    async def test_non_402_fallback_error_keeps_fallback_available(self) -> None:
        primary = _RecordingPrimary(error=_read_timeout())
        fallback = _RecordingFallback(error=_http_status_error(500))
        router = LLMRouter(primary, fallback, make_settings())

        for _ in range(2):
            with self.assertRaises(httpx.RequestError):
                await router.chat_completion(_messages())

        self.assertEqual(fallback.calls, 2)

    async def test_successful_fallback_still_works_before_any_402(self) -> None:
        primary = _RecordingPrimary(error=_read_timeout())
        fallback = _RecordingFallback()
        router = LLMRouter(primary, fallback, make_settings())

        response = await router.chat_completion(_messages())

        self.assertEqual(response.provider, "openrouter")
        self.assertEqual(fallback.calls, 1)


if __name__ == "__main__":
    unittest.main()
