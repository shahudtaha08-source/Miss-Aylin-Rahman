"""Phase 3: natural, meaningful proactive initiation — behaviour tests.

Maps to the 14 required scenarios. Several are also covered by the existing
suite (``test_proactive_decision.py``, ``test_proactive_discord_path.py``,
``test_clear_command.py``, ``tests/voice/*``) and are re-asserted here so the
mapping is explicit:

T1  no genuine reason -> silence (nothing sent, nothing recorded)
T2  unfinished thread -> callback may fire (decision + persisted + generation)
T3  relevant memory  -> revisit may fire (decision) and context is used
T4  irrelevant/absent memory -> callback/revisit never forced
T5  active conversation -> never interrupted
T6  cooldown between proactive messages
T7  daily proactive cap
T8  quiet hours silent
T9  duplicate topic suppressed (across routines, via routine logs)
T10 proactive output never exposes memory systems
T11 proactive output never claims a fabricated physical/real-world activity
T12 normal conversation unchanged (no proactive interference)
T13 /clear behaviour unchanged  (covered by test_clear_command.py + full suite)
T14 voice behaviour unchanged    (covered by tests/voice/* + full suite)
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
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
from scheduler.proactive_decision import (
    ProactiveDecisionEngine,
    ProactiveSignals,
)
from scheduler.proactive_quality import (
    has_human_activity_claim,
    is_duplicate_topic,
    leaks_memory_language,
    topic_overlap,
)

USER_ID = 222
NOW = datetime(2026, 10, 7, 15, 0, 0)


class StubRng:
    def __init__(self, value: float) -> None:
        self._value = value

    def random(self) -> float:
        return self._value


class StubLLMClient:
    """Captures the exact prompt sent to the model and returns a fixed reply."""

    def __init__(self, text: str = "acha natural line hi hai 😄") -> None:
        self.text = text
        self.captured_messages = None

    async def chat_completion(self, messages, **_kwargs):  # noqa: ANN001
        self.captured_messages = messages
        return LLMResponse(content=self.text, model="stub-model")


def make_settings(**overrides) -> Settings:
    base = dict(
        discord_token="test-token",
        discord_owner_id=1,
        openrouter_api_key="test-key",
        proactive_messages_enabled=True,
        proactive_enabled=True,
        proactive_min_cooldown_minutes=90,
        proactive_max_per_day=3,
        proactive_min_idle_minutes=25,
        idle_proactive_minutes=180,
        proactive_task_check_minutes=90,
        proactive_callback_min_minutes=90,
        proactive_quiet_hours_start="00:00",
        proactive_quiet_hours_end="00:00",
        scheduler_timezone="Asia/Karachi",
        initiative_enabled=True,
        dataset_logging_enabled=False,
        memory_extraction_enabled=False,
    )
    base.update(overrides)
    return Settings(**base)


def make_engine(rng_value: float = 1.0, **settings_overrides) -> ProactiveDecisionEngine:
    return ProactiveDecisionEngine(
        make_settings(**settings_overrides),
        rng=StubRng(rng_value),  # type: ignore[arg-type]
    )


def make_signals(**overrides) -> ProactiveSignals:
    base = dict(
        now_utc=NOW,
        enabled=True,
        in_quiet_hours=False,
        last_user_message_at=NOW - timedelta(minutes=300),
        last_proactive_at=None,
        proactive_count_today=0,
        open_task_age_minutes=None,
        has_relevant_memory=False,
        has_unfinished_thread=False,
        social_energy=0.6,
        curiosity=0.6,
        scheduled_reason=None,
    )
    base.update(overrides)
    return ProactiveSignals(**base)


class ProactiveQualityTests(unittest.TestCase):
    def test_topic_overlap_detects_same_subject(self) -> None:
        self.assertTrue(topic_overlap("project ka deadline", "acha project kaisa chal raha"))
        self.assertTrue(is_duplicate_topic("project ka kya hua", ["waise project kaisa chal raha?", "bas chai pi thi"]))

    def test_topic_overlap_ignores_unrelated(self) -> None:
        self.assertFalse(topic_overlap("jazz music sunna", "project ki cheez"))
        self.assertFalse(is_duplicate_topic("kal wali cheez", ["waise project kaisa chal raha?"]))

    def test_empty_candidate_never_blocks(self) -> None:
        self.assertFalse(is_duplicate_topic("", ["kuch bhi tang aayi thi"]))
        self.assertFalse(is_duplicate_topic("   ", ["kuch bhi"]))

    def test_fabricated_physical_activity_is_detected(self) -> None:
        for text in (
            "I just went outside.",
            "I was just going outside and thought of you.",
            "I was eating. soch rahi thi tumhe bata du.",
            "main bahar gayi thi tumhe yaad kiya.",
            "kal market gayi thi, tumhari yaad aayi.",
            "aaj kisi dost se mili thi main.",
            "I just woke up.",
        ):
            self.assertTrue(has_human_activity_claim(text), text)

    def test_benign_proactive_text_is_not_flagged(self) -> None:
        self.assertFalse(has_human_activity_claim("waise tumne woh cheez kiya? maine soch ke likha 😅"))
        self.assertFalse(has_human_activity_claim("acha tumhari woh baat yaad aa rahi thi"))

    def test_memory_machinery_language_is_detected(self) -> None:
        for text in (
            "I remember that you love jazz.",
            "My memory says you were tired.",
            "I recalled something from memory storage.",
            "Main apni memory mein dekhti hoon.",
        ):
            self.assertTrue(leaks_memory_language(text), text)

    def test_natural_past_reference_is_not_flagged(self) -> None:
        self.assertFalse(leaks_memory_language("yaad aayi woh jazz waali baat 😊"))


class DecisionBehaviourTests(unittest.TestCase):
    # ---- T5: active conversation is never interrupted
    def test_active_conversation_never_interrupted(self) -> None:
        engine = make_engine()
        self.assertEqual(
            engine.gate_skip(make_signals(last_user_message_at=NOW - timedelta(minutes=5))),
            "active_conversation",
        )

    # ---- T6: cooldown between proactive messages
    def test_cooldown_blocks_repeat(self) -> None:
        engine = make_engine()
        self.assertEqual(
            engine.gate_skip(make_signals(last_proactive_at=NOW - timedelta(minutes=10))),
            "cooldown",
        )
        self.assertIsNone(
            engine.gate_skip(make_signals(last_proactive_at=NOW - timedelta(minutes=91)))
        )

    # ---- T7: daily cap
    def test_daily_proactive_cap(self) -> None:
        engine = make_engine()
        self.assertEqual(
            engine.gate_skip(make_signals(proactive_count_today=3)), "daily_limit"
        )

    # ---- T8: quiet hours
    def test_quiet_hours_silent(self) -> None:
        engine = make_engine()
        self.assertEqual(
            engine.gate_skip(make_signals(in_quiet_hours=True)), "quiet_hours"
        )

    # ---- T2: unfinished thread can produce a callback
    def test_unfinished_thread_may_produce_callback(self) -> None:
        engine = make_engine()
        intent = engine.pick_reason(
            make_signals(
                has_unfinished_thread=True,
                last_user_message_at=NOW - timedelta(minutes=120),
            )
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.routine_type, "callback")

    def test_fresh_unfinished_thread_waits_before_callback(self) -> None:
        engine = make_engine()
        self.assertIsNone(
            engine.pick_reason(
                make_signals(
                    has_unfinished_thread=True,
                    last_user_message_at=NOW - timedelta(minutes=30),
                )
            )
        )

    def test_callback_precedes_task_check_and_thought(self) -> None:
        engine = make_engine()
        intent = engine.pick_reason(
            make_signals(
                has_unfinished_thread=True,
                open_task_age_minutes=500,
                social_energy=0.9,
                curiosity=0.9,
                last_user_message_at=NOW - timedelta(minutes=120),
            )
        )
        self.assertEqual(intent.routine_type, "callback")

    # ---- T3/T4: relevant memory gates revisit
    def test_revisit_requires_relevant_memory(self) -> None:
        engine = make_engine(rng_value=0.0)
        self.assertEqual(
            engine.pick_reason(make_signals(has_relevant_memory=True)).routine_type,
            "revisit",
        )

    def test_irrelevant_memory_never_forces_callback_or_revisit(self) -> None:
        engine = make_engine()
        intent = engine.pick_reason(
            make_signals(
                has_relevant_memory=False,
                has_unfinished_thread=False,
                social_energy=0.9,
                curiosity=0.9,
                last_user_message_at=NOW - timedelta(minutes=500),
            )
        )
        self.assertIsNotNone(intent)
        self.assertNotIn(intent.routine_type, ("callback", "revisit"))
        self.assertEqual(intent.routine_type, "idle")


class PersistedCallbackTests(unittest.IsolatedAsyncioTestCase):
    """decide() must derive the unfinished-thread signal from persisted history."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = DatabaseConnection(Path(self._tmp.name) / "test.db")
        self.settings = make_settings()
        self.users = UserRepository(self.db)
        self.memory = MemoryManager(self.db, self.settings)
        self.emotions = EmotionEngine(self.db, self.settings)
        self.engine = ProactiveDecisionEngine(
            self.settings,
            rng=StubRng(1.0),  # type: ignore[arg-type]
            users=self.users,
            memory=self.memory,
            emotions=self.emotions,
        )

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def _seed(self, idle_minutes: int) -> None:
        await self.users.get_or_create(USER_ID, "taha", "Taha")
        await self.db.execute(
            "UPDATE users SET last_interaction_at = datetime('now', ?) WHERE user_id = ?",
            (f"-{idle_minutes} minutes", USER_ID),
        )

    async def test_persisted_unfinished_thread_becomes_callback(self) -> None:
        await self._seed(idle_minutes=120)
        await self.memory.record_exchange(
            USER_ID, "kal tujhe ek interesting cheez batani hai", "acha pakka bata dena", emotion="neutral"
        )
        intent = await self.engine.decide(USER_ID)
        self.assertIsNotNone(intent)
        self.assertEqual(intent.routine_type, "callback")

    async def test_finished_thread_does_not_callback(self) -> None:
        await self._seed(idle_minutes=300)
        await self.memory.record_exchange(
            USER_ID, "waise Shahud Cloud ka kya hua?", "bas chalta hua hai", emotion="neutral"
        )
        intent = await self.engine.decide(USER_ID)
        self.assertIsNotNone(intent)
        self.assertEqual(intent.routine_type, "idle")


