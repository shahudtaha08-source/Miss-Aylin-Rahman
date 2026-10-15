"""End-to-end proactive path: scheduler -> decision -> Discord channel send."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from config.settings import Settings
from database.connection import DatabaseConnection
from database.repositories.initiative_repo import InitiativeRepository
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager
from scheduler.daily_routines import DailyRoutineScheduler
from scheduler.proactive_decision import ProactiveDecisionEngine, ProactiveSignals
from scheduler.proactive_messenger import ProactiveMessenger
from utils.time_utils import get_local_now

USER_ID = 42


class FakeChannel:
    def __init__(self) -> None:
        self.messages: list[str] = []

    async def send(self, message: str) -> None:
        self.messages.append(message)


class FakeDiscordUser:
    def __init__(self, channel: FakeChannel) -> None:
        self._channel = channel

    async def create_dm(self) -> FakeChannel:
        return self._channel


class FakeBot:
    """Just enough of discord.Client for ProactiveMessenger."""

    def __init__(self, channel: FakeChannel) -> None:
        self._channel = channel

    def get_channel(self, _channel_id):  # noqa: ANN001
        return None

    def get_user(self, user_id: int):  # noqa: ANN001
        return FakeDiscordUser(self._channel) if user_id == USER_ID else None


class StubConversationManager:
    """Stands in for ConversationManager.send_proactive_to_channel.

    It persists exactly what the real path persists (routine log +
    last_proactive_at) so the anti-spam gates behave like production.
    """

    def __init__(self, users: Optional[UserRepository] = None, memory=None) -> None:
        self.calls: list[str] = []
        self._users = users
        self._memory = memory

    async def send_proactive_to_channel(
        self,
        channel,  # noqa: ANN001
        user_id: int,
        routine_type: str,
        typing_simulator,  # noqa: ANN001
    ) -> bool:
        self.calls.append(routine_type)
        await channel.send(f"proactive:{routine_type}")
        if self._users is not None:
            await self._users.record_proactive(user_id)
        if self._memory is not None:
            await self._memory.log_routine(user_id, routine_type, "hi")
        return True


class StubRng:
    def random(self) -> float:
        return 1.0


class StubTypingSimulator:
    async def simulate_typing(self, _channel, _text) -> None:  # noqa: ANN001
        return None


def make_settings(**overrides) -> Settings:
    base = dict(
        discord_token="test-token",
        discord_owner_id=USER_ID,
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


class DiscordRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_messenger_delivers_to_dm_channel(self) -> None:
        channel = FakeChannel()
        conversation = StubConversationManager()
        messenger = ProactiveMessenger(
            conversation_manager=conversation,  # type: ignore[arg-type]
            typing_simulator=StubTypingSimulator(),  # type: ignore[arg-type]
            owner_id=USER_ID,
        )
        messenger.set_bot(FakeBot(channel))  # type: ignore[arg-type]

        sent = await messenger.send_routine("morning")

        self.assertTrue(sent)
        self.assertEqual(conversation.calls, ["morning"])
        self.assertEqual(channel.messages, ["proactive:morning"])

    async def test_no_channel_means_no_send(self) -> None:
        conversation = StubConversationManager()
        messenger = ProactiveMessenger(
            conversation_manager=conversation,  # type: ignore[arg-type]
            typing_simulator=StubTypingSimulator(),  # type: ignore[arg-type]
            owner_id=USER_ID,
        )
        # Bot never set: no DM channel available.
        self.assertFalse(await messenger.send_routine("idle"))
        self.assertEqual(conversation.calls, [])


class SchedulerPathTests(unittest.IsolatedAsyncioTestCase):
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
            rng=StubRng(),  # type: ignore[arg-type]
            users=self.users,
            memory=self.memory,
            emotions=self.emotions,
            initiative=self.initiative,
        )
        self.conversation = StubConversationManager(self.users, self.memory)
        self.channel = FakeChannel()
        self.messenger = ProactiveMessenger(
            conversation_manager=self.conversation,  # type: ignore[arg-type]
            typing_simulator=StubTypingSimulator(),  # type: ignore[arg-type]
            owner_id=USER_ID,
        )
        self.messenger.set_bot(FakeBot(self.channel))  # type: ignore[arg-type]
        self.scheduler = DailyRoutineScheduler(
            settings=self.settings,
            proactive_messenger=self.messenger,
            user_repo=self.users,
            owner_id=USER_ID,
            decision_engine=self.engine,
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

    async def test_scheduled_window_sends_exactly_once_per_day(self) -> None:
        await self._seed(idle_minutes=300)
        self.scheduler._last_morning_date = None
        hour_now = get_local_now(self.settings.scheduler_timezone).hour
        self.settings.morning_greeting_hour = hour_now

        await self.scheduler._tick()
        self.assertEqual(self.channel.messages, ["proactive:morning"])

        # Second tick in the same hour must not repeat the greeting.
        await self.scheduler._tick()
        self.assertEqual(self.channel.messages, ["proactive:morning"])

    async def test_silent_while_user_is_talking(self) -> None:
        await self.users.get_or_create(USER_ID, "taha", "Taha")
        await self.users.record_interaction(USER_ID)
        self.scheduler._last_morning_date = None
        self.settings.morning_greeting_hour = (
            get_local_now(self.settings.scheduler_timezone).hour
        )

        await self.scheduler._tick()
        self.assertEqual(self.channel.messages, [])

    async def test_silent_during_quiet_hours(self) -> None:
        await self._seed(idle_minutes=600)
        now = get_local_now(self.settings.scheduler_timezone)
        start = now - timedelta(minutes=30)
        end = now + timedelta(minutes=30)
        self.settings.proactive_quiet_hours_start = start.strftime("%H:%M")
        self.settings.proactive_quiet_hours_end = end.strftime("%H:%M")
        self.settings.morning_greeting_hour = now.hour

        await self.scheduler._tick()
        self.assertEqual(self.channel.messages, [])

    async def test_idle_reach_out_goes_through_discord(self) -> None:
        await self._seed(idle_minutes=600)
        # Neither scheduled hour matches "now" so only the idle reason can fire.
        hour_now = get_local_now(self.settings.scheduler_timezone).hour
        self.settings.morning_greeting_hour = (hour_now + 1) % 24
        self.settings.evening_checkin_hour = (hour_now + 2) % 24

        await self.scheduler._tick()
        self.assertEqual(self.channel.messages, ["proactive:idle"])

        # The persisted cooldown must block a second message.
        await self.scheduler._tick()
        self.assertEqual(self.channel.messages, ["proactive:idle"])

    async def test_no_intent_means_no_discord_traffic(self) -> None:
        await self._seed(idle_minutes=5)
        hour_now = get_local_now(self.settings.scheduler_timezone).hour
        self.settings.morning_greeting_hour = (hour_now + 1) % 24
        self.settings.evening_checkin_hour = (hour_now + 2) % 24

        await self.scheduler._tick()
        self.assertEqual(self.channel.messages, [])
        self.assertEqual(self.conversation.calls, [])


class QuietHourParsingTests(unittest.TestCase):
    def test_settings_reject_malformed_window(self) -> None:
        with self.assertRaises(Exception):
            make_settings(proactive_quiet_hours_start="quarter to nine")

    def test_settings_reject_out_of_range(self) -> None:
        with self.assertRaises(Exception):
            make_settings(proactive_quiet_hours_end="25:00")

    def test_degenerate_window_never_triggers(self) -> None:
        settings = make_settings(
            proactive_quiet_hours_start="00:00", proactive_quiet_hours_end="00:00"
        )
        start, end = settings.quiet_hours_window()
        self.assertEqual(start, end)


if __name__ == "__main__":
    unittest.main()
