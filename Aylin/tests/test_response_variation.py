"""Reply length variation, meta-language stripping, safety cap only."""

from __future__ import annotations

import unittest

from brain.response_generator import ResponseGenerator
from config.settings import Settings


def make_settings(**overrides) -> Settings:
    base = dict(
        discord_token="test-token",
        discord_owner_id=1,
        openrouter_api_key="test-key",
        humanize_replies=True,
        max_reply_length=900,
    )
    base.update(overrides)
    return Settings(**base)


def make_generator(**overrides) -> ResponseGenerator:
    return ResponseGenerator(
        llm_client=None,  # type: ignore[arg-type]
        context_builder=None,  # type: ignore[arg-type]
        settings=make_settings(**overrides),
    )


SENTENCE = "Tumhari baat sun ke mujhe lagaa ke aaj ka din thoda interesting tha. "


class LengthTests(unittest.TestCase):
    def test_short_replies_stay_short(self) -> None:
        generator = make_generator()
        for text in ("acha", "hmm theek hai 😂", "nahi yaar, bilkul bhi nahi."):
            processed = generator._post_process(text)
            self.assertEqual(processed, text)
            self.assertLess(len(processed), 200)

    def test_medium_reply_is_not_cut_to_200_chars(self) -> None:
        generator = make_generator()
        text = SENTENCE * 7
        self.assertGreater(len(text), 400)
        self.assertLess(len(text), 900)
        processed = generator._post_process(text)
        self.assertGreater(len(processed), 200, "200-char truncation is back")
        self.assertLessEqual(len(processed), 900)

    def test_long_emotional_reply_allowed_up_to_cap(self) -> None:
        generator = make_generator()
        text = (SENTENCE * 15).strip()
        self.assertGreater(len(text), 900)
        processed = generator._post_process(text)
        self.assertLessEqual(len(processed), 900)
        self.assertGreater(len(processed), 850)

    def test_cap_respects_custom_max_reply_length(self) -> None:
        generator = make_generator(max_reply_length=150)
        processed = generator._post_process((SENTENCE * 4).strip())
        self.assertLessEqual(len(processed), 150)

    def test_trim_lands_on_sentence_boundary(self) -> None:
        generator = make_generator(max_reply_length=200)
        processed = generator._post_process(SENTENCE * 6)
        self.assertLessEqual(len(processed), 200)
        self.assertTrue(processed.endswith("."), processed[-40:])


class MetaLanguageTests(unittest.TestCase):
    def test_ai_self_references_removed(self) -> None:
        generator = make_generator()
        text = "As an AI, I cannot feel emotions. Tum theek ho?"
        processed = generator._post_process(text)
        self.assertNotIn("As an AI", processed)
        self.assertIn("Tum theek ho?", processed)

    def test_internal_state_phrasing_removed(self) -> None:
        generator = make_generator()
        processed = generator._post_process("My mood is curious today, so let's talk.")
        self.assertNotIn("My mood is", processed)

    def test_assistant_phrases_removed(self) -> None:
        generator = make_generator()
        processed = generator._post_process(
            "I'm here to help. Btw, tumne khana khaya?"
        )
        self.assertNotIn("I'm here to help", processed)
        self.assertIn("khana khaya", processed)

    def test_leaked_move_label_line_dropped(self) -> None:
        generator = make_generator()
        processed = generator._post_process(
            "TEASE: bahut funny tha yaar\nMove: RESPOND\nacha theek hai."
        )
        self.assertNotIn("TEASE", processed)
        self.assertNotIn("Move:", processed)
        self.assertNotIn("RESPOND", processed)
        self.assertIn("acha theek hai", processed)

    def test_reasoning_leak_removed(self) -> None:
        generator = make_generator()
        processed = generator._post_process(
            "<think>let me analyse</think>Sahi keh raha hai yaar."
        )
        self.assertNotIn("think", processed)
        self.assertIn("Sahi keh raha hai", processed)

    def test_bot_prefix_removed(self) -> None:
        generator = make_generator()
        processed = generator._post_process("Aylin:acha bahut funny")
        self.assertNotIn("Aylin:", processed)


if __name__ == "__main__":
    unittest.main()
