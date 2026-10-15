"""Anchor ablation: the production prompt must not contain literal reply
templates that acted as few-shot anchors, and the context must not triple-
repeat the current user message.

Deterministic, no LLM — runs offline.
"""

from __future__ import annotations

import unittest

from brain.context_builder import ContextBuilder
from config.settings import Settings
from database.models import ConversationMessage, UserProfile
from emotions.states import EmotionStateData, EmotionType
from personality.engine import PersonalityContext, PersonalityEngine
from personality.traits import PersonalityTraits, SpeechPatterns

# Literal reply templates that used to sit in the prompt as few-shot anchors.
REMOVED_ANCHORS = (
    "Bas music sun rahi thi",
    "tum batao, tum kya kar rahe ho",
    "idhar-udhar busy thi",
    "kaam mein lagi thi",
    "thodi der se room mein thi",
    "shortcut maara na toh pakad lungi",
    "accha ji, woh kaam complete hua",
    "I am designing local AI architecture and working on embeddings",
)

# The two approved behavioral demonstrations, framed as demonstrations only.
KEPT_DEMONSTRATIONS = ("hello assalamualaikum jaan", "aaj mera mood off hai")


def promoted_personality() -> PersonalityEngine:
    settings = Settings(
        discord_token="test-token",
        discord_owner_id=1,
        openrouter_api_key="test-key",
        database_path=":memory:",
    )
    return PersonalityEngine(settings.prompts_dir)


class AnchorAblationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.prompt = promoted_personality().system_prompt

    def test_removed_reply_anchors_are_absent(self) -> None:
        for anchor in REMOVED_ANCHORS:
            self.assertNotIn(
                anchor, self.prompt, f"literal reply anchor still present: {anchor!r}"
            )

    def test_greeting_and_low_mood_demonstrations_kept_and_framed(self) -> None:
        for demo in KEPT_DEMONSTRATIONS:
            self.assertIn(demo, self.prompt)
        self.assertIn("They are not reusable response templates", self.prompt)

    def test_anchor_phrases_only_mentioned_as_banned_habits(self) -> None:
        # The only allowed reference is the anti-anchor rule (a ban, not a
        # template) — one mention, inside the Anti-Repetition section.
        self.assertEqual(self.prompt.count("Bas thodi der se"), 1)
        ban_line = next(
            line for line in self.prompt.splitlines() if "Bas thodi der se" in line
        )
        self.assertIn("must never be your default opener", ban_line)


class ContextDedupTests(unittest.TestCase):
    def _built(self, user_message: str) -> ContextBuilder:
        personality = promoted_personality()
        profile = UserProfile(user_id=1, username="taha", display_name="Taha")
        history = [
            ConversationMessage(
                id=1, user_id=1, role="user", content=user_message
            )
        ]
        emotion = EmotionStateData(primary=EmotionType.HAPPY)
        personality_ctx = PersonalityContext(
            traits=PersonalityTraits(),
            speech=SpeechPatterns(),
            current_tone="warm, natural, and affectionate",
        )
        return ContextBuilder().build_chat_context(
            system_prompt=personality.system_prompt,
            personality_context=personality_ctx,
            user_profile=profile,
            emotion_state=emotion,
            short_term_messages=history,
            relevant_memories=[],
            user_message=user_message,
            conversation_state=None,
        )

    def test_current_user_message_not_tripled_in_system_context(self) -> None:
        msg = "kya kar rahi ho?"
        built = self._built(msg)
        system_content = built.messages[0].content
        occurrences = system_content.count(msg)
        self.assertLessEqual(
            occurrences, 1, f"current user message appears {occurrences}x in system prompt"
        )

        # The current message is sent exactly once, as the final user message.
        user_msgs = [m for m in built.messages if m.role == "user"]
        self.assertEqual(len(user_msgs), 1)
        self.assertEqual(user_msgs[0].content, msg)

    def test_single_consolidated_anti_repetition_rule(self) -> None:
        built = self._built("acha thoda ajeeb laga aaj")
        system_content = built.messages[0].content
        self.assertIn("## Anti-Repetition (one rule)", system_content)
        self.assertNotIn("Recent Assistant Messages (Strict Anti-Repetition)", system_content)

    def test_required_context_preserved(self) -> None:
        """Memory, conversation state and continuity blocks remain."""
        built = self._built("hello")
        system_content = built.messages[0].content
        self.assertIn("## Turn Directives", system_content)
        self.assertIn("## Anti-Repetition (one rule)", system_content)
        self.assertIn("## User Context", system_content)


if __name__ == "__main__":
    unittest.main()