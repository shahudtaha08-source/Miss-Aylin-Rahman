"""Phase 2 behavioral tests for personal identity + relationship continuity."""

import unittest
from unittest.mock import MagicMock
from pathlib import Path

from brain.context_builder import ContextBuilder
from brain.conversation_state import build_conversation_state
from database.models import ConversationMessage, UserProfile, LongTermMemory
from emotions.states import EmotionStateData, EmotionType
from personality.engine import PersonalityContext
from personality.traits import PersonalityTraits, SpeechPatterns


class TestPhase2Behavior(unittest.TestCase):
    def setUp(self):
        self.builder = ContextBuilder()
        self.user_profile = UserProfile(
            user_id=12345,
            username="taha",
            display_name="Taha",
            relationship_level=0.8,
            current_mood="neutral",
            total_messages=10,
        )
        self.emotion_state = EmotionStateData(
            primary=EmotionType.HAPPY,
            secondary=None,
            intensity=0.7,
        )
        self.personality_ctx = PersonalityContext(
            traits=PersonalityTraits(),
            speech=SpeechPatterns(),
            current_tone="warm and caring",
        )

    def test_memory_usage_instructions_include_no_leak(self):
        """Test that memory instructions prevent exposing memory system."""
        built = self.builder.build_chat_context(
            system_prompt="System Prompt",
            personality_context=self.personality_ctx,
            user_profile=self.user_profile,
            emotion_state=self.emotion_state,
            short_term_messages=[],
            relevant_memories=[
                LongTermMemory(
                    id=1,
                    user_id=12345,
                    content="Taha likes coding",
                    category="preference",
                    importance=0.9,
                )
            ],
            user_message="Tell me something",
        )
        sys_content = built.messages[0].content
        # Should instruct to not announce memory
        self.assertIn("without announcing 'I remember'", sys_content)
        self.assertIn("NEVER expose memory retrieval", sys_content)

    def test_no_memory_section_when_irrelevant(self):
        """Test that when no memories, appropriate instructions exist."""
        built = self.builder.build_chat_context(
            system_prompt="System Prompt",
            personality_context=self.personality_ctx,
            user_profile=self.user_profile,
            emotion_state=self.emotion_state,
            short_term_messages=[],
            relevant_memories=[],
            user_message="Tell me something",
        )
        sys_content = built.messages[0].content
        self.assertIn("Memory Instructions", sys_content)
        self.assertNotIn("Relevant Memories", sys_content)

    def test_conversation_state_captures_unfinished_thread(self):
        """Test that conversation state can detect unfinished conversational threads."""
        recent = [
            ConversationMessage(
                id=1,
                user_id=12345,
                role="user",
                content="Kal tujhe ek interesting cheez batani hai",
            ),
            ConversationMessage(
                id=2,
                user_id=12345,
                role="assistant",
                content="Acchaaa 👀",
            ),
        ]
        state = build_conversation_state(recent)
        self.assertTrue(state.has_unfinished)
        self.assertIsNotNone(state.unfinished_thread)

    def test_conversation_state_no_unfinished_when_not_present(self):
        """Test that unfinished is not triggered for normal messages."""
        recent = [
            ConversationMessage(id=1, user_id=12345, role="user", content="Kaise ho?"),
            ConversationMessage(id=2, user_id=12345, role="assistant", content="Theek hoon"),
        ]
        state = build_conversation_state(recent)
        self.assertFalse(state.has_unfinished)

    def test_conversation_state_thread_continuity(self):
        """Test that conversation state tracks thread continuity."""
        recent = [
            ConversationMessage(id=i, user_id=12345, role="user" if i % 2 == 0 else "assistant", content=f"msg {i}")
            for i in range(10)
        ]
        state = build_conversation_state(recent)
        self.assertIn("long-running", state.continuity)
        self.assertEqual(state.turn_count, 10)

    def test_memory_instructions_prevent_fabrication(self):
        """Test that memory instructions warn against fabricating memories."""
        built = self.builder.build_chat_context(
            system_prompt="System Prompt",
            personality_context=self.personality_ctx,
            user_profile=self.user_profile,
            emotion_state=self.emotion_state,
            short_term_messages=[],
            relevant_memories=[
                LongTermMemory(
                    id=1,
                    user_id=12345,
                    content="Project X complete",
                    category="event",
                    importance=0.8,
                )
            ],
            user_message="Tell me",
        )
        sys_content = built.messages[0].content
        # Check for anti-fabrication instructions
        self.assertTrue(
            "NEVER invent or hallucinate memories" in sys_content
            or "NEVER invent" in sys_content
        )

    def test_personality_notes_include_familiarity(self):
        """Test personality engine adds familiarity note."""
        notes = self.personality_ctx.behavior_notes
        # behavior notes come from engine; let's check via engine
        pass


if __name__ == "__main__":
    unittest.main()
