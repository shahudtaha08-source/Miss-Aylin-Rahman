"""Focused regression tests for the three reported reply defects.

1. Complete replies: the system prompt must never re-embed prior assistant
   replies as a truncated, " | "-joined block (the model echoed it as its own
   reply, producing truncated/concatenated/duplicated output).
2. Single send: one incoming message must produce exactly one Discord send.
3. Feminine Roman Urdu/Hinglish: post-processing must not inject masculine
   first-person self-reference.

Deterministic and fully offline (no Discord, no Ollama, no OpenRouter).
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from bot.events import EventHandler
from brain.conversation_manager import ConversationResponse
from brain.context_builder import ContextBuilder
from brain.response_generator import ResponseGenerator
from config.settings import Settings
from emotions.states import EmotionType
from personality.engine import PersonalityEngine


# --------------------------------------------------------------------------- #
# 1. Complete replies — no truncated / " | "-joined echo of prior replies
# --------------------------------------------------------------------------- #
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


def _msg(role: str, content: str) -> SimpleNamespace:
    return SimpleNamespace(role=role, content=content)


class ContextEchoRegressionTests(unittest.TestCase):
    def _build(self, assistant_messages: list[str]):
        long_a = "Haan jaan... hamesha. 🤍 " + ("aur " * 40)
        short_a = "Subah ka waqt hai... jaan. 🌅"
        short_term = [_msg("user", "assalam alaikum jaan meri")]
        for text in assistant_messages:
            short_term.append(_msg("assistant", text))
        short_term.append(_msg("user", "bolo"))

        builder = ContextBuilder()
        return builder.build_chat_context(
            system_prompt="SYSTEM PROMPT",
            personality_context=_Personality(),  # type: ignore[arg-type]
            user_profile=_User(),  # type: ignore[arg-type]
            emotion_state=_Emotion(),  # type: ignore[arg-type]
            short_term_messages=short_term,  # type: ignore[arg-type]
            relevant_memories=[],
            user_message="bolo",
        )

    def test_system_prompt_has_no_pipe_joined_prior_replies(self) -> None:
        built = self._build(["first reply here", "second reply here"])
        system = built.messages[0].content
        self.assertNotIn(" | ", system)
        self.assertNotIn("You recently said", system)

    def test_system_prompt_does_not_embed_truncated_prior_replies(self) -> None:
        long_a = "Haan jaan... hamesha. 🤍 " + ("aur " * 40)
        built = self._build([long_a, "Subah ka waqt hai... jaan. 🌅"])
        system = built.messages[0].content
        # The old block truncated each reply to 60 chars + "...".
        self.assertNotIn(long_a[:60], system)
        self.assertNotIn(long_a[:60] + "...", system)

    def test_prior_replies_remain_available_as_history_turns(self) -> None:
        built = self._build(["first reply here", "second reply here"])
        roles = [m.role for m in built.messages]
        self.assertEqual(roles.count("assistant"), 2)
        self.assertEqual(built.messages[-1].content, "bolo")


# --------------------------------------------------------------------------- #
# 2. Feminine Roman Urdu/Hinglish self-reference
# --------------------------------------------------------------------------- #
class FeminineWordingTests(unittest.TestCase):
    def test_humanize_uses_feminine_self_reference(self) -> None:
        result = ResponseGenerator._humanize("I would like to talk to you")
        self.assertIn("main chahti hoon", result)
        self.assertNotIn("chahta", result)

    def test_plain_expansion_is_feminine(self) -> None:
        self.assertEqual(
            ResponseGenerator._humanize("I would like to"),
            "main chahti hoon",
        )


# --------------------------------------------------------------------------- #
# 3. Single-send invariant for one incoming message
# --------------------------------------------------------------------------- #
class _SentMessage:
    def __init__(self, mid: int) -> None:
        self.id = mid


class _Channel:
    def __init__(self) -> None:
        self.id = 555
        self.sent: list[str] = []

    async def send(self, text: str) -> _SentMessage:
        self.sent.append(text)
        return _SentMessage(len(self.sent))


class _Author:
    def __init__(self, uid: int) -> None:
        self.id = uid
        self.display_name = f"user{uid}"

    def __str__(self) -> str:
        return self.display_name


class _Message:
    def __init__(self, uid: int, content: str, channel: _Channel, *, referenced: bool = False) -> None:
        self.id = 900 + uid
        self.author = _Author(uid)
        self.content = content
        self.channel = channel
        self.reference = object() if referenced else None
        self.attachments: list = []
        self.guild = None

    async def reply(self, text: str, mention_author: bool = False) -> _SentMessage:
        self.channel.sent.append(text)
        return _SentMessage(1000 + len(self.channel.sent))


class _Typing:
    async def simulate_typing(self, channel, text) -> None:  # noqa: ANN001
        return None


class _StaticConversation:
    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    async def handle_message(self, **_kwargs):  # noqa: ANN003
        self.calls += 1
        return ConversationResponse(text=self.text, emotion="neutral")


class _AlwaysRespondHandler(EventHandler):
    def _should_respond(self, message) -> bool:  # noqa: ANN001
        return True


def _handler(conversation: _StaticConversation) -> EventHandler:
    return _AlwaysRespondHandler(
        conversation_manager=conversation,
        typing_simulator=_Typing(),
        owner_id=1,
    )


class SingleSendInvariantTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_message_yields_exactly_one_send(self) -> None:
        conv = _StaticConversation("a complete reply")
        channel = _Channel()
        handler = _handler(conv)
        message = _Message(1, "bolo", channel)

        await handler.on_message(None, message)

        self.assertEqual(conv.calls, 1, "generation must run once")
        self.assertEqual(channel.sent, ["a complete reply"], "sent exactly once")

    async def test_referenced_message_still_sends_once(self) -> None:
        conv = _StaticConversation("a complete reply")
        channel = _Channel()
        handler = _handler(conv)
        message = _Message(1, "bolo", channel, referenced=True)

        await handler.on_message(None, message)

        self.assertEqual(len(channel.sent), 1, "reply path sends exactly once")


# --------------------------------------------------------------------------- #
# 4. Answer-first directive + reduced instruction surface (root cause of
#    long, non-answering replies: no rule forcing a direct brief answer, plus
#    several overlapping prompt blocks that a small model cannot hold).
# --------------------------------------------------------------------------- #
class PromptSurfaceRegressionTests(unittest.TestCase):
    def _system(self, user_message: str = "aapne breakfast kiya?") -> str:
        built = ContextBuilder().build_chat_context(
            system_prompt="SYSTEM PROMPT",
            personality_context=_Personality(),  # type: ignore[arg-type]
            user_profile=_User(),  # type: ignore[arg-type]
            emotion_state=_Emotion(),  # type: ignore[arg-type]
            short_term_messages=[_msg("user", user_message)],
            relevant_memories=[],
            user_message=user_message,
        )
        return built.messages[0].content

    def test_direct_brief_answer_directive_present(self) -> None:
        system = self._system()
        self.assertIn("ANSWER FIRST", system)
        self.assertIn("1-2 line answer", system)

    def test_redundant_overlapping_blocks_removed(self) -> None:
        system = self._system()
        self.assertNotIn("## CONTEXT HIERARCHY & CONVERSATIONAL CONTINUITY", system)
        self.assertNotIn("## Response Requirements", system)
        self.assertNotIn("## CONVERSATIONAL STATE OVERVIEW", system)

    def test_exactly_one_anti_repetition_rule(self) -> None:
        system = self._system()
        self.assertEqual(system.count("## Anti-Repetition (one rule)"), 1)


# --------------------------------------------------------------------------- #
# 5. Affection is decoupled from reply length
# --------------------------------------------------------------------------- #
class AffectionNoteLengthTests(unittest.TestCase):
    def _notes(self) -> str:
        engine = PersonalityEngine(
            Settings(
                discord_token="test-token",
                discord_owner_id=1,
                openrouter_api_key="test-key",
                database_path=":memory:",
            ).prompts_dir
        )
        ctx = engine.build_context(
            emotion=EmotionType.HAPPY,
            relationship_level=0.8,
            user_message="aapne breakfast kiya?",
        )
        return " ".join(ctx.behavior_notes)

    def test_notes_do_not_push_expressive_length(self) -> None:
        notes = self._notes()
        self.assertNotIn("emotionally expressive", notes)

    def test_notes_decouple_warmth_from_length(self) -> None:
        notes = self._notes()
        self.assertIn("let the moment set how much you say", notes)
        self.assertIn("warmth shows in your reaction, not in length", notes)


if __name__ == "__main__":
    unittest.main()
