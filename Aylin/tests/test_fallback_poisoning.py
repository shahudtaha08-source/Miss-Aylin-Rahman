"""A failed generation must not poison subsequent turns.

If a provider call fails once, the canned apology is returned for that turn
ONLY. The next user message must trigger a fresh generation attempt that
reaches the LLM again (not a repeat of the apology), and the next reply must
reflect the active provider/context.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from brain.context_builder import ContextBuilder
from brain.conversation_manager import ConversationManager
from brain.llm_client import LLMResponse
from brain.response_generator import ResponseGenerator
from config.settings import Settings
from database.connection import DatabaseConnection
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager
from personality.engine import PersonalityEngine

USER_ID = 4242


class FlakyLLMClient:
    """Fails for the first ``fails`` chat_completion calls, then succeeds."""

    def __init__(self, text: str = "naya prompt, nayi generation", fails: int = 1) -> None:
        self.text = text
        self.fails = fails
        self.calls = 0

    async def chat_completion(self, messages, **_kwargs):  # noqa: ANN001
        self.calls += 1
        if self.calls <= self.fails:
            raise RuntimeError("llm down")
        return LLMResponse(
            content=self.text, model="qwen3:4b-instruct", provider="ollama"
        )


class FallbackPoisoningTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.db = DatabaseConnection(tmp / "test.db")
        self.settings = Settings(
            discord_token="test-token",
            discord_owner_id=1,
            openrouter_api_key="test-key",
            database_path=tmp / "test.db",
            log_file=tmp / "test.log",
        )
        self.users = UserRepository(self.db)
        self.memory = MemoryManager(self.db, self.settings)
        self.emotions = EmotionEngine(self.db, self.settings)
        self.personality = PersonalityEngine(self.settings.prompts_dir)
        self.context_builder = ContextBuilder()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    def _manager(self, llm) -> ConversationManager:
        generator = ResponseGenerator(llm, self.context_builder, self.settings)
        return ConversationManager(
            settings=self.settings,
            user_repo=self.users,
            memory_manager=self.memory,
            emotion_engine=self.emotions,
            personality_engine=self.personality,
            response_generator=generator,
            context_builder=self.context_builder,
        )

    async def _send(self, manager: ConversationManager, text: str):
        return await manager.handle_message(
            user_id=USER_ID,
            username="taha",
            display_name="Taha",
            content=text,
            channel_id=9,
        )

    async def test_failed_turn_is_apology_but_next_turn_gets_fresh_generation(self) -> None:
        flaky = FlakyLLMClient()
        manager = self._manager(flaky)

        first = await self._send(manager, "jaan ye sab bhool gye aap")
        self.assertEqual(
            first.text,
            "I'm sorry, I'm not sure how to respond to that right now.",
        )
        self.assertEqual(manager.get_debug_info()["final_response_source"], "FALLBACK")

        second = await self._send(manager, "ye sab jo mene bheja tha\nand ye bhi")
        self.assertEqual(second.text, "naya prompt, nayi generation")
        self.assertEqual(flaky.calls, 2, "second turn must reach the LLM again")

        debug = manager.get_debug_info()
        self.assertEqual(debug["final_response_source"], "LLM")
        self.assertEqual(debug["provider"], "ollama")
        self.assertNotEqual(second.text, first.text)

    async def test_fresh_generation_when_llm_recovers_is_not_a_canned_repeat(self) -> None:
        flaky = FlakyLLMClient(fails=2)
        manager = self._manager(flaky)

        await self._send(manager, "pehla")
        await self._send(manager, "dusra")
        third = await self._send(manager, "teesra — ab toh LLM wapas aa gaya")
        self.assertEqual(third.text, "naya prompt, nayi generation")
        self.assertEqual(flaky.calls, 3)


if __name__ == "__main__":
    unittest.main()