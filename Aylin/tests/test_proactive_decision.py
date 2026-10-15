"""Proactive decision gates: when Aylin may and may not start a conversation."""

from __future__ import annotations

import random
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from config.settings import Settings
from database.connection import DatabaseConnection
from database.repositories.initiative_repo import InitiativeRepository
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager
from scheduler.proactive_decision import (
    ProactiveDecisionEngine,
    ProactiveIntent,
    ProactiveSignals,
)

NOW = datetime(2026, 10, 7, 15, 0, 0)


class StubRng:
    """Always returns a fixed value so probability branches are deterministic."""

    def __init__(self, value: float) -> None:
        self._value = value

    def random(self) -> float:
        return self._value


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
        proactive_quiet_hours_start="00:00",
        proactive_quiet_hours_end="00:00",
        scheduler_timezone="Asia/Karachi",
        initiative_enabled=True,
    )
    base.update(overrides)
    return Settings(**base)


def make_engine(settings: Settings | None = None, rng_value: float = 1.0) -> ProactiveDecisionEngine:
    return ProactiveDecisionEngine(settings or make_settings(), rng=StubRng(rng_value))  # type: ignore[arg-type]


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
        social_energy=0.6,
        curiosity=0.6,
        scheduled_reason=None,
    )
    base.update(overrides)
    return ProactiveSignals(**base)


class GateTests(unittest.TestCase):
    def test_disabled_master_switch(self) -> None:
        engine = make_engine(make_settings(proactive_enabled=False))
        self.assertEqual(engine.gate_skip(make_signals()), "disabled")

    def test_disabled_legacy_switch(self) -> None:
        engine = make_engine(make_settings(proactive_messages_enabled=False))
        self.assertEqual(engine.gate_skip(make_signals()), "disabled")

    def test_quiet_hours(self) -> None:
        engine = make_engine()
        self.assertEqual(
            engine.gate_skip(make_signals(in_quiet_hours=True)), "quiet_hours"
        )

    def test_cooldown_after_recent_proactive(self) -> None:
        engine = make_engine()
        signals = make_signals(last_proactive_at=NOW - timedelta(minutes=10))
        self.assertEqual(engine.gate_skip(signals), "cooldown")

    def test_cooldown_elapsed(self) -> None:
        engine = make_engine()
        signals = make_signals(last_proactive_at=NOW - timedelta(minutes=91))
        self.assertIsNone(engine.gate_skip(signals))

    def test_daily_limit(self) -> None:
        engine = make_engine()
        self.assertEqual(
            engine.gate_skip(make_signals(proactive_count_today=3)), "daily_limit"
        )
        engine_zero = make_engine(make_settings(proactive_max_per_day=0))
        self.assertEqual(engine_zero.gate_skip(make_signals()), "daily_limit")

    def test_active_conversation_blocks_initiation(self) -> None:
        engine = make_engine()
        signals = make_signals(last_user_message_at=NOW - timedelta(minutes=5))
        self.assertEqual(engine.gate_skip(signals), "active_conversation")

    def test_all_gates_pass(self) -> None:
        engine = make_engine()
        self.assertIsNone(engine.gate_skip(make_signals()))


class ReasonTests(unittest.TestCase):
    def test_scheduled_window_wins(self) -> None:
        engine = make_engine()
        intent = engine.pick_reason(make_signals(scheduled_reason="morning"))
        self.assertEqual(intent, ProactiveIntent("morning", "scheduled window"))

    def test_open_task_triggers_check(self) -> None:
        engine = make_engine()
        intent = engine.pick_reason(make_signals(open_task_age_minutes=120))
        self.assertIsNotNone(intent)
        self.assertEqual(intent.routine_type, "task_check")

    def test_fresh_task_is_not_checked(self) -> None:
        engine = make_engine()
        intent = engine.pick_reason(make_signals(open_task_age_minutes=30))
        self.assertEqual(intent, ProactiveIntent("idle", "long idle"))

    def test_no_reason_stays_silent(self) -> None:
        engine = make_engine()
        signals = make_signals(last_user_message_at=NOW - timedelta(minutes=60))
        self.assertIsNone(engine.pick_reason(signals))

    def test_long_idle_reaches_out(self) -> None:
        engine = make_engine()
        intent = engine.pick_reason(make_signals())
        self.assertEqual(intent.routine_type, "idle")

    def test_revisit_needs_a_relevant_memory(self) -> None:
        engine = make_engine(rng_value=0.0)
        # No memory + too little idle time → nothing to say.
        self.assertIsNone(
            engine.pick_reason(
                make_signals(
                    has_relevant_memory=False,
                    last_user_message_at=NOW - timedelta(minutes=30),
                )
            )
        )
        intent = engine.pick_reason(
            make_signals(has_relevant_memory=True, last_user_message_at=NOW - timedelta(minutes=90))
        )
        self.assertEqual(intent.routine_type, "revisit")

    def test_spontaneous_thought_needs_energy_and_time(self) -> None:
        engine = make_engine(rng_value=0.0)
        # Right energy, but not idle long enough.
        self.assertIsNone(
            engine.pick_reason(
                make_signals(
                    social_energy=0.8,
                    curiosity=0.9,
                    last_user_message_at=NOW - timedelta(minutes=60),
                )
            )
        )
        intent = engine.pick_reason(
            make_signals(
                social_energy=0.8,
                curiosity=0.9,
                last_user_message_at=NOW - timedelta(minutes=150),
            )
        )
        self.assertEqual(intent.routine_type, "thought")

    def test_low_energy_never_spawns_thoughts(self) -> None:
        engine = make_engine(rng_value=0.0)
        intent = engine.pick_reason(
            make_signals(
                social_energy=0.3,
                curiosity=0.9,
                last_user_message_at=NOW - timedelta(minutes=500),
            )
        )
        self.assertEqual(intent.routine_type, "idle")

    def test_rng_can_veto_revisit_and_thought(self) -> None:
        engine = make_engine(rng_value=1.0)
        intent = engine.pick_reason(
            make_signals(
                has_relevant_memory=True,
                social_energy=0.9,
                curiosity=0.9,
                last_user_message_at=NOW - timedelta(minutes=500),
            )
        )
        self.assertEqual(intent.routine_type, "idle")


