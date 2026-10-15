"""Tests for the temporary owner-only !tts_chatterbox command.

These run fully offline: Discord and Chatterbox are replaced by fakes, so they
verify orchestration and error handling, not live playback.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from discord import errors as discord_errors

from tests.voice.fakes import (  # noqa: E402
    FakeBot,
    FakeChannel,
    FakeMessage,
    FakeVoiceChannel,
    FakeVoiceManager,
    FakeVoiceProvider,
    write_wav,
)

from bot.tts_command import (  # noqa: E402
    TTS_COMMAND_PREFIX,
    ChatterboxTTSCommand,
    build_chatterbox_provider,
)
from voice.errors import (  # noqa: E402
    TTSGenerationError,
    TTSServiceUnavailable,
    VoiceConnectionError,
)

OWNER_ID = 123456789


class FakeSettings:
    discord_owner_id = OWNER_ID
    chatterbox_api_key = None
    chatterbox_tts_url = "http://127.0.0.1:8001"
    chatterbox_voice_id = None
    chatterbox_voice_reference = None
    chatterbox_exaggeration = 0.5
    chatterbox_cfg_weight = 0.5
    chatterbox_temperature = 0.8
    chatterbox_timeout = 90.0
    chatterbox_health_timeout = 5.0


class ParseTests(unittest.TestCase):
    def test_is_command_detects_prefix(self):
        self.assertTrue(ChatterboxTTSCommand.is_command(f"{TTS_COMMAND_PREFIX} hello"))
        self.assertTrue(ChatterboxTTSCommand.is_command(TTS_COMMAND_PREFIX))

    def test_is_command_ignores_normal_messages(self):
        for text in ("hello", "hey !tts_chatterbox", "", "tts_chatterbox hi"):
            self.assertFalse(ChatterboxTTSCommand.is_command(text))

    def test_prefix_requires_word_boundary(self):
        self.assertFalse(ChatterboxTTSCommand.is_command("!tts_chatterbox_status"))
        self.assertFalse(ChatterboxTTSCommand.is_command("!tts_chatterboxx"))

    def test_parse_extracts_text(self):
        self.assertEqual(
            ChatterboxTTSCommand.parse("  !tts_chatterbox  Wa alaikum  "),
            "Wa alaikum",
        )

    def test_parse_returns_none_without_text(self):
        self.assertIsNone(ChatterboxTTSCommand.parse("!tts_chatterbox"))
        self.assertIsNone(ChatterboxTTSCommand.parse("!tts_chatterbox    "))
        self.assertIsNone(ChatterboxTTSCommand.parse("hello"))


class _CommandTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.audio = write_wav(self.tmp_path / "chatterbox_test.wav", seconds=1.5)
        self.channel = FakeChannel()
        self.bot = FakeBot()

    def tearDown(self):
        self._tmp.cleanup()

    def build(self, *, provider=None, manager=None) -> ChatterboxTTSCommand:
        self.manager = manager or FakeVoiceManager(channel=FakeVoiceChannel())
        self.provider = provider or FakeVoiceProvider(audio_path=self.audio)
        return ChatterboxTTSCommand(
            settings=FakeSettings(),
            voice_provider=self.provider,
            voice_manager=self.manager,
        )

    def message(self, content: str, author_id: int = OWNER_ID) -> FakeMessage:
        return FakeMessage(author_id, content, self.channel)


class AccessControlTests(_CommandTestBase):
    async def test_non_owner_is_rejected(self):
        cmd = self.build()
        await cmd.handle(self.bot, self.message("!tts_chatterbox hi", author_id=999))
        self.assertIn("owner-only", self.channel.last_message)
        self.assertEqual(self.manager.calls, [])

    async def test_owner_missing_text_gets_usage(self):
        cmd = self.build()
        await cmd.handle(self.bot, self.message("!tts_chatterbox"))
        self.assertIn("Usage", self.channel.last_message)
        self.assertEqual(self.manager.calls, [])

    async def test_too_long_text_is_rejected(self):
        cmd = self.build()
        await cmd.handle(self.bot, self.message("!tts_chatterbox " + "a" * 500))
        self.assertIn("too long", self.channel.last_message)
        self.assertEqual(self.manager.calls, [])

    async def test_second_concurrent_run_is_refused(self):
        cmd = self.build()
        cmd._busy = True
        await cmd.handle(self.bot, self.message("!tts_chatterbox hi"))
        self.assertIn("already running", self.channel.last_message)
        self.assertEqual(self.manager.calls, [])


class HappyPathTests(_CommandTestBase):
    async def test_full_flow_order_and_cleanup(self):
        cmd = self.build()
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello there"))

        self.assertEqual(
            self.manager.calls,
            ["resolve_channel", "connect", "play", "cleanup", "disconnect"],
        )
        self.assertEqual(self.provider.requests[0].text, "Hello there")
        self.assertIn("Played 1.5s", self.channel.last_message)
        self.assertFalse(self.audio.exists(), "temp WAV should be deleted")

    async def test_disconnects_even_when_playback_fails(self):
        manager = FakeVoiceManager(channel=FakeVoiceChannel(), play_ok=False)
        cmd = self.build(manager=manager)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("disconnect", manager.calls)
        self.assertIn("playback failed", self.channel.last_message)
        self.assertFalse(self.audio.exists())

    async def test_disconnects_when_playback_raises(self):
        manager = FakeVoiceManager(channel=FakeVoiceChannel())
        manager.play_raises = RuntimeError("boom")
        cmd = self.build(manager=manager)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("disconnect", manager.calls)
        self.assertIn("boom", self.channel.last_message)


class ErrorPathTests(_CommandTestBase):
    async def test_user_not_in_voice_channel(self):
        cmd = self.build(manager=FakeVoiceManager(channel=None))
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("not connected to a voice channel", self.channel.last_message)
        self.assertEqual(self.provider.requests, [])

    async def test_chatterbox_service_unavailable(self):
        cmd = self.build(provider=FakeVoiceProvider(available=False))
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("isn't reachable", self.channel.last_message)
        self.assertIn("http://127.0.0.1:8001", self.channel.last_message)
        self.assertNotIn("connect", self.manager.calls)

    async def test_tts_generation_failure(self):
        provider = FakeVoiceProvider(raises=TTSGenerationError("model not ready"))
        cmd = self.build(provider=provider)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("Couldn't generate audio", self.channel.last_message)
        self.assertIn("model not ready", self.channel.last_message)
        self.assertIn("disconnect", self.manager.calls)

    async def test_tts_service_unavailable_mid_request(self):
        provider = FakeVoiceProvider(
            raises=TTSServiceUnavailable("connection refused at 127.0.0.1:8001")
        )
        cmd = self.build(provider=provider)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("Chatterbox service error", self.channel.last_message)

    async def test_unexpected_generation_error_is_contained(self):
        provider = FakeVoiceProvider(raises=ValueError("nonsense"))
        cmd = self.build(provider=provider)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("TTS generation failed", self.channel.last_message)

    async def test_voice_connect_failure_surfaces_underlying_exception(self):
        manager = FakeVoiceManager(channel=FakeVoiceChannel(), connect_ok=False)
        cmd = self.build(manager=manager)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        message = self.channel.last_message
        self.assertIn("Couldn't connect", message)
        # The real discord.py error must not be replaced by a generic message.
        self.assertIn("ClientException", message)
        self.assertIn("Cannot connect to this voice channel", message)
        self.assertEqual(self.provider.requests, [])

    async def test_voice_connection_raises_typed_error(self):
        manager = FakeVoiceManager(channel=FakeVoiceChannel())
        cause = discord_errors.ClientException("Missing Permissions")
        manager.connect_raises = VoiceConnectionError(
            "discord.errors.ClientException: Missing Permissions", original=cause
        )
        cmd = self.build(manager=manager)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        message = self.channel.last_message
        self.assertIn("discord.errors.ClientException", message)
        self.assertIn("Missing Permissions", message)

    async def test_long_exception_chain_is_clipped_to_fit_discord(self):
        manager = FakeVoiceManager(channel=FakeVoiceChannel())
        manager.connect_raises = VoiceConnectionError(
            "x" * 3000, original=RuntimeError("y" * 3000)
        )
        cmd = self.build(manager=manager)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertLess(len(self.channel.last_message), 2000)
        self.assertIn("truncated", self.channel.last_message)

    async def test_voice_connection_raises_unexpected_error(self):
        manager = FakeVoiceManager(channel=FakeVoiceChannel())
        manager.connect_raises = RuntimeError("discord websocket exploded")
        cmd = self.build(manager=manager)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("Unexpected error connecting", self.channel.last_message)
        self.assertIn("discord websocket exploded", self.channel.last_message)

    async def test_guild_hint_from_message_is_forwarded(self):
        cmd = self.build()
        message = self.message("!tts_chatterbox Hello")
        message.guild = "guild-from-dm-or-guild"
        await cmd.handle(self.bot, message)
        self.assertEqual(self.manager.guild_hint_seen, ["guild-from-dm-or-guild"])

    async def test_missing_audio_file(self):
        provider = FakeVoiceProvider(audio_path=self.tmp_path / "does_not_exist.wav")
        cmd = self.build(provider=provider)
        await cmd.handle(self.bot, self.message("!tts_chatterbox Hello"))
        self.assertIn("no audio file", self.channel.last_message)


class ProviderFactoryTests(unittest.TestCase):
    def test_build_chatterbox_provider_uses_configured_url(self):
        provider = build_chatterbox_provider(FakeSettings())
        self.assertEqual(provider.service_url, "http://127.0.0.1:8001")


if __name__ == "__main__":
    unittest.main()