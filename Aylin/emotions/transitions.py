"""Emotion transition rules and decay logic."""

from __future__ import annotations

from emotions.states import EmotionType


class EmotionTransitionRules:
    """Defines valid emotion transitions and stimulus mappings."""

    STIMULUS_MAP: dict[str, tuple[EmotionType, float]] = {
        "happy": (EmotionType.HAPPY, 0.6),
        "sad": (EmotionType.WORRIED, 0.5),
        "worried": (EmotionType.WORRIED, 0.65),
        "excited": (EmotionType.EXCITED, 0.7),
        "romantic": (EmotionType.ROMANTIC, 0.4),
        "playful": (EmotionType.PLAYFUL, 0.6),
    }

    TIME_BASED: dict[int, EmotionType] = {
        range(0, 6): EmotionType.SLEEPY,
        range(6, 10): EmotionType.THOUGHTFUL,
        range(10, 18): EmotionType.CURIOUS,
        range(18, 23): EmotionType.THOUGHTFUL,
        range(23, 24): EmotionType.SLEEPY,
    }

    COMPATIBLE_SECONDARY: dict[EmotionType, list[EmotionType]] = {
        EmotionType.HAPPY: [EmotionType.PLAYFUL, EmotionType.EXCITED],
        EmotionType.CURIOUS: [EmotionType.THOUGHTFUL, EmotionType.HAPPY],
        EmotionType.PLAYFUL: [EmotionType.HAPPY, EmotionType.EMBARRASSED],
        EmotionType.WORRIED: [EmotionType.THOUGHTFUL],
        EmotionType.EXCITED: [EmotionType.HAPPY, EmotionType.CURIOUS],
        EmotionType.ROMANTIC: [EmotionType.THOUGHTFUL, EmotionType.EMBARRASSED],
        EmotionType.THOUGHTFUL: [EmotionType.CURIOUS, EmotionType.WORRIED],
        EmotionType.SLEEPY: [EmotionType.THOUGHTFUL],
        EmotionType.EMBARRASSED: [EmotionType.PLAYFUL],
    }

    @classmethod
    def get_time_emotion(cls, hour: int) -> EmotionType:
        for hour_range, emotion in cls.TIME_BASED.items():
            if hour in hour_range:
                return emotion
        return EmotionType.THOUGHTFUL

    @classmethod
    def blend_intensity(cls, current: float, stimulus: float, weight: float = 0.4) -> float:
        return min(1.0, max(0.1, current * (1 - weight) + stimulus * weight))
