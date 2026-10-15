"""Conversation state: descriptive snapshot, never instructions or hidden CoT."""

from __future__ import annotations

import unittest

from brain.conversation_state import ConversationState, build_conversation_state
from database.models import ConversationMessage


def msg(role: str, content: str, index: int = 0) -> ConversationMessage:
    return ConversationMessage(id=index, user_id=1, role=role, content=content)


class ConversationStateTests(unittest.TestCase):
    def test_empty_history_is_safe(self) -> None:
        state = build_conversation_state([])
        self.assertIsInstance(state, ConversationState)
        self.assertEqual(state.topic, "general chat")
        self.assertEqual(state.turn_count, 0)
        self.assertIn("What Is Happening Right Now", state.prompt_section())

    def test_topic_comes_from_recent_user_messages(self) -> None:
        history = [
            msg("user", "yaar aaj gym nahi gaya"),
            msg("assistant", "kyun baba?"),
            msg("user", "gym jaake hi weight lose karna hai"),
        ]
        state = build_conversation_state(history, current_user_message="gym plan kya hai")
        self.assertIn("gym", state.topic)
        self.assertIn("gym plan kya hai", state.last_context)

    def test_topic_shift_is_detected(self) -> None:
        history = [
            msg("user", "assignment ki deadline aa rahi hai"),
            msg("assistant", "kitne baje tak?"),
            msg("user", "kal tak hai"),
            msg("assistant", "acha"),
            msg("user", "waise dinner mein kya banaya tha?"),
        ]
        state = build_conversation_state(history, current_user_message="dinner dinner")
        self.assertTrue(state.topic_shift)
        self.assertTrue(state.previous_topic)

    def test_joking_tone_detected(self) -> None:
        state = build_conversation_state([], current_user_message="hahaha pagal 😂")
        self.assertTrue(state.joking)
        self.assertEqual(state.tone, "joking around")

    def test_low_tone_detected(self) -> None:
        state = build_conversation_state([], current_user_message="aaj bohot udaas hoon yaar")
        self.assertEqual(state.tone, "low / opening up")

    def test_winding_down_detected_for_acks(self) -> None:
        history = [
            msg("user", "acha ok"),
            msg("assistant", "hmm theek hai"),
            msg("user", "acha"),
        ]
        state = build_conversation_state(history, current_user_message="acha")
        self.assertTrue(state.winding_down)

    def test_real_sentence_means_not_winding_down(self) -> None:
        history = [
            msg("user", "acha ok"),
            msg("assistant", "hmm theek hai"),
            msg("user", "acha"),
        ]
        state = build_conversation_state(
            history, current_user_message="waise ek cheez puchni thi tumse"
        )
        self.assertFalse(state.winding_down)

    def test_energy_from_message_shape(self) -> None:
        history = [
            msg("user", "acha"),
            msg("user", "ok"),
            msg("user", "hmm"),
        ]
        state = build_conversation_state(history, current_user_message="yes")
        self.assertIn("brief", state.user_energy)

    def test_last_context_is_truncated(self) -> None:
        state = build_conversation_state([], current_user_message="x" * 500)
        self.assertLessEqual(len(state.last_context), 120)

    def test_prompt_section_never_gives_instructions(self) -> None:
        section = ConversationState(
            topic="music, playlist",
            previous_topic="deadline",
            tone="casual",
            user_energy="steady",
            continuity="flowing, a few exchanges in",
            winding_down=True,
            joking=False,
            topic_shift=True,
            last_context="kuch nahi bas aise hi",
        ).prompt_section()
        lowered = section.lower()
        for banned in (
            "you should",
            "you must",
            "you ought",
            "respond with",
            "reply with",
            "say:",
            "move:",
            "action:",
            "instruction:",
        ):
            self.assertNotIn(banned, lowered)
        self.assertIn("entirely up to you", section)
        self.assertIn("context only", section)


if __name__ == "__main__":
    unittest.main()
