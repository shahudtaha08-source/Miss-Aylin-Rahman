"""Typed errors for the voice subsystem.

These let callers distinguish "the TTS service is unreachable" from
"the TTS service rejected the request" from "Discord/ffmpeg failed"
so user-facing messages stay accurate.
"""

from __future__ import annotations


class VoiceError(Exception):
    """Base class for all voice subsystem errors."""


class TTSServiceUnavailable(VoiceError):
    """The TTS service could not be reached or reported itself unhealthy."""


class TTSGenerationError(VoiceError):
    """The TTS service was reachable but failed to synthesize audio."""


class VoiceChannelUnavailable(VoiceError):
    """The user is not currently connected to a usable voice channel."""


class VoiceConnectionError(VoiceError):
    """
    Discord refused or dropped the voice connection.

    ``original`` carries the untouched exception raised by discord.py so the
    real cause (ClientException, asyncio.TimeoutError, ...) is never lost
    behind a generic message.
    """

    def __init__(self, message: str, original: BaseException | None = None) -> None:
        super().__init__(message)
        self.original = original


class AudioPlaybackError(VoiceError):
    """ffmpeg or the Discord audio pipeline failed during playback."""


class VoiceChannelTypeError(VoiceChannelUnavailable):
    """The resolved object is not a usable discord.VoiceChannel."""


class FFmpegNotFoundError(AudioPlaybackError):
    """The ffmpeg executable is not available on PATH."""