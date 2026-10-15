"""Tests for DiscordVoiceManager guard rails and playback waiting logic.

None of these open a Discord voice connection. The ffmpeg executable check is
real because the milestone explicitly requires using the system ffmpeg.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import discord

from tests.voice.fakes import FakeBot, write_wav  # noqa: E402

from voice import discord_voice as voice_voice
from voice import diagnostics
from voice.discord_voice import DiscordVoiceManager
from voice.errors import AudioPlaybackError, FFmpegNotFoundError
from voice.interface import VoiceResponse


class FakeVoiceState:
    def __init__(self, channel):
        self.channel = channel


class FakeGuild:
    def __init__(self, member):
        self._member = member
        self.name = "Guild"
        self.id = 999

    def get_member(self, user_id):
        return self._member


class Member:
    def __init__(self, channel):
        self.voice = FakeVoiceState(channel) if channel else None


class FakeAudioClient:
    """Minimal stand-in for discord.VoiceClient."""

    def __init__(self, connected=True, playing_sequence=None, play_error=None):
        self._connected = connected
        self._playing = False
        self._sequence = list(playing_sequence or [])
        self.play_error = play_error
        self.played_sources = []
        self.disconnected = False
        self.stop_calls = 0

    def is_connected(self) -> bool:
        return self._connected

    def is_playing(self) -> bool:
        if self._sequence:
            self._playing = self._sequence.pop(0)
        return self._playing

    def stop(self):
        self.stop_calls += 1
        self._playing = False

    def play(self, source, after=None):
        self.played_sources.append(source)
        if self.play_error is not None:
            if after is not None:
                after(self.play_error)
            return
        if after is not None:
            after(None)

    async def disconnect(self, **kwargs):
        self.disconnected = True
        self._connected = False


class FFmpegDiscoveryTests(unittest.TestCase):
    def test_ffmpeg_is_found_on_path(self):
        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is not installed on this machine")
        resolved = DiscordVoiceManager.resolve_ffmpeg_executable()
        self.assertTrue(Path(resolved).exists())

    def test_missing_ffmpeg_raises_typed_error(self):
        original = shutil.which
        try:
            shutil.which = lambda *_args, **_kwargs: None
            with self.assertRaises(FFmpegNotFoundError):
                DiscordVoiceManager.resolve_ffmpeg_executable()
        finally:
            shutil.which = original


def make_real_voice_channel(name: str = "Voice Test", channel_id: int = 4242,
                            guild_id: int = 999) -> discord.VoiceChannel:
    """
    Build an actual discord.VoiceChannel instance.

    validate_voice_channel() checks isinstance, so the test needs a real class
    instance rather than a duck-typed stub.
    """
    import discord

    channel = object.__new__(discord.VoiceChannel)
    channel.id = channel_id
    channel.name = name
    guild = object.__new__(discord.Guild)
    guild.id = guild_id
    guild.name = "Guild"
    channel.guild = guild
    channel._state = None
    return channel


class ChannelLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_finds_user_channel(self):
        channel = make_real_voice_channel()
        bot = FakeBot(guilds=[FakeGuild(Member(channel))])
        manager = DiscordVoiceManager(owner_id=1)
        self.assertIs(await manager.get_user_voice_channel(bot, 1), channel)

    async def test_resolve_raises_when_user_is_not_connected(self):
        bot = FakeBot(guilds=[FakeGuild(Member(None))])
        manager = DiscordVoiceManager(owner_id=1)
        self.assertIsNone(await manager.get_user_voice_channel(bot, 1))
        from voice.errors import VoiceChannelUnavailable

        with self.assertRaises(VoiceChannelUnavailable):
            await manager.resolve_user_voice_channel(bot, 1)

    async def test_resolve_rejects_non_voice_channel_type(self):
        """A StageChannel-shaped object must be reported, not passed to connect()."""
        import discord

        from voice.errors import VoiceChannelTypeError

        stage = object.__new__(discord.StageChannel)
        stage.id = 5555
        stage.name = "Main Stage"
        stage.guild = object.__new__(discord.Guild)
        stage.guild.id = 999
        stage.guild.name = "Guild"

        bot = FakeBot(guilds=[FakeGuild(Member(stage))])
        manager = DiscordVoiceManager(owner_id=1)
        with self.assertRaises(VoiceChannelTypeError) as ctx:
            await manager.get_user_voice_channel(bot, 1)
        self.assertIn("StageChannel", str(ctx.exception))

    async def test_guild_hint_is_scanned_first(self):
        channel_a = make_real_voice_channel(name="A", channel_id=1, guild_id=1)
        channel_b = make_real_voice_channel(name="B", channel_id=2, guild_id=2)
        guild_a = FakeGuild(Member(channel_a))
        guild_a.id = 1
        guild_b = FakeGuild(Member(channel_b))
        guild_b.id = 2

        bot = FakeBot(guilds=[guild_a, guild_b])
        manager = DiscordVoiceManager(owner_id=1)

        found = await manager.get_user_voice_channel(bot, 1, guild_hint=guild_b)
        self.assertIs(found, channel_b, "guild_hint must win over guild scan order")

        found_default = await manager.get_user_voice_channel(bot, 1)
        self.assertIs(found_default, channel_a)


class PlaybackGuardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.audio = write_wav(self.tmp / "out.wav", seconds=1.0)

    def tearDown(self):
        self._tmp.cleanup()

    def response(self, path=None) -> VoiceResponse:
        return VoiceResponse(
            audio_path=path or self.audio, duration_seconds=1.0, provider="chatterbox"
        )

    async def test_not_connected_returns_false(self):
        manager = DiscordVoiceManager(owner_id=1)
        self.assertFalse(await manager.play_audio(self.response()))

    async def test_missing_file_returns_false(self):
        manager = DiscordVoiceManager(owner_id=1)
        manager._voice_client = FakeAudioClient()
        self.assertFalse(await manager.play_audio(self.response(self.tmp / "nope.wav")))

    async def test_empty_file_returns_false(self):
        empty = self.tmp / "empty.wav"
        empty.write_bytes(b"")
        manager = DiscordVoiceManager(owner_id=1)
        manager._voice_client = FakeAudioClient()
        self.assertFalse(await manager.play_audio(self.response(empty)))

    async def test_cleanup_audio_deletes_file(self):
        manager = DiscordVoiceManager(owner_id=1)
        await manager.cleanup_audio(self.response())
        self.assertFalse(self.audio.exists())


class WaitForPlaybackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.manager = DiscordVoiceManager(owner_id=1)
        # Keep the "never started" tests fast; the constant is read at call time.
        patcher = mock.patch.object(
            voice_voice, "PLAYBACK_START_GRACE_SECONDS", 0.2
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def response(self, duration: float) -> VoiceResponse:
        return VoiceResponse(Path("x.wav"), duration, "chatterbox")

    async def test_raises_when_playback_never_starts(self):
        self.manager._voice_client = FakeAudioClient(playing_sequence=[False] * 100_000)
        with self.assertRaises(AudioPlaybackError) as ctx:
            await self.manager._wait_for_playback_end(self.response(1.0), [])
        self.assertIn("never reported playback as started", str(ctx.exception))

    async def test_returns_when_playback_completes(self):
        self.manager._voice_client = FakeAudioClient(
            playing_sequence=[False, True, True, False]
        )
        await self.manager._wait_for_playback_end(self.response(5.0), [])

    async def test_ffmpeg_error_short_circuits(self):
        self.manager._voice_client = FakeAudioClient()
        errors: list = [RuntimeError("ffmpeg exited with code 1")]
        await self.manager._wait_for_playback_end(self.response(5.0), errors)

    async def test_lost_connection_raises(self):
        client = FakeAudioClient()
        client._connected = False
        self.manager._voice_client = client
        with self.assertRaises(AudioPlaybackError):
            await self.manager._wait_for_playback_end(self.response(1.0), [])

    async def test_disconnected_voice_client_raises(self):
        self.manager._voice_client = None
        with self.assertRaises(AudioPlaybackError):
            await self.manager._wait_for_playback_end(self.response(1.0), [])


class FFmpegPipelineTests(unittest.TestCase):
    """Proves the system ffmpeg on PATH works with discord.py's PCM pipeline.

    This does not touch Discord; it only spawns ffmpeg through the same
    discord.FFmpegPCMAudio class the bot uses during playback.
    """

    def test_ffmpeg_pcm_audio_produces_pcm_frames(self):
        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is not installed on this machine")

        import discord

        executable = DiscordVoiceManager.resolve_ffmpeg_executable()
        with tempfile.TemporaryDirectory() as tmp:
            audio = write_wav(Path(tmp) / "pipeline.wav", seconds=2.0, rate=24000)
            source = discord.FFmpegPCMAudio(
                str(audio),
                executable=executable,
                options="-filter:a volume=0.5",
            )
            try:
                source.read()
                first_frame = source.read()
            finally:
                source.cleanup()

        self.assertIsInstance(first_frame, bytes)
        # discord.py requests 48kHz stereo 16-bit PCM in 20ms frames.
        self.assertEqual(len(first_frame), 3840)
        self.assertNotEqual(first_frame, b"\x00" * 3840, "ffmpeg produced pure silence")


class SettlePlaybackErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_waits_for_late_arriving_error(self):
        manager = DiscordVoiceManager(owner_id=1)
        errors: list = []

        async def deliver_later():
            await asyncio.sleep(0.1)
            errors.append(RuntimeError("ffmpeg exited with code 1"))

        task = asyncio.create_task(deliver_later())
        await manager._settle_playback_error(errors, timeout=1.0)
        await task
        self.assertEqual(len(errors), 1)

    async def test_returns_immediately_when_no_error_never_arrives(self):
        manager = DiscordVoiceManager(owner_id=1)
        errors: list = []
        loop = asyncio.get_running_loop()
        start = loop.time()
        await manager._settle_playback_error(errors, timeout=0.15)
        self.assertGreater(loop.time() - start, 0.1)


class DisconnectTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_clears_state(self):
        client = FakeAudioClient()
        manager = DiscordVoiceManager(owner_id=1)
        manager._voice_client = client
        manager._current_channel_id = 99
        await manager.disconnect()
        self.assertTrue(client.disconnected)
        self.assertFalse(manager.is_connected)
        self.assertIsNone(manager._current_channel_id)

    async def test_disconnect_when_never_connected_is_safe(self):
        manager = DiscordVoiceManager(owner_id=1)
        await manager.disconnect()
        self.assertFalse(manager.is_connected)


class HaltPlaybackTests(unittest.IsolatedAsyncioTestCase):
    async def test_halt_stops_playing_client_and_resets_flag(self):
        client = FakeAudioClient()
        manager = DiscordVoiceManager(owner_id=1)
        manager._voice_client = client
        manager._is_playing = True
        await manager.halt_playback()
        self.assertEqual(client.stop_calls, 1)
        self.assertFalse(manager.is_playing_audio)

    async def test_halt_is_safe_when_idle(self):
        manager = DiscordVoiceManager(owner_id=1)
        await manager.halt_playback()
        self.assertFalse(manager.is_playing_audio)

    async def test_halt_stops_even_when_client_missing(self):
        manager = DiscordVoiceManager(owner_id=1)
        manager._is_playing = True
        await manager.halt_playback()
        self.assertFalse(manager.is_playing_audio)

    async def test_halt_tolerates_broken_client_stop(self):
        class BrokenClient(FakeAudioClient):
            def stop(self):
                raise RuntimeError("boom")

        manager = DiscordVoiceManager(owner_id=1)
        manager._voice_client = BrokenClient()
        await manager.halt_playback()
        self.assertFalse(manager.is_playing_audio)


if __name__ == "__main__":
    unittest.main()