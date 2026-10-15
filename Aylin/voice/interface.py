"""Abstract voice provider interface for future TTS/STT integration."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class VoiceRequest:
    """Request to synthesize speech."""

    text: str
    voice_id: Optional[str] = None
    speed: float = 1.0
    emotion: Optional[str] = None


@dataclass
class VoiceResponse:
    """Synthesized audio response."""

    audio_path: Path
    duration_seconds: float
    provider: str


class VoiceProvider(ABC):
    """Abstract base for text-to-speech providers."""

    @abstractmethod
    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        """Convert text to speech audio."""

    @abstractmethod
    async def is_available(self) -> bool:
        """Check if voice provider is configured and reachable."""

    @abstractmethod
    async def close(self) -> None:
        """Release provider resources."""
