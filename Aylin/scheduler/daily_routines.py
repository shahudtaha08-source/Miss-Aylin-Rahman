"""Daily routine scheduler for proactive conversations."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional

from config.settings import Settings
from database.repositories.user_repo import UserRepository
from scheduler.proactive_decision import ProactiveDecisionEngine
from scheduler.proactive_messenger import ProactiveMessenger
from utils.time_utils import get_local_now, is_quiet_hours

logger = logging.getLogger("aylin.scheduler")


class DailyRoutineScheduler:
    """Background scheduler for Aylin-initiated messages.

    When a :class:`ProactiveDecisionEngine` is wired in, every message goes
    through the gate/reason pipeline (cooldown, daily cap, quiet hours, idle,
    task age, spontaneous reasons). Without it, the legacy hour/idle rules run
    unchanged.
    """

    CHECK_INTERVAL_SECONDS = 60

    def __init__(
        self,
        settings: Settings,
        proactive_messenger: ProactiveMessenger,
        user_repo: UserRepository,
        owner_id: int,
        decision_engine: Optional[ProactiveDecisionEngine] = None,
    ) -> None:
        self._settings = settings
        self._messenger = proactive_messenger
        self._users = user_repo
        self._owner_id = owner_id
        self._decision = decision_engine
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._last_morning_date: Optional[str] = None
        self._last_evening_date: Optional[str] = None

    def start(self) -> None:
        if not self._settings.proactive_messages_enabled:
            logger.info("Proactive messages disabled")
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("Daily routine scheduler started")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Daily routine scheduler stopped")

    async def _run_loop(self) -> None:
        while self._running:
            try:
                await self._tick()
            except Exception:
                logger.exception("Scheduler tick failed")
            await asyncio.sleep(self.CHECK_INTERVAL_SECONDS)

    async def _tick(self) -> None:
        quiet_start, quiet_end = self._settings.quiet_hours_window()
        if is_quiet_hours(self._settings.scheduler_timezone, quiet_start, quiet_end):
            return

        now = get_local_now(self._settings.scheduler_timezone)
        today = now.date().isoformat()

        scheduled_reason: Optional[str] = None
        if (
            now.hour == self._settings.morning_greeting_hour
            and self._last_morning_date != today
        ):
            scheduled_reason = "morning"
        elif (
            now.hour == self._settings.evening_checkin_hour
            and self._last_evening_date != today
        ):
            scheduled_reason = "evening"

        if self._decision is not None:
            await self._tick_with_decision_engine(scheduled_reason, today)
            return

        await self._tick_legacy(now, today, scheduled_reason)

    async def _tick_with_decision_engine(
        self,
        scheduled_reason: Optional[str],
        today: str,
    ) -> None:
        intent = await self._decision.decide(
            self._owner_id, scheduled_reason=scheduled_reason
        )
        if intent is None:
            return

        sent = await self._messenger.send_routine(intent.routine_type)
        if not sent:
            logger.info(
                "Proactive %s (%s) not delivered",
                intent.routine_type,
                intent.reason,
            )
            return

        if intent.routine_type == "morning":
            self._last_morning_date = today
        elif intent.routine_type == "evening":
            self._last_evening_date = today
        logger.info(
            "Proactive message sent: routine=%s reason=%s",
            intent.routine_type,
            intent.reason,
        )

    async def _tick_legacy(
        self,
        now: datetime,
        today: str,
        scheduled_reason: Optional[str],
    ) -> None:
        """Original hour/idle behaviour, kept for direct-construction tests."""
        if scheduled_reason == "morning":
            sent = await self._messenger.send_routine("morning")
            if sent:
                self._last_morning_date = today
                logger.info("Morning greeting sent")

        if scheduled_reason == "evening":
            sent = await self._messenger.send_routine("evening")
            if sent:
                self._last_evening_date = today
                logger.info("Evening check-in sent")

        await self._check_idle_proactive(now)

    async def _check_idle_proactive(self, now: datetime) -> None:
        profile = await self._users.get(self._owner_id)
        if not profile or not profile.last_interaction_at:
            return

        last = profile.last_interaction_at
        if last.tzinfo is None:
            idle_since = now.replace(tzinfo=None) - last
        else:
            idle_since = now - last.replace(tzinfo=now.tzinfo)

        threshold = timedelta(minutes=self._settings.idle_proactive_minutes)
        if idle_since < threshold:
            return

        if profile.last_proactive_at:
            since_proactive = now.replace(tzinfo=None) - profile.last_proactive_at
            if since_proactive < threshold:
                return

        sent = await self._messenger.send_routine("idle")
        if sent:
            logger.info("Idle proactive message sent")
