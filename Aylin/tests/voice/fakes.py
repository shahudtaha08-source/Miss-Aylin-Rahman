"""Shared helpers for voice tests: lightweight Discord and TTS fakes."""

from __future__ import annotations

import contextlib
import math
import sys
import wave
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from voice.interface import VoiceRequest, VoiceResponse  # noqa: E402
from discord import errors as discord_errors  # noqa: E402


def _pcm_tone(frames: int, rate: int, freq: float = 440.0) -> bytes:
    """16-bit mono PCM sine tone, so 'is this silence?' assertions are real."""
    import math

    out = bytearray()
    for i in range(frames):
        sample = int(12000 * math.sin(2 * math.pi * freq * i / rate))
        out += sample.to_bytes(2, "little", signed=True)
    return bytes(out)


def write_float32_wav(path: Path, seconds: float = 2.5, rate: int = 24000) -> Path:
    """Write a 32-bit IEEE-float mono WAV, matching what Chatterbox emits.

    The stdlib `wave` module cannot read these (format tag 3), which is exactly
    why the provider parses RIFF chunks itself.
    """
    import struct

    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(rate * seconds)
    samples = struct.pack(
        f"<{frames}f",
        *[0.1 * math.sin(2 * math.pi * 440 * i / rate) for i in range(frames)],
    )
    byte_rate = rate * 4
    header = b"".join(
        [
            b"RIFF",
            struct.pack("<I", 36 + len(samples)),
            b"WAVEfmt ",
            struct.pack("<IHHIIHH", 16, 3, 1, rate, byte_rate, 4, 32),
            b"data",
            struct.pack("<I", len(samples)),
        ]
    )
    path.write_bytes(header + samples)
    return path


def write_wav(path: Path, seconds: float = 1.0, rate: int = 24000) -> Path:
    """Create a real, playable WAV file on disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(rate * seconds)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(_pcm_tone(frames, rate))
    return path


def wav_bytes(seconds: float = 1.0, rate: int = 16000) -> bytes:
    """Build WAV bytes in memory for provider tests."""
    import io

    buf = io.BytesIO()
    frames = int(rate * seconds)
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(_pcm_tone(frames, rate))
    return buf.getvalue()


class FakeTyping:
    def __init__(self, sink: list) -> None:
        self._sink = sink

    async def __aenter__(self) -> "FakeTyping":
        self._sink.append("typing_enter")
        return self

    async def __aexit__(self, *exc) -> bool:
        self._sink.append("typing_exit")
        return False


class FakeChannel:
    def __init__(self, name: str = "voice-test") -> None:
        self.name = name
        self.sent: list[str] = []
        self.events: list = []

    async def send(self, content: str, **kwargs) -> None:
        self.sent.append(content)
        self.events.append(("send", content))

    def typing(self) -> FakeTyping:
        return FakeTyping(self.events)

    @property
    def last_message(self) -> str:
        return self.sent[-1] if self.sent else ""


class FakeMember:
    def __init__(self, voice_channel: Optional[FakeVoiceChannel]) -> None:
        self.voice = None
        self.display_name = "Taha"
        if voice_channel is not None:
            self.voice = type("VoiceState", (), {"channel": voice_channel})()


class FakeGuild:
    def __init__(self, member: Optional[FakeMember]) -> None:
        self._member = member
        self.name = "TestGuild"
        self.id = 777

    def get_member(self, user_id: int):
        return self._member


class FakeBot:
    def __init__(self, guilds: Optional[list] = None) -> None:
        self.guilds = guilds or []


class FakeVoiceChannel:
    def __init__(self, name: str = "Voice Test") -> None:
        self.name = name
        self.id = 4242
        self.guild = FakeGuild(None)
        self.connect_calls = 0

    async def connect(self, **kwargs):
        self.connect_calls += 1
        raise AssertionError("test replaced connect_to_channel; not expected")


class FakeMessage:
    def __init__(self, author_id: int, content: str, channel: FakeChannel) -> None:
        self.author = type("Author", (), {"id": author_id})()
        self.content = content
        self.channel = channel


class FakeVoiceManager:
    """Records the exact order of Discord voice operations."""

    def __init__(
        self,
        channel: Optional[FakeVoiceChannel] = None,
        connect_ok: bool = True,
        play_ok: bool = True,
    ) -> None:
        self.channel = channel
        self.connect_ok = connect_ok
        self.play_ok = play_ok
        self.calls: list[str] = []
        self.disconnect_count = 0
        self.cleaned: list[Path] = []
        self.play_raises: Optional[BaseException] = None
        self.connect_raises: Optional[BaseException] = None
        self.guild_hint_seen: list = []
        self.voice_client = None

    @property
    def is_connected(self) -> bool:
        return self.voice_client is not None

    @property
    def is_playing_audio(self) -> bool:
        return False

    async def resolve_user_voice_channel(self, bot, user_id, *, guild_hint=None):
        from voice.errors import VoiceChannelUnavailable

        self.calls.append("resolve_channel")
        self.guild_hint_seen.append(guild_hint)
        if self.channel is None:
            raise VoiceChannelUnavailable(
                "You're not connected to a voice channel right now. "
                "Join one, then run the command again."
            )
        return self.channel

    async def connect_to_channel(self, bot, voice_channel):
        from voice.errors import VoiceConnectionError

        self.calls.append("connect")
        if self.connect_raises is not None:
            raise self.connect_raises
        if not self.connect_ok:
            # Mirrors the real contract: connect failures raise a
            # VoiceConnectionError that carries the untouched discord.py error.
            original = discord_errors.ClientException(
                "Cannot connect to this voice channel (fake)"
            )
            raise VoiceConnectionError(
                f"{type(original).__module__}.{type(original).__name__}: {original}",
                original=original,
            )
        return True

    async def play_audio(self, voice_response):
        self.calls.append("play")
        if self.play_raises is not None:
            raise self.play_raises
        return self.play_ok

    async def halt_playback(self):
        self.calls.append("halt_playback")

    async def disconnect(self):
        self.calls.append("disconnect")
        self.disconnect_count += 1

    async def cleanup_audio(self, voice_response):
        self.calls.append("cleanup")
        self.cleaned.append(Path(voice_response.audio_path))
        with contextlib.suppress(OSError):
            Path(voice_response.audio_path).unlink()


class FakeVoiceProvider:
    """Chatterbox stand-in that can simulate every failure mode."""

    def __init__(
        self,
        audio_path: Optional[Path] = None,
        available: bool = True,
        raises: Optional[BaseException] = None,
        service_url: str = "http://127.0.0.1:8001",
    ) -> None:
        self.audio_path = audio_path
        self.available = available
        self.raises = raises
        self.service_url = service_url
        self.requests: list[VoiceRequest] = []

    async def is_available(self) -> bool:
        return self.available

    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        assert self.audio_path is not None, "test forgot to set audio_path"
        return VoiceResponse(
            audio_path=self.audio_path,
            duration_seconds=1.5,
            provider="chatterbox",
        )

    async def close(self) -> None:
        return None


def silent(*args, **kwargs) -> None:
    """No-op logger."""
    return None


__all__ = [
    "FakeBot",
    "FakeChannel",
    "FakeMember",
    "FakeMessage",
    "FakeVoiceChannel",
    "FakeVoiceManager",
    "FakeVoiceProvider",
    "write_float32_wav",
    "write_wav",
    "wav_bytes",
]