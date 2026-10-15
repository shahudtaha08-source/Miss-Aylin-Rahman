"""Normal conversation stays model-driven: no forced actions, no bot habits."""

from __future__ import annotations

import unittest
from pathlib import Path

from brain.response_generator import ResponseGenerator

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
SYSTEM_TXT = (PROMPTS_DIR / "system.txt").read_text(encoding="utf-8")


class PromptPhilosophyTests(unittest.TestCase):
    def test_no_hardcoded_length_rule(self) -> None:
        self.assertNotIn("Keep responses SHORT", SYSTEM_TXT)
        self.assertIn("Length follows the moment", SYSTEM_TXT)

    def test_no_action_selection_framing(self) -> None:
        self.assertNotIn("Do not pick the same move", SYSTEM_TXT)
        self.assertIn("nobody is selecting an", SYSTEM_TXT)

    def test_no_performance_and_quiet_check_present(self) -> None:
        self.assertIn("## No Performance", SYSTEM_TXT)
        self.assertIn("## Before Replying", SYSTEM_TXT)
        self.assertIn("never show reasoning", SYSTEM_TXT)

    def test_bot_patterns_framed_as_habit_not_filter(self) -> None:
        self.assertIn("## Bot Patterns", SYSTEM_TXT)
        self.assertIn("break the habit, not to run a word filter", SYSTEM_TXT)

    def test_questions_stay_optional(self) -> None:
        self.assertIn("Questions are optional", SYSTEM_TXT)
        self.assertIn("Don't force a question into every response", SYSTEM_TXT)

    def test_language_defaults_to_tum(self) -> None:
        self.assertIn('Use "tum", never "aap" in normal conversation.', SYSTEM_TXT)


class StrippingTests(unittest.TestCase):
    @staticmethod
    def _process(text: str) -> str:
        settings = type("S", (), {"humanize_replies": False, "max_reply_length": 900})()
        generator = ResponseGenerator.__new__(ResponseGenerator)
        generator._settings = settings  # type: ignore[attr-defined]
        return generator._post_process(text)

    def test_assistant_openers_stripped_at_start(self) -> None:
        cleaned = self._process("I'm sorry to hear that. Bas aise hi tha yaar.")
        self.assertNotIn("I'm sorry to hear that", cleaned)
        self.assertIn("Bas aise hi tha", cleaned)

    def test_service_offer_openers_stripped(self) -> None:
        cleaned = self._process("Would you like me to explain it? Haan bolo.")
        self.assertNotIn("Would you like me to", cleaned)
        self.assertIn("Haan bolo", cleaned)

    def test_same_phrase_mid_sentence_is_left_alone(self) -> None:
        # habit prevention, not keyword censorship
        cleaned = self._process("woh toh that sounds difficult wala scene tha")
        self.assertIn("that sounds difficult", cleaned)

    def test_short_reply_survives_untouched(self) -> None:
        self.assertEqual(self._process("acha."), "acha.")

    def test_no_forced_question_added(self) -> None:
        self.assertNotIn("?", self._process("haan bilkul"))


if __name__ == "__main__":
    unittest.main()