class GenerationLayerTests(unittest.IsolatedAsyncioTestCase):
    """Generation stage: meaningfulness, silence, duplicates, safety guards."""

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
        generator = ResponseGenerator(self.llm, self.context_builder, self.settings)  # type: ignore[arg-type]
        self.manager = ConversationManager(
            settings=self.settings,
            user_repo=self.users,
            memory_manager=self.memory,
            emotion_engine=self.emotions,
            personality_engine=self.personality,
            response_generator=generator,
            context_builder=self.context_builder,
            initiative_engine=InitiativeEngine(),
            initiative_repo=self.initiative_repo,
        )

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def _seed_user(self) -> None:
        await self.users.get_or_create(USER_ID, "taha", "Taha")

    async def _seed_conversation(self, user_msg: str, asst_msg: str) -> None:
        await self.memory.record_exchange(
            USER_ID, user_msg, asst_msg, emotion="neutral"
        )

    def _system_prompt(self) -> str:
        assert self.llm.captured_messages is not None
        return self.llm.captured_messages[0].content

    # ---- T1: no meaningful reason -> silence, nothing recorded
    async def test_no_meaningful_reason_stays_silent_and_unrecorded(self) -> None:
        await self._seed_user()
        self.llm.text = ""
        response = await self.manager.generate_proactive_message(USER_ID, "idle")
        self.assertIsNone(response)
        self.assertEqual(await self.memory.proactive_count_today(USER_ID), 0)
        profile = await self.users.get(USER_ID)
        self.assertIsNone(profile.last_proactive_at)

    # ---- T2: callback uses the open thread
    async def test_callback_uses_the_open_thread(self) -> None:
        await self._seed_user()
        await self._seed_conversation(
            "kal tujhe ek interesting cheez batani hai", "acha aaj bata dena pakka"
        )
        self.llm.text = "acha woh interesting cheez bata na? 👀"
        response = await self.manager.generate_proactive_message(USER_ID, "callback")
        self.assertIsNotNone(response)
        # The open-thread signal survives (so the callback can follow up)...
        self.assertIn(
            "He hinted earlier there is something he wants to tell you",
            self._system_prompt(),
        )
        # ...but the user's raw wording is never re-embedded in the system
        # prompt (it caused role-confusion / activity mirroring).
        self.assertNotIn(
            "kal tujhe ek interesting cheez batani hai", self._system_prompt()
        )
        self.assertEqual(await self.memory.proactive_count_today(USER_ID), 1)

    # ---- T3: relevant memory is used naturally, never exposed
    async def test_relevant_memory_is_used_without_exposure(self) -> None:
        await self._seed_user()
        await self._seed_conversation(
            "waise Shahud Cloud project me kya ho raha hai?", "bas chalta hua hai"
        )
        await self.memory.long_term.store(
            USER_ID, "Taha Shahud Cloud naam se ek AI project bana raha hai", category="project", importance=0.9
        )
        self.llm.text = "waise Shahud Cloud ka kya hua?"
        response = await self.manager.generate_proactive_message(USER_ID, "revisit")
        self.assertIsNotNone(response)
        system_prompt = self._system_prompt()
        self.assertIn("## Relevant Memories", system_prompt)
        self.assertIn("without announcing 'I remember'", system_prompt)

    # ---- T4: no relevant memory -> nothing to revisit
    async def test_no_relevant_memory_means_no_revisit_context(self) -> None:
        await self._seed_user()
        self.llm.text = "acha bas yaadon se natural baat hai"
        response = await self.manager.generate_proactive_message(USER_ID, "revisit")
        self.assertIsNotNone(response)
        self.assertNotIn("## Relevant Memories", self._system_prompt())

    # ---- T9: duplicate topic suppressed across routines via routine log
    async def test_duplicate_topic_is_suppressed_across_routines(self) -> None:
        await self._seed_user()
        await self._seed_conversation(
            "bas project ka deadline hai aaj", "dekh lenge yaar"
        )
        await self.memory.log_routine(
            USER_ID, "revisit", "acha project kaisa chal raha hai?"
        )
        self.llm.text = "bas project ki deadline yaad aa rahi hai 😅"
        response = await self.manager.generate_proactive_message(USER_ID, "idle")
        self.assertIsNone(response)
        self.assertEqual(await self.memory.proactive_count_today(USER_ID), 1)

    # ---- T10: no memory exposure in proactive output
    async def test_memory_machinery_never_leaks_into_proactive(self) -> None:
        await self._seed_user()
        self.llm.text = "I remember you told me once. acha kya scene hai?"
        response = await self.manager.generate_proactive_message(USER_ID, "idle")
        self.assertIsNone(response)
        self.assertIn("Never mention memory systems", self._system_prompt())

    # ---- T11: no fabricated physical activity in proactive output
    async def test_fabricated_activity_never_justifies_speaking(self) -> None:
        await self._seed_user()
        self.llm.text = "I was just going outside and thought about you. kya kar rahe ho?"
        response = await self.manager.generate_proactive_message(USER_ID, "idle")
        self.assertIsNone(response)
        self.assertIn(
            "Never justify speaking with a fresh physical activity", self._system_prompt()
        )

    # ---- T12: normal conversation is untouched by proactive guards
    async def test_normal_conversation_is_unchanged(self) -> None:
        await self._seed_user()
        self.llm.text = "acha ekdum halka hua, warna kaafi bhari tha"
        response = await self.manager.handle_message(
            user_id=USER_ID,
            username="taha",
            display_name="Taha",
            content="waise project aaj toh halka hua na?",
            channel_id=7,
        )
        self.assertIsNotNone(response)
        self.assertFalse(response.is_proactive)
        self.assertIn("halka", response.text)
        self.assertNotIn("[proactive:", response.text)


if __name__ == "__main__":
    unittest.main()