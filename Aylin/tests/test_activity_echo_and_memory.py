"""Regression tests for the reported activity-mirroring and repetition defects.

1. Aylin must not re-embed the user's raw message in the system prompt, and
   must not claim she ate / prayed / travelled just because the user did.
2. Assistant-generated roleplay statements must not be stored as long-term
   memories, while genuine user-grounded facts still are.
3. Repeated stock closings must not be blindly emitted again, while distinct
   natural replies and single-sentence replies stay intact.

Deterministic and fully offline (no Discord, no Ollama, no OpenRouter).
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from brain.context_builder import ContextBuilder
from brain.conversation_state import build_conversation_state
from brain.response_generator import ResponseGenerator
from config.settings import Settings
from database.models import ConversationMessage
from memory.extractor import MemoryExtractor
from personality.engine import PersonalityEngine


class _Personality:
    def to_prompt_section(self) -> str:
        return "## Persona\nAylin"


class _Emotion:
    def to_prompt_section(self) -> str:
        return "## Mood\ncalm"


class _User:
    display_name = "Taha"
    relationship_level = 0.5
    current_mood = "thoughtful"
    total_messages = 10


def _msg(role: str, content: str) -> ConversationMessage:
    return ConversationMessage(id=0, user_id=1, role=role, content=content)


def _built_context(user_message: str, history: list[ConversationMessage]):
    state = build_conversation_state(
        history, current_user_message=user_message
    )
    return ContextBuilder().build_chat_context(
        system_prompt="SYSTEM PROMPT",
        personality_context=_Personality(),  # type: ignore[arg-type]
        user_profile=_User(),  # type: ignore[arg-type]
        emotion_state=_Emotion(),  # type: ignore[arg-type]
        short_term_messages=history,
        relevant_memories=[],
        user_message=user_message,
        conversation_state=state,
    )


class ActivityEchoRegressionTests(unittest.TestCase):
    def test_user_activity_not_embedded_in_system_prompt(self) -> None:
        user_msg = "main khana kha kar Maghrib ki namaz ko ja raha hoon"
        built = _built_context(user_msg, [_msg("user", user_msg)])
        system_content = built.messages[0].content

        # The user's exact words are never copyable from the system prompt.
        self.assertNotIn(user_msg, system_content)
        self.assertNotIn("Last he said:", system_content)

        # ...and reach the model exactly once, as the final user turn.
        user_msgs = [m for m in built.messages if m.role == "user"]
        self.assertEqual(len(user_msgs), 1)
        self.assertEqual(user_msgs[0].content, user_msg)

    def test_separation_directive_present(self) -> None:
        user_msg = "main khana kha kar Maghrib ki namaz ko ja raha hoon"
        built = _built_context(user_msg, [_msg("user", user_msg)])
        self.assertIn(
            "His actions are his, yours are yours", built.messages[0].content
        )
        self.assertIn(
            "Never claim you ate, rested, prayed, travelled", built.messages[0].content
        )

    def test_unfinished_thread_is_described_not_quoted(self) -> None:
        recent = [
            _msg("user", "kal tujhe ek interesting cheez batani hai"),
            _msg("assistant", "Acchaaa, bata na"),
        ]
        built = _built_context("haan zindagi ke baare mein", recent)
        system_content = built.messages[0].content
        # The signal survives (so proactive follow-up still works)...
        self.assertIn(
            "He hinted earlier there is something he wants to tell you",
            system_content,
        )
        # ...but the user's raw wording does not.
        self.assertNotIn("kal tujhe ek interesting cheez batani hai", system_content)

    def test_persona_activities_still_allowed_and_feminine(self) -> None:
        prompts_dir = Settings(
            discord_token="test-token",
            discord_owner_id=1,
            openrouter_api_key="test-key",
            database_path=":memory:",
        ).prompts_dir
        real_system = PersonalityEngine(prompts_dir).system_prompt
        user_msg = "aaj main gym gaya tha"
        history = [_msg("user", user_msg)]
        state = build_conversation_state(history, current_user_message=user_msg)
        built = ContextBuilder().build_chat_context(
            system_prompt=real_system,
            personality_context=_Personality(),  # type: ignore[arg-type]
            user_profile=_User(),  # type: ignore[arg-type]
            emotion_state=_Emotion(),  # type: ignore[arg-type]
            short_term_messages=history,
            relevant_memories=[],
            user_message=user_msg,
            conversation_state=state,
        )
        system_content = built.messages[0].content
        # The fix separates HIS actions from HER own life; it does not ban her
        # fictional persona or flatten her voice.
        self.assertIn("Fictional Everyday Life", system_content)
        self.assertIn("you can have fictional everyday activities", system_content)
        self.assertIn("main soch rahi thi", system_content)
        self.assertIn("Use feminine grammar for yourself", system_content)


class MemorySeparationTests(unittest.IsolatedAsyncioTestCase):
    def test_roleplay_filter_catches_assistant_subject(self) -> None:
        self.assertTrue(
            MemoryExtractor._looks_like_assistant_roleplay("Aylin loves listening to music")
        )
        self.assertTrue(
            MemoryExtractor._looks_like_assistant_roleplay("Main khana kha chuki thi")
        )
        self.assertTrue(
            MemoryExtractor._looks_like_assistant_roleplay("Mera pasandida brand Nike hai")
        )

    def test_roleplay_filter_keeps_user_grounded_facts(self) -> None:
        self.assertFalse(
            MemoryExtractor._looks_like_assistant_roleplay("Taha eats dinner after Maghrib prayer")
        )
        self.assertFalse(
            MemoryExtractor._looks_like_assistant_roleplay(
                "Taha loves building local AI projects"
            )
        )

    def test_extraction_context_labels_assistant_reply_as_non_factual(self) -> None:
        messages = ContextBuilder().build_extraction_context(
            "prompt",
            "main khana kha kar Maghrib ki namaz ko ja raha hoon",
            "Aylin roleplay reply",
            [],
        )
        user_content = messages[1].content
        self.assertIn("only source of real facts about Taha", user_content)
        self.assertIn("NOT a source of facts", user_content)

    async def test_extract_and_store_skips_assistant_roleplay_memories(self) -> None:
        store = MagicMock()
        store.get_all_active = AsyncMock(return_value=[])
        store.store = AsyncMock(return_value=None)
        generator = MagicMock()
        generator.extract_memories = AsyncMock(
            return_value=[
                {
                    "content": "Taha goes to Maghrib prayer",
                    "category": "event",
                    "importance": 0.8,
                },
                {
                    "content": "Aylin loves to listen to music",
                    "category": "preference",
                    "importance": 0.9,
                },
                {
                    "content": "Main khana kha chuki thi",
                    "category": "fact",
                    "importance": 0.7,
                },
            ]
        )
        extractor = MemoryExtractor(
            store, generator, MagicMock(), importance_threshold=0.5
        )

        stored = await extractor.extract_and_store(
            1,
            "main khana kha kar Maghrib ki namaz ko ja raha hoon",
            "Haan jaan, bilkul.",
            source_message_id=5,
        )

        self.assertEqual(stored, ["Taha goes to Maghrib prayer"])
        self.assertEqual(store.store.await_count, 1)
        stored_content = store.store.await_args.kwargs["content"]
        self.assertEqual(stored_content, "Taha goes to Maghrib prayer")


class RepeatedClosingDedupTests(unittest.TestCase):
    def test_repeated_stock_closing_is_dropped(self) -> None:
        prior = ["Haan jaan. hamesha. 🤍"]
        text = "Main bhi sun rahi thi. Haan jaan. hamesha."
        result = ResponseGenerator._drop_repeated_closing(text, prior)
        self.assertEqual(result, "Main bhi sun rahi thi. Haan jaan.")

    def test_repeat_matches_ignoring_punctuation_emoji(self) -> None:
        prior = ["Haan jaan. hamesha!"]
        text = "Tum bilkul sahi kahe. Haan jaan. hamesha."
        result = ResponseGenerator._drop_repeated_closing(text, prior)
        self.assertNotIn("hamesha", result.lower())

    def test_distinct_natural_closing_is_kept(self) -> None:
        prior = ["Haan jaan. hamesha."]
        text = "Bilkul. Yaad rakhungi jaan. 🥹"
        result = ResponseGenerator._drop_repeated_closing(text, prior)
        self.assertEqual(result, text)

    def test_single_sentence_reply_is_never_emptied(self) -> None:
        prior = ["Haan jaan. hamesha."]
        text = "Hamesha jaan 🥹"
        result = ResponseGenerator._drop_repeated_closing(text, prior)
        self.assertEqual(result, text)

    def test_recent_assistant_texts_extracted_from_built_context(self) -> None:
        history = [
            _msg("user", "assalam alaikum"),
            _msg("assistant", "Haan jaan. hamesha. 🤍"),
            _msg("user", "bolo"),
        ]
        built = _built_context("bolo", history)
        texts = ResponseGenerator._recent_assistant_texts(built)
        self.assertEqual(texts, ["Haan jaan. hamesha. 🤍"])


if __name__ == "__main__":
    unittest.main()