"""Local Ollama primary + OpenRouter emergency fallback: same Aylin brain.

Covers the provider abstraction, fallback conditions, context parity between
providers, provider metadata, and graceful failure behavior.
"""

from __future__ import annotations

import json
import logging
import random
import tempfile
import unittest
from pathlib import Path

import httpx

from brain.context_builder import ContextBuilder
from brain.conversation_manager import ConversationManager
from brain.initiative import InitiativeEngine
from brain.llm_client import LLMMessage, LLMResponse
from brain.llm_router import LLMRouter
from brain.ollama_client import OllamaClient
from brain.response_generator import ResponseGenerator
from config.settings import Settings
from database.connection import DatabaseConnection
from database.repositories.initiative_repo import InitiativeRepository
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager
from personality.engine import PersonalityEngine

USER_ID = 4242
API_KEY = "sk-or-super-secret-test-key-do-not-log"


def make_settings(**overrides) -> Settings:
    base = dict(
        discord_token="test-token",
        discord_owner_id=1,
        openrouter_api_key=API_KEY,
        proactive_messages_enabled=True,
        proactive_enabled=True,
        initiative_enabled=True,
        dataset_logging_enabled=False,
        memory_extraction_enabled=False,
        ollama_model="qwen2.5-coder:3b",
    )
    base.update(overrides)
    return Settings(**base)


def http_status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    response = httpx.Response(status_code, request=request, text="provider error")
    return httpx.HTTPStatusError(
        f"{status_code} error", request=request, response=response
    )


class RecordingPrimary:
    """Fake local Ollama primary client: records calls, then succeeds or fails."""

    def __init__(self, *, error: Exception | None = None, text: str = "primary reply"):
        self.error = error
        self.text = text
        self.calls: list[list[LLMMessage]] = []

    async def chat_completion(self, messages, **_kwargs):  # noqa: ANN001
        self.calls.append(messages)
        if self.error is not None:
            raise self.error
        return LLMResponse(
            content=self.text, model="qwen3:4b-instruct", provider="ollama"
        )

    async def chat_with_vision(self, text, image_urls, system_prompt):  # noqa: ANN001
        if self.error is not None:
            raise self.error
        return LLMResponse(
            content=self.text, model="qwen3:4b-instruct", provider="ollama"
        )

    async def close(self) -> None:  # noqa: ANN001
        return None


class RecordingFallback:
    """Fake OpenRouter emergency fallback: records the exact prompt it received."""

    def __init__(self, *, error: Exception | None = None, text: str = "openrouter reply"):
        self.error = error
        self.text = text
        self.calls: list[list[LLMMessage]] = []
        self.vision_calls: list[tuple] = []
        self.health_checked = 0

    async def chat_completion(self, messages, **_kwargs):  # noqa: ANN001
        self.calls.append(messages)
        if self.error is not None:
            raise self.error
        return LLMResponse(content=self.text, model="qwen/qwen3.7-flash")

    async def chat_with_vision(self, text, image_urls, system_prompt):  # noqa: ANN001
        self.vision_calls.append((text, image_urls, system_prompt))
        if self.error is not None:
            raise self.error
        return LLMResponse(content=self.text, model="qwen/qwen3.7-flash")

    async def close(self) -> None:
        return None

    async def health_check(self, *, probe: bool = True):  # noqa: ANN001
        from brain.ollama_client import OllamaHealth

        self.health_checked += 1
        return OllamaHealth(configured=True, reachable=True, model_available=True)


def sample_messages() -> list[LLMMessage]:
    return [
        LLMMessage(role="system", content="You are Aylin Rahman. <huge prompt>"),
        LLMMessage(role="user", content="kya kar rahi ho?"),
    ]


class RouterFallbackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.settings = make_settings()

    async def test_ollama_is_primary_openrouter_not_called(self) -> None:
        primary = RecordingPrimary(text="main theek hoon")
        fallback = RecordingFallback()
        router = LLMRouter(primary, fallback, self.settings)

        response = await router.chat_completion(sample_messages())

        self.assertEqual(response.content, "main theek hoon")
        self.assertEqual(response.provider, "ollama")
        self.assertEqual(router.last_provider, "ollama")
        self.assertEqual(len(primary.calls), 1)
        self.assertEqual(len(fallback.calls), 0)

    async def test_fallback_on_provider_availability_errors_only(self) -> None:
        availability_errors = [
            http_status_error(402),
            http_status_error(404),
            http_status_error(429),
            http_status_error(503),
            httpx.RequestError(
                "connection refused",
                request=httpx.Request("POST", "https://openrouter.ai/api/v1/x"),
            ),
            httpx.ReadTimeout(
                "timed out",
                request=httpx.Request("POST", "https://openrouter.ai/api/v1/x"),
            ),
        ]
        for exc in availability_errors:
            with self.subTest(error=str(exc)):
                primary = RecordingPrimary(error=exc)
                fallback = RecordingFallback()
                router = LLMRouter(primary, fallback, self.settings)

                response = await router.chat_completion(sample_messages())

                self.assertEqual(response.provider, "openrouter")
                self.assertEqual(response.content, "openrouter reply")
                self.assertEqual(router.last_provider, "openrouter")
                self.assertEqual(len(fallback.calls), 1)

    async def test_no_fallback_for_application_errors(self) -> None:
        request = httpx.Request("POST", "https://openrouter.ai/api/v1/x")
        application_errors: list[Exception] = [
            http_status_error(400),
            http_status_error(401),
            http_status_error(422),
            ValueError("bad json"),
            RuntimeError("bug in prompt construction"),
        ]
        for exc in application_errors:
            with self.subTest(error=str(exc)):
                primary = RecordingPrimary(error=exc)
                fallback = RecordingFallback()
                router = LLMRouter(primary, fallback, self.settings)

                with self.assertRaises(type(exc)):
                    await router.chat_completion(sample_messages())
                self.assertEqual(len(fallback.calls), 0)
                self.assertIsNone(router.last_provider)

    async def test_no_fallback_when_openrouter_not_configured(self) -> None:
        settings = make_settings(openrouter_api_key="")
        primary = RecordingPrimary(error=http_status_error(402))
        fallback = RecordingFallback()
        router = LLMRouter(primary, fallback, settings)

        with self.assertRaises(httpx.HTTPStatusError):
            await router.chat_completion(sample_messages())
        self.assertEqual(len(fallback.calls), 0)

    async def test_same_prompt_and_context_reaches_both_providers(self) -> None:
        messages = sample_messages()
        primary = RecordingPrimary(error=http_status_error(402))
        fallback = RecordingFallback()
        router = LLMRouter(primary, fallback, self.settings)

        await router.chat_completion(messages)

        sent_primary = [(m.role, m.content) for m in primary.calls[0]]
        sent_fallback = [(m.role, m.content) for m in fallback.calls[0]]
        self.assertEqual(sent_primary, sent_fallback)
        self.assertEqual(
            sent_fallback,
            [(m.role, m.content) for m in messages],
            "fallback must receive the identical context hierarchy",
        )

    async def test_fallback_failure_surfaces_primary_error(self) -> None:
        primary = RecordingPrimary(error=http_status_error(402))
        fallback = RecordingFallback(error=ConnectionError("ollama down"))
        router = LLMRouter(primary, fallback, self.settings)

        with self.assertRaises(httpx.HTTPStatusError):
            await router.chat_completion(sample_messages())

    async def test_provider_metadata_recorded_on_response(self) -> None:
        primary = RecordingPrimary(error=http_status_error(402))
        fallback = RecordingFallback()
        router = LLMRouter(primary, fallback, self.settings)

        response = await router.chat_completion(sample_messages())

        self.assertEqual(response.provider, "openrouter")
        self.assertEqual(router.last_provider, "openrouter")
        self.assertEqual(response.model, "qwen/qwen3.7-flash")

    async def test_vision_also_falls_back(self) -> None:
        primary = RecordingPrimary(error=http_status_error(503))
        fallback = RecordingFallback()
        router = LLMRouter(primary, fallback, self.settings)

        response = await router.chat_with_vision("image dekho", ["https://x/y.png"], "sys")

        self.assertEqual(response.provider, "openrouter")
        self.assertEqual(len(fallback.vision_calls), 1)
        self.assertEqual(fallback.vision_calls[0][0], "image dekho")

    async def test_no_api_key_logged(self) -> None:
        primary = RecordingPrimary(error=http_status_error(402))
        fallback = RecordingFallback()
        router = LLMRouter(primary, fallback, self.settings)

        records: list[str] = []

        class Capture(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:  # noqa: ANN001
                records.append(record.getMessage())

        handler = Capture()
        root = logging.getLogger()
        old_level = root.level
        root.setLevel(logging.DEBUG)
        root.addHandler(handler)
        try:
            await router.chat_completion(sample_messages())
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)

        self.assertTrue(records, "expected router logs for diagnostics")
        self.assertFalse(
            any(API_KEY in message for message in records),
            "API key must never be logged",
        )


class OllamaClientTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.settings = make_settings()
        self.captured: dict = {}

    def _client(self, handler) -> OllamaClient:  # noqa: ANN001
        transport = httpx.MockTransport(handler)
        return OllamaClient(self.settings, transport=transport)

    async def test_request_shape_and_response_normalization(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.captured["path"] = request.url.path
            self.captured["json"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "model": "qwen2.5-coder:3b",
                    "message": {"role": "assistant", "content": "  main theek hoon  "},
                    "done": True,
                    "prompt_eval_count": 120,
                    "eval_count": 14,
                },
            )

        client = self._client(handler)
        messages = sample_messages()
        response = await client.chat_completion(
            messages, temperature=0.9, top_p=0.85, max_tokens=512
        )
        await client.close()

        payload = self.captured["json"]
        self.assertEqual(self.captured["path"], "/api/chat")
        self.assertEqual(payload["model"], "qwen2.5-coder:3b")
        self.assertIs(payload["stream"], False)
        self.assertEqual(payload["messages"], [
            {"role": "system", "content": "You are Aylin Rahman. <huge prompt>"},
            {"role": "user", "content": "kya kar rahi ho?"},
        ])
        self.assertEqual(payload["options"]["temperature"], 0.9)
        self.assertEqual(payload["options"]["top_p"], 0.85)
        self.assertEqual(payload["options"]["num_predict"], 512)
        self.assertEqual(payload["options"]["num_ctx"], 16384)
        self.assertNotIn("format", payload)

        self.assertEqual(response.content, "main theek hoon")
        self.assertEqual(response.provider, "ollama")
        self.assertEqual(response.prompt_tokens, 120)
        self.assertEqual(response.completion_tokens, 14)
        self.assertEqual(response.model, "qwen2.5-coder:3b")

    async def test_json_response_format_maps_to_ollama_format(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.captured["json"] = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "model": "qwen2.5-coder:3b",
                    "message": {"role": "assistant", "content": "[{}]"},
                },
            )

        client = self._client(handler)
        await client.chat_completion(
            sample_messages(), response_format={"type": "json_object"}
        )
        await client.close()

        self.assertEqual(self.captured["json"]["format"], "json")

    async def test_http_error_is_raised_not_swallowed(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404, text="model not found")

        client = self._client(handler)
        with self.assertRaises(httpx.HTTPStatusError):
            await client.chat_completion(sample_messages())
        await client.close()

    async def test_unconfigured_model_raises(self) -> None:
        client = OllamaClient(make_settings(ollama_model=""))
        with self.assertRaises(RuntimeError):
            await client.chat_completion(sample_messages())
        await client.close()

    async def test_health_check_reports_available_model(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/tags":
                return httpx.Response(
                    200, json={"models": [{"name": "qwen2.5-coder:3b"}]}
                )
            if request.url.path == "/api/generate":
                return httpx.Response(200, json={"response": "hi"})
            return httpx.Response(404)

        client = self._client(handler)
        health = await client.health_check()
        await client.close()

        self.assertTrue(health.configured)
        self.assertTrue(health.reachable)
        self.assertTrue(health.model_available)
        self.assertTrue(health.can_answer)
        self.assertTrue(health.ok)

    async def test_health_check_reports_missing_model(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200, json={"models": [{"name": "phi3:latest"}]}
            )

        client = self._client(handler)
        health = await client.health_check()
        await client.close()

        self.assertTrue(health.reachable)
        self.assertFalse(health.model_available)
        self.assertFalse(health.ok)

    async def test_health_check_reports_unreachable_service(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused", request=request)

        client = self._client(handler)
        health = await client.health_check()
        await client.close()

        self.assertFalse(health.reachable)
        self.assertFalse(health.ok)
        self.assertIsNotNone(health.error)


class ConversationManagerFallbackTests(unittest.IsolatedAsyncioTestCase):
    """ConversationManager stays the single source of truth across providers."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.db = DatabaseConnection(tmp / "test.db")
        self.settings = make_settings(
            database_path=tmp / "test.db", log_file=tmp / "test.log"
        )
        self.users = UserRepository(self.db)
        self.memory = MemoryManager(self.db, self.settings)
        self.emotions = EmotionEngine(self.db, self.settings)
        self.personality = PersonalityEngine(self.settings.prompts_dir)
        self.context_builder = ContextBuilder()
        self.initiative_repo = InitiativeRepository(self.db)

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    def _manager(self, router: LLMRouter) -> ConversationManager:
        generator = ResponseGenerator(router, self.context_builder, self.settings)
        return ConversationManager(
            settings=self.settings,
            user_repo=self.users,
            memory_manager=self.memory,
            emotion_engine=self.emotions,
            personality_engine=self.personality,
            response_generator=generator,
            context_builder=self.context_builder,
            initiative_engine=InitiativeEngine(rng=random.Random(3)),
            initiative_repo=self.initiative_repo,
        )

    async def _send(self, manager: ConversationManager, text: str):
        return await manager.handle_message(
            user_id=USER_ID,
            username="taha",
            display_name="Taha",
            content=text,
            channel_id=7,
        )

    async def test_fallback_turn_feels_like_normal_conversation(self) -> None:
        primary = RecordingPrimary(error=http_status_error(402))
        fallback = RecordingFallback(text="bas kaam kar rahi hoon, tum batao?")
        router = LLMRouter(primary, fallback, self.settings)
        manager = self._manager(router)

        response = await self._send(manager, "kya kar rahi ho?")

        self.assertIsNotNone(response)
        self.assertEqual(response.text, "bas kaam kar rahi hoon, tum batao?")
        # Provider is diagnostic only — never part of the user-facing reply.
        self.assertNotIn("ollama", response.text.lower())
        self.assertNotIn("openrouter", response.text.lower())
        self.assertEqual(manager.get_debug_info()["provider"], "openrouter")

        # Same brain: the full context hierarchy reached the fallback.
        self.assertGreaterEqual(len(fallback.calls[0]), 2)
        self.assertEqual(fallback.calls[0][0].role, "system")
        self.assertIn("Aylin", fallback.calls[0][0].content)

        # Memory is not duplicated: exactly one exchange recorded.
        recent = await self.memory.get_recent_messages(USER_ID)
        user_msgs = [m for m in recent if m.role == "user"]
        self.assertEqual(len(user_msgs), 1)
        self.assertEqual(len(recent), 2)

    async def test_ollama_failure_uses_existing_graceful_fallback(self) -> None:
        primary = RecordingPrimary(error=http_status_error(402))
        fallback = RecordingFallback(error=ConnectionError("ollama down"))
        router = LLMRouter(primary, fallback, self.settings)
        manager = self._manager(router)

        response = await self._send(manager, "kya kar rahi ho?")

        self.assertIsNotNone(response)
        self.assertEqual(
            response.text,
            "I'm sorry, I'm not sure how to respond to that right now.",
        )
        self.assertEqual(manager.get_debug_info()["final_response_source"], "FALLBACK")

    async def test_normal_turn_uses_ollama_not_openrouter(self) -> None:
        primary = RecordingPrimary(text="main theek hoon yaar")
        fallback = RecordingFallback()
        router = LLMRouter(primary, fallback, self.settings)
        manager = self._manager(router)

        response = await self._send(manager, "kya kar rahi ho?")

        self.assertEqual(response.text, "main theek hoon yaar")
        self.assertEqual(len(fallback.calls), 0)
        self.assertEqual(manager.get_debug_info()["provider"], "ollama")


if __name__ == "__main__":
    unittest.main()
