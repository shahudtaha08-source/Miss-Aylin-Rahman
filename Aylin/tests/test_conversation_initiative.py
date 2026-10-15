"""ConversationManager integration: initiative is used internally, never shown."""

from __future__ import annotations

import random
import tempfile
import unittest
from pathlib import Path

from brain.context_builder import ContextBuilder
from brain.conversation_manager import ConversationManager
from brain.initiative import InitiativeEngine
from brain.llm_client import LLMResponse
from brain.response_generator import ResponseGenerator
from config.settings import Settings
from database.connection import DatabaseConnection
from database.repositories.initiative_repo import InitiativeRepository
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager
from personality.engine import PersonalityEngine

USER_ID = 111

ACTIONS = [
    "RESPOND", "CONTINUE", "ASK", "SHARE", "TEASE", "DISAGREE", "SCOLD",
    "COMFORT", "JOKE", "CHANGE_TOPIC", "REMEMBER_AND_BRING_UP", "GIVE_TASK",
    "CHECK_TASK", "END_NATURALLY",
]


class StubLLMClient:
    """Captures the exact prompt sent to the model and returns a fixed reply."""

    def __init__(self, text: str = "acha bahut funny tha yaar 😂") -> None:
        self.text = text
        self.captured_messages = None

    async def chat_completion(self, messages, **_kwargs):  # noqa: ANN001
        self.captured_messages = messages
        return LLMResponse(content=self.text, model="stub-model")


class BrokenLLMClient:
    async def chat_completion(self, _messages, **_kwargs):  # noqa: ANN001
        raise RuntimeError("llm down")


def make_settings(**overrides) -> Settings:
    base = dict(
        discord_token="test-token",
        discord_owner_id=1,
        openrouter_api_key="test-key",
        proactive_messages_enabled=True,
        proactive_enabled=True,
        initiative_enabled=True,
        dataset_logging_enabled=False,
        memory_extraction_enabled=False,
    )
    base.update(overrides)
    return Settings(**base)


class ConversationInitiativeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.db = DatabaseConnection(tmp / "test.db")
        self.settings = make_settings(
            database_path=tmp / "test.db", log_file=tmp / "test.log"
        )
        self.users = UserRepository(self.db)
        self.memory = MemoryManager(self.db, self.settings)
        self.emotions = EmotionEngine(self.db, self.settings)
        self.personality = PersonalityEngine(self.settings.prompts_dir)
        self.context_builder = ContextBuilder()
        self.initiative_repo = InitiativeRepository(self.db)
        self.llm = StubLLMClient()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    def _manager(
        self,
        llm=None,
        initiative_enabled: bool = True,
        seed: int = 3,
    ) -> ConversationManager:
        generator = ResponseGenerator(
            llm or self.llm,  # type: ignore[arg-type]
            self.context_builder,
            make_settings(initiative_enabled=initiative_enabled),
        )
        return ConversationManager(
            settings=make_settings(initiative_enabled=initiative_enabled),
            user_repo=self.users,
            memory_manager=self.memory,
            emotion_engine=self.emotions,
            personality_engine=self.personality,
            response_generator=generator,
            context_builder=self.context_builder,
            initiative_engine=InitiativeEngine(rng=random.Random(seed)),
            initiative_repo=self.initiative_repo,
        )

    def _system_prompt(self) -> str:
        assert self.llm.captured_messages is not None
        return self.llm.captured_messages[0].content

    async def _send(self, manager: ConversationManager, text: str):
        return await manager.handle_message(
            user_id=USER_ID,
            username="taha",
            display_name="Taha",
            content=text,
            channel_id=7,
        )

    async def test_lean_is_internal_optional_and_rare(self) -> None:
        manager = self._manager()
        texts = [
            "hello assalam alaikum",
            "kuch nahi bas aise hi",
            "waise tumhe music pasand hai?",
            "acha 😂",
            "bhot busy hoon aaj deadline hai",
            "yaar mood off hai thoda",
            "bas aise hi soch rahi thi",
            "acha chalo so jao",
        ]
        actions = []
        for text in texts:
            response = await self._send(manager, text)
            self.assertIsNotNone(response)
            actions.append(response.initiative_action)
            if response.initiative_action is None:
                continue
            # when a lean exists it is internal, optional and never shown
            self.assertIn(response.initiative_action, ACTIONS)
            system_prompt = self._system_prompt()
            self.assertIn("Optional Lean For This Turn", system_prompt)
            self.assertIn("internal", system_prompt)
            self.assertIn("only a nudge", system_prompt)
            self.assertNotIn("Do NOT end with a question", system_prompt)
            self.assertNotIn(response.initiative_action + ":", response.text)
            self.assertEqual(
                manager.get_debug_info()["initiative_action"],
                response.initiative_action,
            )

        # the initiative layer must NOT decide every response
        self.assertGreaterEqual(
            actions.count(None), len(actions) // 2,
            f"lean was injected on every turn: {actions}",
        )
        # ...and it is not dead either: some turn did get one
        self.assertGreaterEqual(
            sum(1 for a in actions if a is not None), 1, actions
        )

    async def test_conversation_state_section_is_descriptive(self) -> None:
        manager = self._manager()
        await self._send(manager, "waise tumhe music pasand hai?")
        await self._send(manager, "haan same, main bhi jazz sun rahi thi")

        system_prompt = self._system_prompt()
        self.assertIn("What Is Happening Right Now", system_prompt)
        start = system_prompt.index("## What Is Happening Right Now")
        end = system_prompt.index("## ", start + 5)
        section = system_prompt[start:end]

        self.assertIn("- Topic:", section)
        self.assertIn("- Tone of his last messages:", section)
        # The user's raw wording must NOT be re-embedded into the system
        # prompt (it caused role-confusion / activity mirroring). The live
        # message is already present as the final user turn.
        self.assertNotIn("Last he said:", section)
        self.assertNotIn('main bhi jazz sun rahi thi', section)
        # descriptive only — never prescriptive
        lowered = section.lower()
        for banned in ("you should", "you must", "respond with", "move:", "action:"):
            self.assertNotIn(banned, lowered)

    async def test_no_forced_follow_up_question_nudge(self) -> None:
        manager = self._manager()
        await self._send(manager, "acha batao na")
        self.assertNotIn("Consider asking", self._system_prompt())

    async def test_internal_labels_never_leak_into_reply(self) -> None:
        llm = StubLLMClient(
            text=(
                "TEASE: bahut funny tha yaar\n"
                "Move: RESPOND\n"
                "acha bahut funny tha yaar 😂"
            )
        )
        manager = self._manager(llm=llm)
        response = await self._send(manager, "haha pagal 😂")

        self.assertNotIn("TEASE", response.text)
        self.assertNotIn("Move:", response.text)
        self.assertNotIn("RESPOND", response.text)
        self.assertIn("bahut funny", response.text)

    async def test_meta_language_is_stripped_from_reply(self) -> None:
        llm = StubLLMClient(
            text="As an AI, I never feel anything.\nacha bahut funny tha yaar 😂"
        )
        manager = self._manager(llm=llm)
        response = await self._send(manager, "haha pagal 😂")

        self.assertNotIn("As an AI", response.text)
        self.assertIn("bahut funny", response.text)

    async def test_actions_are_persisted_for_anti_repeat(self) -> None:
        manager = self._manager(seed=5)
        for message in (
            "hello assalam alaikum",
            "kuch nahi bas aise hi",
            "waise tumhe music pasand hai?",
            "acha 😂",
            "bhot busy hoon aaj",
            "yaar mood off hai thoda",
            "bas aise hi soch rahi thi",
            "acha chalo so jao",
        ):
            await self._send(manager, message)

        actions = await self.initiative_repo.recent_actions(USER_ID)
        # only lean-bearing turns are persisted — normal turns leave no action
        self.assertGreaterEqual(len(actions), 1)
        self.assertLess(len(actions), 8)
        self.assertTrue(all(action in ACTIONS for action in actions))

    async def test_disabled_initiative_skips_decision(self) -> None:
        manager = self._manager(initiative_enabled=False, seed=8)
        response = await self._send(manager, "acha theek hai")

        self.assertIsNone(response.initiative_action)
        self.assertNotIn("Optional Lean For This Turn", self._system_prompt())
        self.assertEqual(await self.initiative_repo.recent_actions(USER_ID), [])

    async def test_llm_failure_falls_back_without_leaking(self) -> None:
        manager = self._manager(llm=BrokenLLMClient())
        response = await self._send(manager, "hello")

        self.assertIsNotNone(response)
        self.assertIn("sorry", response.text.lower())
        self.assertIsNone(response.initiative_action)

    async def test_mood_dimensions_are_persisted_per_user(self) -> None:
        manager = self._manager()
        await self._send(manager, "bhot udaas hoon aaj yaar")
        state = await self.emotions.get_state(USER_ID)
        self.assertIsNotNone(state.dimensions)
        self.assertIsNotNone(await self.emotions.get_dimensions(USER_ID))

    async def test_replies_stay_within_configured_length_cap(self) -> None:
        llm = StubLLMClient(text="Tumhari baat yaad aayi. " * 60)
        manager = self._manager(llm=llm)
        response = await self._send(manager, "acha theek hai")
        self.assertLessEqual(len(response.text), self.settings.max_reply_length)
        self.assertGreater(len(response.text), 200)


if __name__ == "__main__":
    unittest.main()
