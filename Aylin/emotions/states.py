"""Emotional state definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from emotions.dimensions import MoodDimensions, describe_dimensions


class EmotionType(str, Enum):
    HAPPY = "happy"
    CURIOUS = "curious"
    PLAYFUL = "playful"
    SLEEPY = "sleepy"
    EXCITED = "excited"
    WORRIED = "worried"
    THOUGHTFUL = "thoughtful"
    ROMANTIC = "romantic"
    EMBARRASSED = "embarrassed"


@dataclass
class EmotionStateData:
    """Current emotional state with intensity."""

    primary: EmotionType
    intensity: float = 0.5
    secondary: Optional[EmotionType] = None
    secondary_intensity: float = 0.0
    triggers: list[str] = field(default_factory=list)
    dimensions: Optional[MoodDimensions] = None

    def to_prompt_section(self) -> str:
        lines = [
            "\n## Aylin's Current Emotional State",
            f"- Primary: {self.primary.value} (intensity: {self.intensity:.2f})",
        ]
        if self.secondary:
            lines.append(
                f"- Secondary: {self.secondary.value} (intensity: {self.secondary_intensity:.2f})"
            )
        if self.triggers:
            lines.append(f"- Recent triggers: {', '.join(self.triggers[-3:])}")
        lines.append(
            "Let this subtly influence tone — don't announce emotions explicitly."
        )
        if self.dimensions is not None:
            lines.append(
                "\n## Behavioural Feel Right Now (internal — demonstrate, never state)"
            )
            lines.append(describe_dimensions(self.dimensions))
            lines.append(
                "- Show these through word choice, pacing and how much you say. "
                "NEVER write sentences like 'my mood is ...' or "
                "'I currently feel ...'."
            )
        return "\n".join(lines)

    def to_mood_label(self) -> str:
        """Map to user-facing mood for database."""
        return self.primary.value
