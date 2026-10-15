import unittest
from unittest.mock import MagicMock
from pathlib import Path

from brain.context_builder import ContextBuilder
from database.models import ConversationMessage, UserProfile, LongTermMemory
from emotions.states import EmotionStateData, EmotionType
from personality.engine import PersonalityContext
from personality.traits import PersonalityTraits, SpeechPatterns

class TestConversationContinuity(unittest.TestCase):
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

    def test_priority1_current_user_message_is_last(self):
        """Verify that current user message is placed as the latest user turn."""
        short_term = [
            ConversationMessage(id=1, user_id=12345, role="user", content="Do you like music?"),
            ConversationMessage(id=2, user_id=12345, role="assistant", content="Yeah, I really like music."),
        ]
        user_msg = "My mood was really off yesterday."
        built = self.builder.build_chat_context(
            system_prompt="System Prompt",
            personality_context=self.personality_ctx,
            user_profile=self.user_profile,
            emotion_state=self.emotion_state,
            short_term_messages=short_term,
            relevant_memories=[],
            user_message=user_msg,
        )
        
        # Last message in list must be user_msg
        self.assertEqual(built.messages[-1].role, "user")
        self.assertEqual(built.messages[-1].content, user_msg)
        
        # System prompt should explicitly feature the Current User Message and Previous Assistant Message
        sys_content = built.messages[0].content
        self.assertIn("PRIORITY 1 (Highest): CURRENT USER MESSAGE", sys_content)
        self.assertIn(f"CURRENT USER MESSAGE: \"{user_msg}\"", sys_content)
        self.assertIn("PREVIOUS ASSISTANT MESSAGE: \"Yeah, I really like music.\"", sys_content)

    def test_topic_switch_prioritization(self):
        """Verify topic switch prioritizing sleep statement over music."""
        short_term = [
            ConversationMessage(id=1, user_id=12345, role="user", content="Tell me about music."),
            ConversationMessage(id=2, user_id=12345, role="assistant", content="Music is something I enjoy."),
        ]
        user_msg = "By the way, I didn't sleep well last night."
        built = self.builder.build_chat_context(
            system_prompt="System Prompt",
            personality_context=self.personality_ctx,
            user_profile=self.user_profile,
            emotion_state=self.emotion_state,
            short_term_messages=short_term,
            relevant_memories=[],
            user_message=user_msg,
        )
        
        sys_content = built.messages[0].content
        self.assertIn("TOPIC TRANSITIONS: If the current user message shifts topic", sys_content)
        self.assertIn(f"CURRENT USER MESSAGE: \"{user_msg}\"", sys_content)

    def test_greeting_continuity_instructions(self):
        """Verify greeting rules present in context."""
        short_term = [
            ConversationMessage(id=1, user_id=12345, role="user", content="Hello jaan."),
            ConversationMessage(id=2, user_id=12345, role="assistant", content="Wa alaikum assalam jaan! Hello!"),
        ]
        user_msg = "Bas kuch nahi."
        built = self.builder.build_chat_context(
            system_prompt="System Prompt",
            personality_context=self.personality_ctx,
            user_profile=self.user_profile,
            emotion_state=self.emotion_state,
            short_term_messages=short_term,
            relevant_memories=[],
            user_message=user_msg,
        )
        
        sys_content = built.messages[0].content
        self.assertIn("GREETINGS: If a greeting (e.g. 'Assalam Alaikum', 'Hello') was already exchanged in recent messages, DO NOT greet again.", sys_content)

    def test_answering_question_context(self):
        """Verify assistant question + user answer flow."""
        short_term = [
            ConversationMessage(id=1, user_id=12345, role="assistant", content="Did you eat?"),
        ]
        user_msg = "Yeah, biryani."
        built = self.builder.build_chat_context(
            system_prompt="System Prompt",
            personality_context=self.personality_ctx,
            user_profile=self.user_profile,
            emotion_state=self.emotion_state,
            short_term_messages=short_term,
            relevant_memories=[],
            user_message=user_msg,
        )
        
        sys_content = built.messages[0].content
        self.assertIn("PREVIOUS ASSISTANT MESSAGE: \"Did you eat?\"", sys_content)
        self.assertEqual(built.messages[-1].content, "Yeah, biryani.")

if __name__ == "__main__":
    unittest.main()
