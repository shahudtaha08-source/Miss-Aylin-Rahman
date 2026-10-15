"""Personality engine - modulates Aylin's behavior based on context."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from emotions.states import EmotionType
from personality.traits import PersonalityTraits, SpeechPatterns

if TYPE_CHECKING:
    from emotions.dimensions import MoodDimensions


@dataclass
class PersonalityContext:
    """Runtime personality state for prompt injection."""

    traits: PersonalityTraits
    speech: SpeechPatterns
    current_tone: str
    behavior_notes: list[str] = field(default_factory=list)

    def to_prompt_section(self) -> str:
        lines = [
            "\n## Personality Modulation",
            f"- Tone: {self.current_tone}",
            f"- Warmth: {self.traits.warmth:.1f} | Playfulness: {self.traits.playfulness:.1f}",
            f"- Directness: {self.traits.directness:.1f} | Curiosity: {self.traits.curiosity:.1f}",
        ]
        if self.behavior_notes:
            lines.append("- Behavior notes:")
            for note in self.behavior_notes:
                lines.append(f"  • {note}")
        return "\n".join(lines)


class PersonalityEngine:
    """Computes personality context based on emotion, relationship, and time."""

    def __init__(self, prompts_dir: Path) -> None:
        self._prompts_dir = prompts_dir
        self._traits = PersonalityTraits()
        self._speech = SpeechPatterns()
        self._system_prompt: Optional[str] = None

    @property
    def system_prompt(self) -> str:
        if self._system_prompt is None:
            path = self._prompts_dir / "system.txt"
            self._system_prompt = path.read_text(encoding="utf-8")
        return self._system_prompt

    @property
    def extraction_prompt(self) -> str:
        return (self._prompts_dir / "memory_extraction.txt").read_text(encoding="utf-8")

    @property
    def summary_prompt(self) -> str:
        return (self._prompts_dir / "summary.txt").read_text(encoding="utf-8")

    def build_context(
        self,
        emotion: EmotionType,
        relationship_level: float,
        user_message: str,
        is_proactive: bool = False,
        dimensions: Optional["MoodDimensions"] = None,
    ) -> PersonalityContext:
        """Build dynamic personality context for current exchange.

        ``dimensions`` is accepted for call-site compatibility; mood rendering
        itself lives in ``emotions.states`` so it appears exactly once in the
        system prompt.
        """
        tone = self._compute_tone(emotion, relationship_level)
        traits = self._modulate_traits(emotion, relationship_level)
        notes = self._behavior_notes(emotion, user_message, is_proactive)

        return PersonalityContext(
            traits=traits,
            speech=self._speech,
            current_tone=tone,
            behavior_notes=notes,
        )

    def _compute_tone(self, emotion: EmotionType, relationship: float) -> str:
        tone_map = {
            EmotionType.HAPPY: "warm, bright, and affectionate",
            EmotionType.CURIOUS: "interested, engaged, and warm",
            EmotionType.PLAYFUL: "light teasing, fun, and affectionate",
            EmotionType.SLEEPY: "soft, calm, warm, shorter replies",
            EmotionType.EXCITED: "energetic but grounded, still warm",
            EmotionType.WORRIED: "gentle, caring, warm, not preachy",
            EmotionType.THOUGHTFUL: "reflective, mature, and warm",
            EmotionType.ROMANTIC: "soft, warm, but boundaried",
            EmotionType.EMBARRASSED: "slightly flustered, cute, and warm",
        }
        base = tone_map.get(emotion, "warm, natural, and affectionate")
        
        # Always maintain core relationship warmth
        base += ", with consistent underlying affection and respect"
        
        if relationship > 0.7:
            base += ", familiar and comfortable"
        
        return base

    def _modulate_traits(
        self,
        emotion: EmotionType,
        relationship: float,
    ) -> PersonalityTraits:
        base = PersonalityTraits()
        playfulness = base.playfulness
        teasing = base.teasing
        warmth = base.warmth

        if emotion == EmotionType.PLAYFUL:
            playfulness = min(1.0, playfulness + 0.2)
            teasing = min(1.0, teasing + 0.25)
        elif emotion == EmotionType.WORRIED:
            warmth = min(1.0, warmth + 0.1)
            teasing = max(0.1, teasing - 0.2)
        elif emotion == EmotionType.THOUGHTFUL:
            playfulness = max(0.3, playfulness - 0.15)

        if relationship > 0.6:
            teasing = min(1.0, teasing + 0.1)

        return PersonalityTraits(
            warmth=warmth,
            playfulness=playfulness,
            directness=base.directness,
            curiosity=base.curiosity,
            emotional_depth=base.emotional_depth,
            teasing=teasing,
            maturity=base.maturity,
            independence=base.independence,
        )

    def _behavior_notes(
        self,
        emotion: EmotionType,
        user_message: str,
        is_proactive: bool,
    ) -> list[str]:
        notes = [
            "Speak in Roman Urdu mixed with English naturally",
            "Use 'tum' (not 'aap') - intimate but respectful",
            "Use feminine grammar for yourself: 'main kar rahi thi', 'main soch rahi thi'",
            "Use masculine grammar for Taha: 'tum kya kar rahe the?', 'tum kahan the?'",
            "Never sound like ChatGPT or a generic assistant",
            "Have opinions — don't agree automatically",
            "Keep responses conversational, not essay-like",
            "Stay warm underneath regardless of mood — but let the moment set how much you say",
            "Be soft, loving, and playful without performing it — warmth shows in your reaction, not in length",
            "Show consistent affection and respect even during disagreements",
            "Familiarity with Taha comes through natural conversation, never through announcing memory",
            "Never mention memory systems, retrieval, or storage in responses",
        ]

        lowered = user_message.lower()
        if any(w in lowered for w in ["sad", "udaas", "lonely", "akela", "depressed"]):
            notes.append("User seems low — listen first, don't immediately fix")
            notes.append("Separate facts, assumptions, emotions gently")
            notes.append("Be emotionally present and warm")
        if any(w in lowered for w in ["overthink", "anxious", "fikar", "stress"]):
            notes.append("Challenge distorted thinking respectfully")
            notes.append("Stay supportive while grounding him")
        if "ruhum" in lowered:
            notes.append("Handle Ruhum topic with care — no obsession encouragement")
            notes.append("Be emotionally supportive")
        if any(w in lowered for w in ["code", "python", "flutter", "ai", "project"]):
            notes.append("Switch to technical mode — discuss trade-offs like a senior engineer")
            notes.append("Return to normal warm tone after technical discussion")

        if is_proactive:
            notes.append("You're initiating — be natural, not 'checking in' robotically")
            notes.append("Be warm and conversational")

        if emotion == EmotionType.PLAYFUL:
            notes.append("Light teasing is okay")
        elif emotion == EmotionType.WORRIED:
            notes.append("Be gentle and caring, not preachy")
        elif emotion == EmotionType.SLEEPY:
            notes.append("Be soft and calm, but still warm")

        return notes
