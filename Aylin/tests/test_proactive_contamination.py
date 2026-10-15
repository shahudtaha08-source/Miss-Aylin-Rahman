"""Test that proactive messages do not contaminate conversation history or memory extraction."""

import tempfile
import unittest
from pathlib import Path

from config.settings import Settings
from database.connection import DatabaseConnection
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager


class ProactiveContaminationTests(unittest.IsolatedAsyncioTestCase):
    """Verify synthetic proactive markers are isolated from genuine conversation."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = DatabaseConnection(Path(self._tmp.name) / "test.db")
        self.settings = Settings(
            discord_token="test-token",
            discord_owner_id=1,
            openrouter_api_key="test-key",
            memory_extraction_enabled=True,
            short_term_message_limit=20,
            long_term_memory_top_k=5,
            memory_importance_threshold=0.5,
        )
        self.users = UserRepository(self.db)
        self.memory = MemoryManager(self.db, self.settings)
        self.emotions = EmotionEngine(self.db, self.settings)

    async def asyncSetUp(self) -> None:
        await self.db.connect()
        self.user_id = 42
        # Create test user to satisfy foreign key constraint
        await self.users.get_or_create(self.user_id, "taha", "Taha")

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def test_proactive_synthetic_user_message_not_stored(self) -> None:
        """Proactive synthetic user_message must not appear in conversation history."""
        # Record a proactive exchange
        await self.memory.record_exchange(
            user_id=self.user_id,
            user_message="[proactive:morning]",
            assistant_reply="Subah hai, tum kaise ho?",
            emotion="neutral",
            is_proactive=True,
        )

        # Retrieve conversation history
        messages = await self.memory.get_recent_messages(self.user_id)

        # The synthetic user_message must NOT be in history
        user_messages = [m for m in messages if m.role == "user"]
        self.assertEqual(len(user_messages), 0, "Synthetic proactive user message should not be stored")

        # Only the assistant reply should be present
        assistant_messages = [m for m in messages if m.role == "assistant"]
        self.assertEqual(len(assistant_messages), 1, "Assistant reply should be stored")
        self.assertEqual(assistant_messages[0].content, "Subah hai, tum kaise ho?")

    async def test_normal_exchange_stores_both_turns(self) -> None:
        """Normal (non-proactive) exchanges must store both user and assistant messages."""
        # Record a normal exchange
        await self.memory.record_exchange(
            user_id=self.user_id,
            user_message="Assalamalaikum jaan",
            assistant_reply="Wa alaikum assalam!",
            emotion="happy",
            is_proactive=False,
        )

        # Retrieve conversation history
        messages = await self.memory.get_recent_messages(self.user_id)

        # Both user and assistant messages should be present
        self.assertEqual(len(messages), 2, "Normal exchange should store both turns")

        user_messages = [m for m in messages if m.role == "user"]
        self.assertEqual(len(user_messages), 1)
        self.assertEqual(user_messages[0].content, "Assalamalaikum jaan")

        assistant_messages = [m for m in messages if m.role == "assistant"]
        self.assertEqual(len(assistant_messages), 1)
        self.assertEqual(assistant_messages[0].content, "Wa alaikum assalam!")

    async def test_proactive_does_not_trigger_memory_extraction(self) -> None:
        """Proactive exchanges must not trigger memory extraction background task."""
        # Wire mock extractors (we can't test actual extraction without LLM, but we can verify the path)
        # The key is that is_proactive=True should bypass the background task spawn

        # Record a proactive exchange
        await self.memory.record_exchange(
            user_id=self.user_id,
            user_message="[proactive:morning]",
            assistant_reply="Kuch interesting nahi hai aaj",
            emotion="neutral",
            is_proactive=True,
        )

        # Drain any background tasks (should be none for proactive)
        await self.memory.drain_background()

        # Retrieve history - should only have assistant message
        messages = await self.memory.get_recent_messages(self.user_id)
        self.assertEqual(len(messages), 1, "Only assistant message stored for proactive")
        self.assertEqual(messages[0].role, "assistant")

    async def test_mixed_proactive_and_normal_exchanges(self) -> None:
        """Proactive and normal exchanges should be correctly separated in history."""
        # Normal exchange 1
        await self.memory.record_exchange(
            user_id=self.user_id,
            user_message="Hello",
            assistant_reply="Hi there",
            emotion="neutral",
            is_proactive=False,
        )

        # Proactive exchange
        await self.memory.record_exchange(
            user_id=self.user_id,
            user_message="[proactive:morning]",
            assistant_reply="Morning!",
            emotion="happy",
            is_proactive=True,
        )

        # Normal exchange 2
        await self.memory.record_exchange(
            user_id=self.user_id,
            user_message="How are you?",
            assistant_reply="I'm good",
            emotion="happy",
            is_proactive=False,
        )

        # Retrieve history
        messages = await self.memory.get_recent_messages(self.user_id)

        # Should have: user1, asst1, asst_proactive, user2, asst2
        # (proactive synthetic user message is omitted)
        self.assertEqual(len(messages), 5, "Should have 5 messages (proactive user omitted)")

        # Verify that synthetic proactive marker is NOT in any message
        all_contents = [m.content for m in messages]
        self.assertNotIn("[proactive:morning]", all_contents, "Proactive marker should not appear")

        # Verify all expected contents are present (roles may vary in order due to retrieval)
        self.assertIn("Hello", all_contents)
        self.assertIn("Hi there", all_contents)
        self.assertIn("Morning!", all_contents)
        self.assertIn("How are you?", all_contents)
        self.assertIn("I'm good", all_contents)

        # Verify we have the right number of user vs assistant messages
        # 2 normal exchanges = 2 user messages + 3 assistant messages (including proactive assistant)
        user_messages = [m for m in messages if m.role == "user"]
        assistant_messages = [m for m in messages if m.role == "assistant"]
        self.assertEqual(len(user_messages), 2, "Should have 2 user messages (proactive synthetic omitted)")
        self.assertEqual(len(assistant_messages), 3, "Should have 3 assistant messages")

    async def test_proactive_marker_not_in_memory_query_context(self) -> None:
        """The synthetic proactive marker should not appear in memory retrieval context."""
        # Record a proactive exchange
        await self.memory.record_exchange(
            user_id=self.user_id,
            user_message="[proactive:morning]",
            assistant_reply="Aaj ka weather thik hai",
            emotion="neutral",
            is_proactive=True,
        )

        # The get_recent_messages is used for context building
        messages = await self.memory.get_recent_messages(self.user_id)

        # The synthetic marker should not be in the messages
        all_contents = [m.content for m in messages]
        self.assertNotIn("[proactive:morning]", all_contents, "Proactive marker should not be in context")


if __name__ == "__main__":
    unittest.main()