class EvaluateTests(unittest.TestCase):
    def test_gate_failure_beats_reason(self) -> None:
        engine = make_engine()
        signals = make_signals(scheduled_reason="morning", in_quiet_hours=True)
        self.assertIsNone(engine.evaluate(signals))

    def test_full_pass_returns_intent(self) -> None:
        engine = make_engine()
        intent = engine.evaluate(make_signals(scheduled_reason="evening"))
        self.assertIsNotNone(intent)
        self.assertEqual(intent.routine_type, "evening")


class PersistedStateTests(unittest.IsolatedAsyncioTestCase):
    """decide() must read real, persisted state (restart-safe anti-spam)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = DatabaseConnection(Path(self._tmp.name) / "test.db")
        self.settings = make_settings()
        self.users = UserRepository(self.db)
        self.memory = MemoryManager(self.db, self.settings)
        self.emotions = EmotionEngine(self.db, self.settings)
        self.initiative = InitiativeRepository(self.db)
        self.engine = ProactiveDecisionEngine(
            self.settings,
            rng=StubRng(1.0),
            users=self.users,
            memory=self.memory,
            emotions=self.emotions,
            initiative=self.initiative,
        )

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def _seed_user(self, idle_minutes: int) -> None:
        await self.users.get_or_create(42, "taha", "Taha")
        await self.db.execute(
            "UPDATE users SET last_interaction_at = datetime('now', ?) WHERE user_id = ?",
            (f"-{idle_minutes} minutes", 42),
        )

    async def test_long_idle_produces_intent(self) -> None:
        await self._seed_user(idle_minutes=300)
        intent = await self.engine.decide(42)
        self.assertIsNotNone(intent)
        self.assertEqual(intent.routine_type, "idle")

    async def test_recent_proactive_is_blocked_by_persisted_timestamp(self) -> None:
        await self._seed_user(idle_minutes=300)
        await self.users.record_proactive(42)
        self.assertIsNone(await self.engine.decide(42))

    async def test_active_conversation_is_blocked(self) -> None:
        await self.users.get_or_create(42, "taha", "Taha")
        await self.users.record_interaction(42)
        self.assertIsNone(await self.engine.decide(42))

    async def test_daily_cap_from_routine_log(self) -> None:
        await self._seed_user(idle_minutes=300)
        for _ in range(3):
            await self.memory.log_routine(42, "idle", "hi")
        self.assertIsNone(await self.engine.decide(42))

    async def test_open_task_old_enough_becomes_task_check(self) -> None:
        await self._seed_user(idle_minutes=60)
        await self.initiative.add_task(42, "gym jana hai")
        await self.db.execute(
            "UPDATE pending_tasks SET created_at = datetime('now', '-180 minutes')"
        )
        intent = await self.engine.decide(42)
        self.assertIsNotNone(intent)
        self.assertEqual(intent.routine_type, "task_check")

    async def test_scheduled_reason_survives_persisted_gates(self) -> None:
        await self._seed_user(idle_minutes=300)
        await self.memory.log_routine(42, "morning", "hi")
        await self.users.record_proactive(42)
        # Scheduled window still cannot bypass cooldown/daily cap.
        self.assertIsNone(await self.engine.decide(42, scheduled_reason="morning"))


if __name__ == "__main__":
    unittest.main()
