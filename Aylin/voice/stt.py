"""Speech-to-text provider layer for the voice session.

The provider is deliberately lazy: nothing heavy is imported or loaded until the
first actual transcription, so ``import`` cost stays tiny and a missing
faster-whisper install degrades to ``available() == False`` instead of crashing
the bot at startup.
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Optional

logger = logging.getLogger("aylin.voice.stt")

STT_NONE_TEXT = ""


class SpeechToTextProvider(ABC):
    """Turn finalized speech (16-bit mono PCM) into text, or nothing."""

    @property
    @abstractmethod
    def available(self) -> bool:
        """True if the backend/model can be used right now."""

    @abstractmethod
    async def transcribe(self, pcm: bytes, sample_rate: int) -> Optional[str]:
        """Return the transcript, or None when empty / low confidence / failure."""

    @abstractmethod
    async def close(self) -> None:
        """Release provider resources."""


class FasterWhisperProvider(SpeechToTextProvider):
    """faster-whisper (CTranslate2) transcription. Offline once the model is cached."""

    def __init__(
        self,
        *,
        model_id: str = "Systran/faster-whisper-tiny",
        compute_type: str = "int8",
        device: str = "cpu",
        language: Optional[str] = None,
        initial_prompt: str = "",
        beam_size: int = 5,
    ) -> None:
        self._model_id = model_id
        self._compute_type = compute_type
        self._device = device
        self._language = language
        self._initial_prompt = initial_prompt
        self._beam_size = beam_size
        self._model = None
        self._import_error: Optional[str] = None

    @property
    def available(self) -> bool:
        if self._import_error is not None:
            return False
        if self._model is not None:
            return True
        return self._try_load_model()

    def _try_load_model(self) -> bool:
        """Load the model once. Called from asyncio worker threads only."""
        try:
            if self._model is None:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(
                    self._model_id,
                    device=self._device,
                    compute_type=self._compute_type,
                )
            return True
        except Exception as exc:  # missing package, offline, bad model id...
            self._import_error = (
                f"{type(exc).__name__}: {exc}"
                if not isinstance(exc, ImportError)
                else f"faster-whisper not installed: {exc}"
            )
            logger.warning("[STT_UNAVAILABLE] %s", self._import_error)
            return False

    async def transcribe(self, pcm: bytes, sample_rate: int) -> Optional[str]:
        if not pcm or len(pcm) < sample_rate * 2 // 10:
            return None
        if not self.available:
            logger.info("[STT_SKIPPED] provider not available")
            return None

        answer = await asyncio.to_thread(
            self._transcribe_blocking, pcm, sample_rate
        )
        return answer

    def _transcribe_blocking(self, pcm: bytes, sample_rate: int) -> Optional[str]:
        try:
            if self._model is None:
                return None
            audio = self._pcm_to_float32(pcm, sample_rate)
            segments, info = self._model.transcribe(
                audio,
                language=self._language,
                beam_size=self._beam_size,
                initial_prompt=self._initial_prompt or None,
                vad_filter=True,
            )
            text = "".join(seg.text for seg in segments).strip()
            if not text:
                logger.info("[STT_EMPTY] no speech decoded (audio may be noise)")
                return None
            logger.info(
                "[STT_OK] lang=%s avg_logprob=%.2f text=%r",
                info.language,
                info.avg_logprob,
                text[:120],
            )
            return text
        except Exception as exc:
            logger.exception("[STT_FAILED] %s", exc)
            return None

    @staticmethod
    def _pcm_to_float32(pcm: bytes, sample_rate: int):
        """16-bit mono PCM -> float32 [-1, 1] at whisper's native 16 kHz."""
        import numpy as np

        samples = np.frombuffer(pcm, dtype=np.int16)
        step = max(1, sample_rate // 16000)
        decimated = samples[::step]
        return (decimated.astype(np.float32)) / 32768.0

    async def close(self) -> None:
        self._model = None


class FakeSpeechToTextProvider(SpeechToTextProvider):
    """Deterministic fake for tests: maps a fixed transcript or failure modes."""

    def __init__(
        self,
        transcript: Optional[str] = "sun Aylin ek baat bolun?",
        *,
        available: bool = True,
        raises: Optional[BaseException] = None,
    ) -> None:
        self.transcript = transcript
        self.available_flag = available
        self.raises = raises
        self.calls: list[tuple[bytes, int]] = []

    @property
    def available(self) -> bool:
        return self.available_flag

    async def transcribe(self, pcm: bytes, sample_rate: int) -> Optional[str]:
        self.calls.append((pcm, sample_rate))
        if self.raises is not None:
            raise self.raises
        if not self.available_flag:
            return None
        return self.transcript

    async def close(self) -> None:
        return None


__all__ = [
    "FasterWhisperProvider",
    "FakeSpeechToTextProvider",
    "SpeechToTextProvider",
    "STT_NONE_TEXT",
]