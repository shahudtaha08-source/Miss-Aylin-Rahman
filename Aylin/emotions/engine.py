"""Emotion engine - manages Aylin's emotional state over time."""

from __future__ import annotations

import json
import logging
from typing import Optional

from config.settings import Settings
from database.connection import DatabaseConnection
from emotions.dimensions import MoodDimensions, evolve_dimensions
from emotions.states import EmotionStateData, EmotionType
from emotions.transitions import EmotionTransitionRules
from utils.text_processing import detect_emotional_cues
from utils.time_utils import get_local_now

logger = logging.getLogger("aylin.emotions")


class EmotionEngine:
    """Updates and persists emotional state based on stimuli and time."""

    def __init__(self, db: DatabaseConnection, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self._decay_rate = settings.emotion_decay_rate

    async def get_state(self, user_id: int) -> EmotionStateData:
        """Load current emotion state from database."""
        row = await self._db.fetchone(
            "SELECT * FROM emotion_states WHERE user_id = ?",
            (user_id,),
        )
        if row:
            triggers = json.loads(row["triggers"] or "[]")
            secondary = row["secondary_emotion"]
            return EmotionStateData(
                primary=EmotionType(row["primary_emotion"]),
                intensity=row["intensity"],
                secondary=EmotionType(secondary) if secondary else None,
                secondary_intensity=row["secondary_intensity"],
                triggers=triggers,
                dimensions=await self.get_dimensions(user_id),
            )
        default = EmotionStateData(
            primary=EmotionType(self._settings.base_mood),
            intensity=0.5,
            dimensions=await self.get_dimensions(user_id),
        )
        await self.save_state(user_id, default)
        return default

    async def get_dimensions(self, user_id: int) -> MoodDimensions:
        """Load slow-moving behavioural dimensions (defaults if absent)."""
        row = await self._db.fetchone(
            "SELECT * FROM mood_dimensions WHERE user_id = ?",
            (user_id,),
        )
        if not row:
            dims = MoodDimensions()
            await self.save_dimensions(user_id, dims)
            return dims
        return MoodDimensions(
            energy=row["energy"],
            playfulness=row["playfulness"],
            warmth=row["warmth"],
            irritation=row["irritation"],
            curiosity=row["curiosity"],
            social_energy=row["social_energy"],
        )

    async def save_dimensions(self, user_id: int, dims: MoodDimensions) -> None:
        dims = dims.clamped()
        await self._db.execute(
            """
            INSERT INTO mood_dimensions
            (user_id, energy, playfulness, warmth, irritation, curiosity, social_energy, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(user_id) DO UPDATE SET
                energy = excluded.energy,
                playfulness = excluded.playfulness,
                warmth = excluded.warmth,
                irritation = excluded.irritation,
                curiosity = excluded.curiosity,
                social_energy = excluded.social_energy,
                updated_at = datetime('now')
            """,
            (
                user_id,
                dims.energy,
                dims.playfulness,
                dims.warmth,
                dims.irritation,
                dims.curiosity,
                dims.social_energy,
            ),
        )

    async def recent_user_messages(self, user_id: int, limit: int = 6) -> list[str]:
        """Last few user messages — used to notice repetition (e.g. teasing)."""
        rows = await self._db.fetchall(
            """
            SELECT content FROM conversations
            WHERE user_id = ? AND role = 'user'
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        return [row["content"] for row in rows]

    async def save_state(self, user_id: int, state: EmotionStateData) -> None:
        triggers_json = json.dumps(state.triggers[-10:])
        await self._db.execute(
            """
            INSERT INTO emotion_states
            (user_id, primary_emotion, intensity, secondary_emotion, secondary_intensity, triggers, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(user_id) DO UPDATE SET
                primary_emotion = excluded.primary_emotion,
                intensity = excluded.intensity,
                secondary_emotion = excluded.secondary_emotion,
                secondary_intensity = excluded.secondary_intensity,
                triggers = excluded.triggers,
                updated_at = datetime('now')
            """,
            (
                user_id,
                state.primary.value,
                state.intensity,
                state.secondary.value if state.secondary else None,
                state.secondary_intensity,
                triggers_json,
            ),
        )
        if state.dimensions is not None:
            await self.save_dimensions(user_id, state.dimensions)

    async def process_message(
        self,
        user_id: int,
        user_message: str,
        current_state: Optional[EmotionStateData] = None,
    ) -> EmotionStateData:
        """Update emotion based on user message content."""
        state = current_state or await self.get_state(user_id)
        cues = detect_emotional_cues(user_message)

        strongest = max(cues.items(), key=lambda x: x[1])
        if strongest[1] > 0.2:
            emotion_key = strongest[0]
            if emotion_key in EmotionTransitionRules.STIMULUS_MAP:
                new_emotion, stimulus = EmotionTransitionRules.STIMULUS_MAP[emotion_key]
                state.primary = new_emotion
                state.intensity = EmotionTransitionRules.blend_intensity(
                    state.intensity, stimulus
                )
                state.triggers.append(f"user:{emotion_key}")

        # Evolve slow behavioural dimensions with continuity (never a reset).
        prior = await self.recent_user_messages(user_id)
        history = prior + [user_message]
        state.dimensions = evolve_dimensions(
            state.dimensions or await self.get_dimensions(user_id),
            user_message,
            history,
        )

        await self.apply_time_influence(state)
        await self.apply_decay(state)
        await self.save_state(user_id, state)
        return state

    async def apply_time_influence(self, state: EmotionStateData) -> None:
        """Nudge secondary emotion by time of day — primary mood keeps continuity.

        Previously this could overwrite ``primary`` once intensity decayed,
        which made Aylin's mood appear to reset every few turns. Time of day is
        a background flavour only; the primary mood is driven by conversation.
        """
        now = get_local_now(self._settings.scheduler_timezone)
        time_emotion = EmotionTransitionRules.get_time_emotion(now.hour)

        if state.primary != time_emotion and state.intensity < 0.6:
            state.secondary = time_emotion
            state.secondary_intensity = 0.35

    async def apply_decay(self, state: EmotionStateData) -> None:
        """Decay intensity toward baseline."""
        state.intensity = max(0.2, state.intensity - self._decay_rate * 0.1)
        if state.secondary:
            state.secondary_intensity = max(0.0, state.secondary_intensity - self._decay_rate * 0.15)
            if state.secondary_intensity <= 0.05:
                state.secondary = None

    async def set_emotion(
        self,
        user_id: int,
        emotion: EmotionType,
        intensity: float = 0.6,
    ) -> EmotionStateData:
        """Nudge emotion (e.g. for proactive routines) without wiping state.

        Keeps existing triggers and mood dimensions so proactive moments do not
        reset Aylin's emotional continuity.
        """
        existing = await self.get_state(user_id)
        existing.triggers.append(f"routine:{emotion.value}")
        existing.primary = emotion
        existing.intensity = EmotionTransitionRules.blend_intensity(
            existing.intensity, intensity, weight=0.5
        )
        await self.save_state(user_id, existing)
        return existing
