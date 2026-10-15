"""Voice support module (future-ready)."""

from voice.interface import VoiceProvider, VoiceRequest, VoiceResponse
from voice.errors import (
    AudioPlaybackError,
    FFmpegNotFoundError,
    TTSGenerationError,
    TTSServiceUnavailable,
    VoiceChannelUnavailable,
    VoiceConnectionError,
    VoiceError,
)
from voice.stub import StubVoiceProvider
from voice.elevenlabs_provider import ElevenLabsVoiceProvider
from voice.chatterbox_provider import ChatterboxVoiceProvider
from voice.discord_voice import DiscordVoiceManager

__all__ = [
    "VoiceProvider",
    "VoiceRequest",
    "VoiceResponse",
    "VoiceError",
    "TTSServiceUnavailable",
    "TTSGenerationError",
    "VoiceChannelUnavailable",
    "VoiceConnectionError",
    "AudioPlaybackError",
    "FFmpegNotFoundError",
    "StubVoiceProvider",
    "ElevenLabsVoiceProvider",
    "ChatterboxVoiceProvider",
    "DiscordVoiceManager",
]
