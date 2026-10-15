"""Lightweight energy-based voice-activity segmentation.

No external dependencies: RMS is computed over raw 16-bit mono PCM. Chunks
(typically one 20 ms Opus frame decoded to PCM) are fed in; a speech utterance
is finalized when trailing silence is long enough, when the hard duration cap is
reached, or on ``flush()``.
"""

from __future__ import annotations

import array
import logging
import math
from dataclasses import dataclass

logger = logging.getLogger("aylin.voice.vad")


@dataclass
class SpeechSegment:
    """A finalized chunk of speech audio (16-bit mono PCM)."""

    pcm: bytes
    sample_rate: int
    duration_seconds: float
    speech_seconds: float  # time above the energy threshold (real speech)
    silence_seconds: float  # trailing silence that closed the utterance


class EnergyVAD:
    """Silence-gated utterance builder. Uses configurable, conservative defaults."""

    def __init__(
        self,
        sample_rate: int = 16000,
        *,
        min_speech_seconds: float = 0.35,
        silence_seconds: float = 0.9,
        max_utterance_seconds: float = 12.0,
        energy_threshold: float = 900.0,
    ) -> None:
        if sample_rate <= 0:
            raise ValueError("sample_rate must be > 0")
        self.sample_rate = sample_rate
        self.min_speech_seconds = min_speech_seconds
        self.silence_seconds = silence_seconds
        self.max_utterance_seconds = max_utterance_seconds
        self.energy_threshold = energy_threshold
        self._buffer = bytearray()
        self._in_speech = False
        self._speech_seconds = 0.0
        self._energetic_seconds = 0.0
        self._trailing_silence_seconds = 0.0

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    @property
    def buffered_seconds(self) -> float:
        return len(self._buffer) / (2 * self.sample_rate)

    def reset(self) -> None:
        self._buffer.clear()
        self._in_speech = False
        self._speech_seconds = 0.0
        self._energetic_seconds = 0.0
        self._trailing_silence_seconds = 0.0

    def feed(self, pcm: bytes) -> SpeechSegment | None:
        """Consume one PCM chunk, returning a finalized segment or None."""
        chunk_seconds = self._chunk_seconds(pcm)
        if chunk_seconds <= 0:
            return None
        if self._in_speech:
            return self._feed_inside_speech(pcm, chunk_seconds)
        if self._rms(pcm) >= self.energy_threshold:
            self._in_speech = True
            self._buffer.extend(pcm)
            self._speech_seconds += chunk_seconds
            self._energetic_seconds += chunk_seconds
            self._trailing_silence_seconds = 0.0
            return self._check_max()
        return None

    def _feed_inside_speech(self, pcm: bytes, chunk_seconds: float) -> SpeechSegment | None:
        self._buffer.extend(pcm)
        self._speech_seconds += chunk_seconds
        energetic = self._rms(pcm) >= self.energy_threshold
        if energetic:
            self._energetic_seconds += chunk_seconds
            self._trailing_silence_seconds = 0.0
        else:
            self._trailing_silence_seconds += chunk_seconds
        if self._trailing_silence_seconds >= self.silence_seconds:
            return self._finalize("silence")
        return self._check_max()

    def _check_max(self) -> SpeechSegment | None:
        if self._speech_seconds >= self.max_utterance_seconds:
            return self._finalize("max-duration")
        return None

    def flush(self) -> SpeechSegment | None:
        """Force-finalize any buffered speech (used on stop/disconnect)."""
        if self._in_speech:
            return self._finalize("flush")
        return None

    def _finalize(self, reason: str) -> SpeechSegment | None:
        segment = SpeechSegment(
            pcm=bytes(self._buffer),
            sample_rate=self.sample_rate,
            duration_seconds=self.buffered_seconds,
            speech_seconds=self._energetic_seconds,
            silence_seconds=self._trailing_silence_seconds,
        )
        self.reset()
        if segment.speech_seconds < self.min_speech_seconds:
            logger.info(
                "[VAD_TOO_SHORT] dropped %s (speech=%.2fs < %.2fs)",
                reason,
                segment.speech_seconds,
                self.min_speech_seconds,
            )
            return None
        logger.info(
            "[VAD_FINALIZED] reason=%s dur=%.2fs speech=%.2fs silence=%.2fs",
            reason,
            segment.duration_seconds,
            segment.speech_seconds,
            segment.silence_seconds,
        )
        return segment

    def _chunk_seconds(self, pcm: bytes) -> float:
        return len(pcm) / (2 * self.sample_rate) if pcm else 0.0

    def _rms(self, pcm: bytes) -> float:
        if len(pcm) < 2:
            return 0.0
        samples = array.array("h")
        samples.frombytes(pcm)
        total = 0
        for sample in samples:
            total += sample * sample
        return math.sqrt(total / len(samples))


__all__ = ["EnergyVAD", "SpeechSegment"]