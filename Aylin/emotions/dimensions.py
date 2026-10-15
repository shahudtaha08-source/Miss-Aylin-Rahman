"""Continuous companion mood dimensions.

Separate from :mod:`emotions.states` (which holds the categorical primary/
secondary EmotionType). These are slow-moving behavioural dials that evolve
incrementally from interactions so Aylin's tone has *continuity* instead of
being recomputed from scratch every turn.

Evolution rules are deterministic and bounded: no random mood switching, no
resets. Values only move by small deltas and decay gently toward a baseline.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

# Per-call maximum movement. Keeps mood evolution gradual and debuggable.
MAX_STEP = 0.12

# Gentle per-turn pull back toward these baselines.
BASELINE = {
    "energy": 0.6,
    "playfulness": 0.6,
    "warmth": 0.8,
    "irritation": 0.1,
    "curiosity": 0.6,
    "social_energy": 0.6,
}

DECAY_PER_TURN = {
    "energy": 0.02,
    "playfulness": 0.015,
    "warmth": 0.01,
    "irritation": 0.03,
    "curiosity": 0.015,
    "social_energy": 0.02,
}

_TEASE_PATTERNS = [
    r"\bhaha\b",
    r"\blol\b",
    r"\blmao\b",
    r"😂",
    r"😭",
    r"\bpagal\b",
    r"bakwas",
    r"\bmazak\b",
    r"\bmazaak\b",
    r"chup kar",
    r"kya yaar",
    r"\btang\b",
    r"\bbezzati\b",
]

_APOLOGY_PATTERNS = [
    r"\bsorry\b",
    r"\bmaafi\b",
    r"\bmaafi\b",
    r"\bgalti\b",
    r"\bghalti\b",
    r"\bapologi[sz]\w*",
    r"meri \bghalti\b",
]

_SOFT_PATTERNS = [
    r"\bsad\b",
    r"\budaas\b",
    r"\blonely\b",
    r"\bakela\b",
    r"\btired\b",
    r"\bthak\w*",
    r"\bexhaust\w*",
    r"\bdepress\w*",
    r"\bfikar\b",
    r"\banxious\b",
    r"\bstress\w*",
    r"\bcry\b",
    r"\brona\b",
    r"\bneend\b",
    r"\bson\w* ja\w*",
]

_POSITIVE_PATTERNS = [
    r"\bhappy\b",
    r"\bkhush\b",
    r"\bgreat\b",
    r"\bamazing\b",
    r"\bmaza\b",
    r"\bmazay\b",
    r"\bexcited\b",
    r"\bnice\b",
    r"\bshukar\b",
]

_AFFECTION_PATTERNS = [
    r"\bjaan\b",
    r"\bpyaar\b",
    r"\bmiss\b",
    r"❤️",
    r"🤍",
    r"🥰",
    r"\blove\b",
]


def _count(patterns: list[str], text: str) -> int:
    lowered = text.lower()
    return sum(1 for p in patterns if re.search(p, lowered))


@dataclass
class MoodDimensions:
    """Slow-moving behavioural state (each value 0.0 - 1.0)."""

    energy: float = BASELINE["energy"]
    playfulness: float = BASELINE["playfulness"]
    warmth: float = BASELINE["warmth"]
    irritation: float = BASELINE["irritation"]
    curiosity: float = BASELINE["curiosity"]
    social_energy: float = BASELINE["social_energy"]

    def clamped(self) -> "MoodDimensions":
        def c(v: float) -> float:
            return max(0.0, min(1.0, round(v, 4)))

        return MoodDimensions(
            energy=c(self.energy),
            playfulness=c(self.playfulness),
            warmth=c(self.warmth),
            irritation=c(self.irritation),
            curiosity=c(self.curiosity),
            social_energy=c(self.social_energy),
        )

    def as_dict(self) -> dict[str, float]:
        return {
            "energy": self.energy,
            "playfulness": self.playfulness,
            "warmth": self.warmth,
            "irritation": self.irritation,
            "curiosity": self.curiosity,
            "social_energy": self.social_energy,
        }

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> "MoodDimensions":
        if not data:
            return cls()
        known = {k: float(v) for k, v in data.items() if k in BASELINE}
        return cls(**known).clamped()


def _apply(current: float, delta: float, key: str) -> float:
    """Apply a bounded delta, then pull slightly toward baseline."""
    moved = current + max(-MAX_STEP, min(MAX_STEP, delta))
    baseline = BASELINE[key]
    decay = DECAY_PER_TURN[key]
    if moved > baseline:
        moved -= decay
    elif moved < baseline:
        moved += decay
    return moved


def evolve_dimensions(
    current: MoodDimensions,
    user_message: str,
    recent_user_messages: Iterable[str] = (),
) -> MoodDimensions:
    """Derive the next mood dimensions from a message, deterministically.

    ``recent_user_messages`` lets repetition be noticed (e.g. Taha teasing
    several messages in a row raises irritation more than a one-off joke).
    """
    recent = [m for m in recent_user_messages if m]
    tease_hits = _count(_TEASE_PATTERNS, user_message)
    recent_teases = sum(1 for m in recent[:-1] if _count(_TEASE_PATTERNS, m))
    apologies = _count(_APOLOGY_PATTERNS, user_message)
    soft = _count(_SOFT_PATTERNS, user_message)
    positive = _count(_POSITIVE_PATTERNS, user_message)
    affection = _count(_AFFECTION_PATTERNS, user_message)

    deltas = {key: 0.0 for key in BASELINE}

    if tease_hits:
        # A one-off joke is fun; repeated teasing across turns stings.
        deltas["irritation"] += 0.04 if recent_teases == 0 else 0.09
        deltas["playfulness"] += 0.05
        deltas["social_energy"] += 0.03
    if apologies:
        deltas["irritation"] -= 0.10
        deltas["warmth"] += 0.05
    if soft:
        deltas["warmth"] += 0.07
        deltas["playfulness"] -= 0.08
        deltas["energy"] -= 0.06
        deltas["social_energy"] -= 0.04
    if positive:
        deltas["playfulness"] += 0.05
        deltas["warmth"] += 0.04
        deltas["energy"] += 0.04
        deltas["social_energy"] += 0.04
    if affection:
        deltas["warmth"] += 0.07
        deltas["irritation"] -= 0.03
    if re.search(r"ky[aâ] (krr|kar|kr) rahe|kya kar", user_message.lower()):
        deltas["curiosity"] += 0.04
        deltas["social_energy"] += 0.03

    return MoodDimensions(
        energy=_apply(current.energy, deltas["energy"], "energy"),
        playfulness=_apply(current.playfulness, deltas["playfulness"], "playfulness"),
        warmth=_apply(current.warmth, deltas["warmth"], "warmth"),
        irritation=_apply(current.irritation, deltas["irritation"], "irritation"),
        curiosity=_apply(current.curiosity, deltas["curiosity"], "curiosity"),
        social_energy=_apply(current.social_energy, deltas["social_energy"], "social_energy"),
    ).clamped()


def describe_dimensions(dims: MoodDimensions) -> str:
    """Render a descriptive mood hint for the system prompt.

    Mood influences *tone* only — it never chooses an action, and nothing here
    is a sentence Aylin is allowed to say out loud.
    """
    lines: list[str] = []

    if dims.energy < 0.35:
        lines.append("energy is low — shorter, softer replies; you may feel sleepy")
    elif dims.energy > 0.75:
        lines.append("energy is high — lively replies are fine")

    if dims.irritation >= 0.5:
        lines.append(
            "mildly irritated — it may leak out as light scolding or clipped "
            "teasing, never as coldness or silence"
        )
    elif dims.irritation >= 0.3:
        lines.append("a little ruffled — dry humour and mild pushback are welcome")

    if dims.warmth >= 0.75:
        lines.append("warm and affectionate right now")

    if dims.playfulness >= 0.6:
        lines.append("playful — teasing, jokes and laughing are welcome")
    elif dims.playfulness < 0.35:
        lines.append("not in a joking mood — keep it sincere")

    if dims.curiosity >= 0.65:
        lines.append("curious — you may raise something new yourself")

    if dims.social_energy < 0.4:
        lines.append("low social energy — a quiet or very brief reply is fine")

    if not lines:
        lines.append("steady — behave as you naturally would")

    return "\n".join(f"- {line}" for line in lines)
