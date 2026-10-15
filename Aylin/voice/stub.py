"""Stub voice provider for future implementation."""

from __future__ import annotations

import logging
from pathlib import Path

from voice.interface import VoiceProvider, VoiceRequest, VoiceResponse

logger = logging.getLogger("aylin.voice")


class StubVoiceProvider(VoiceProvider):
    """No-op voice provider until TTS is configured."""

    def __init__(self, output_dir: Path | None = None) -> None:
        self._output_dir = output_dir or Path("data/voice")
        self._output_dir.mkdir(parents=True, exist_ok=True)

    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        logger.info("Voice synthesis requested (stub): %s", request.text[:50])
        placeholder = self._output_dir / "stub_output.txt"
        placeholder.write_text(request.text, encoding="utf-8")
        return VoiceResponse(
            audio_path=placeholder,
            duration_seconds=0.0,
            provider="stub",
        )

    async def is_available(self) -> bool:
        return False

    async def close(self) -> None:
        pass
