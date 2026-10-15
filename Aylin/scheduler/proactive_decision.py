"""Proactive conversation decision — decides *whether* Aylin initiates at all.

Silence is a valid outcome. Every skip is logged with a reason so behaviour is
debuggable, and every gate uses persisted state (``users.last_proactive_at``,
``daily_routine_logs``) so restarts cannot reset the anti-spam limits.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from config.settings import Settings
from database.repositories.initiative_repo import InitiativeRepository
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager
from utils.time_utils import is_quiet_hours

logger = logging.getLogger("aylin.scheduler.decision")


@dataclass
class ProactiveSignals:
    """Everything the proactive decision looks at."""

    now_utc: datetime
    enabled: bool = True
    in_quiet_hours: bool = False
    last_user_message_at: Optional[datetime] = None
    last_proactive_at: Optional[datetime] = None
    proactive_count_today: int = 0
    open_task_age_minutes: Optional[float] = None
    has_relevant_memory: bool = False
    has_unfinished_thread: bool = False
    social_energy: float = 0.6
    curiosity: float = 0.6
    scheduled_reason: Optional[str] = None

    def minutes_since_user(self) -> float:
        return _age_minutes(self.now_utc, self.last_user_message_at) or 1e9

    def minutes_since_proactive(self) -> Optional[float]:
        return _age_minutes(self.now_utc, self.last_proactive_at)


@dataclass
class ProactiveIntent:
    """A decided reason to speak. ``routine_type`` maps to the prompt table."""

    routine_type: str
    reason: str


def _age_minutes(now_utc: datetime, then: Optional[datetime]) -> Optional[float]:
    if then is None:
        return None
    if then.tzinfo is not None:
        then = then.astimezone(timezone.utc).replace(tzinfo=None)
    return (now_utc - then).total_seconds() / 60.0


class ProactiveDecisionEngine:
    """Gate + reason selection for Aylin-initiated messages."""

    def __init__(
        self,
        settings: Settings,
        rng: Optional[random.Random] = None,
        users: Optional[UserRepository] = None,
        memory: Optional[MemoryManager] = None,
        emotions: Optional[EmotionEngine] = None,
        initiative: Optional[InitiativeRepository] = None,
    ) -> None:
        self._settings = settings
        self._rng = rng or random.Random()
        self._users = users
        self._memory = memory
        self._emotions = emotions
        self._initiative = initiative

    # ---- pure evaluation (unit-testable without any IO) ---------------

    def gate_skip(self, signals: ProactiveSignals) -> Optional[str]:
        """Return a skip reason if Aylin must not initiate right now."""
        if not self._settings.proactive_active or not signals.enabled:
            return "disabled"
        if signals.in_quiet_hours:
            return "quiet_hours"

        since_proactive = signals.minutes_since_proactive()
        cooldown = self._settings.proactive_min_cooldown_minutes
        if since_proactive is not None and since_proactive < cooldown:
            return "cooldown"

        if self._settings.proactive_max_per_day <= 0:
            return "daily_limit"
        if signals.proactive_count_today >= self._settings.proactive_max_per_day:
            return "daily_limit"

        # Never message right after (or while) Taha is talking.
        if signals.minutes_since_user() < self._settings.proactive_min_idle_minutes:
            return "active_conversation"

        return None

    def pick_reason(self, signals: ProactiveSignals) -> Optional[ProactiveIntent]:
        """Choose a real reason to initiate — or stay silent."""
        if signals.scheduled_reason:
            return ProactiveIntent(signals.scheduled_reason, "scheduled window")

        idle = signals.minutes_since_user()

        # Returning to something Taha left open is the most meaningful reason
        # to speak once enough time has passed for the thread to feel natural
        # again (additive, conservative limit — never weaker than idle).
        if (
            signals.has_unfinished_thread
            and idle >= self._settings.proactive_callback_min_minutes
        ):
            return ProactiveIntent("callback", "unfinished thread is old enough to return to")

        if (
            signals.open_task_age_minutes is not None
            and signals.open_task_age_minutes
            >= self._settings.proactive_task_check_minutes
        ):
            return ProactiveIntent("task_check", "open task is old enough to check")

        if (
            signals.has_relevant_memory
            and idle >= 60
            and self._rng.random() < 0.5
        ):
            return ProactiveIntent("revisit", "a relevant memory can be revisited")

        if (
            signals.social_energy >= 0.55
            and signals.curiosity >= 0.6
            and idle >= 120
            and self._rng.random() < 0.3
        ):
            return ProactiveIntent("thought", "spontaneous thought")

        if idle >= self._settings.idle_proactive_minutes:
            return ProactiveIntent("idle", "long idle")

        return None

    def evaluate(self, signals: ProactiveSignals) -> Optional[ProactiveIntent]:
        skip = self.gate_skip(signals)
        if skip:
            logger.debug("Proactive skipped: %s", skip)
            return None
        intent = self.pick_reason(signals)
        if intent is None:
            logger.debug("Proactive skipped: no reason to speak")
        return intent

    # ---- collection ---------------------------------------------------

    async def collect(
        self,
        user_id: int,
        scheduled_reason: Optional[str] = None,
        need_memory_check: bool = True,
    ) -> ProactiveSignals:
        """Gather persisted state for the decision."""
        settings = self._settings
        now_utc = datetime.utcnow()
        quiet_start, quiet_end = settings.quiet_hours_window()

        profile = None
        if self._users is not None:
            profile = await self._users.get(user_id)

        last_user = profile.last_interaction_at if profile else None
        last_proactive = profile.last_proactive_at if profile else None

        count_today = 0
        if self._memory is not None:
            count_today = await self._memory.proactive_count_today(user_id)

        open_task_age: Optional[float] = None
        if self._initiative is not None:
            task = await self._initiative.get_open_task(user_id)
            if task is not None:
                open_task_age = _age_minutes(now_utc, task.created_at) or 0.0

        social_energy, curiosity = 0.6, 0.6
        if self._emotions is not None:
            dims = await self._emotions.get_dimensions(user_id)
            social_energy, curiosity = dims.social_energy, dims.curiosity

        has_relevant_memory = False
        has_unfinished_thread = False
        if need_memory_check and self._memory is not None:
            recent = await self._memory.get_recent_messages(user_id)
            query = next(
                (m.content for m in reversed(recent) if m.role == "user"), ""
            )
            try:
                has_relevant_memory = await self._memory.has_relevant_memories(user_id, query)
            except Exception:
                logger.exception("Relevant-memory probe failed")
            try:
                from brain.conversation_state import build_conversation_state

                has_unfinished_thread = build_conversation_state(recent).has_unfinished
            except Exception:
                logger.exception("Unfinished-thread detection failed")

        return ProactiveSignals(
            now_utc=now_utc,
            enabled=True,
            in_quiet_hours=is_quiet_hours(
                settings.scheduler_timezone, quiet_start, quiet_end
            ),
            last_user_message_at=last_user,
            last_proactive_at=last_proactive,
            proactive_count_today=count_today,
            open_task_age_minutes=open_task_age,
            has_relevant_memory=has_relevant_memory,
            has_unfinished_thread=has_unfinished_thread,
            social_energy=social_energy,
            curiosity=curiosity,
            scheduled_reason=scheduled_reason,
        )

    async def decide(
        self,
        user_id: int,
        scheduled_reason: Optional[str] = None,
    ) -> Optional[ProactiveIntent]:
        """Full pipeline: cheap gates first, expensive context only if needed."""
        # Phase 1: cheap gates (no memory probing).
        signals = await self.collect(
            user_id, scheduled_reason=scheduled_reason, need_memory_check=False
        )
        skip = self.gate_skip(signals)
        if skip:
            logger.info("Proactive skipped (%s)", skip)
            return None

        # Phase 2: only now is it worth looking for a reason requiring memory.
        signals = await self.collect(
            user_id, scheduled_reason=scheduled_reason, need_memory_check=True
        )
        intent = self.pick_reason(signals)
        if intent:
            logger.info(
                "Proactive decided: routine=%s reason=%s (idle=%.0fm, today=%d)",
                intent.routine_type,
                intent.reason,
                signals.minutes_since_user(),
                signals.proactive_count_today,
            )
        else:
            logger.debug("Proactive skipped: no reason to speak")
        return intent
