"""Tests that the TTS command is intercepted before the brain/conversation path.

Requirement: the raw `!tts_chatterbox ...` text must never be handed to
EventHandler.on_message (i.e. never reach the LLM/memory systems).
"""

from __future__ import annotations

import unittest
from typing import Optional

from tests.voice.fakes import FakeChannel  # noqa: E402

from bot.client import AylinBot
from bot.tts_command import ChatterboxTTSCommand

OWNER_ID = 4242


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


class RecordingEventHandler:
    def __init__(self) -> None:
        self.messages = []
        self.ready = 0

    async def on_ready(self, bot) -> None:
        self.ready += 1

    async def on_message(self, bot, message) -> None:
        self.messages.append(message.content)


class StubCommand(ChatterboxTTSCommand):
    """Records dispatches without touching Discord or Chatterbox."""

    def __init__(self) -> None:
        self.seen = []
        self.owner_id = OWNER_ID

    def is_command(self, content: str) -> bool:
        return ChatterboxTTSCommand.is_command(content)

    async def handle(self, bot, message) -> None:
        self.seen.append(message.content)


class FakeMessage:
    def __init__(self, author_id: int, content: str, channel: FakeChannel, bot: bool = False):
        self.author = type("Author", (), {"id": author_id, "bot": bot})()
        self.content = content
        self.channel = channel
        self.guild = None


def make_bot(tts_command: Optional[ChatterboxTTSCommand], voice_session=None) -> tuple:
    handler = RecordingEventHandler()
    bot = AylinBot(
        settings=FakeSettings(),
        event_handler=handler,
        tts_command=tts_command,
        voice_session=voice_session,
    )
    return bot, handler


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_command_is_intercepted_and_not_sent_to_brain(self):
        command = StubCommand()
        bot, handler = make_bot(command)
        channel = FakeChannel()
        message = FakeMessage(OWNER_ID, "!tts_chatterbox hello", channel)

        await bot.on_message(message)

        self.assertEqual(command.seen, ["!tts_chatterbox hello"])
        self.assertEqual(handler.messages, [], "brain must not see the command")

    async def test_normal_message_still_reaches_brain(self):
        command = StubCommand()
        bot, handler = make_bot(command)
        message = FakeMessage(OWNER_ID, "how are you?", FakeChannel())

        await bot.on_message(message)

        self.assertEqual(command.seen, [])
        self.assertEqual(handler.messages, ["how are you?"])

    async def test_similar_prefix_falls_through_to_brain(self):
        command = StubCommand()
        bot, handler = make_bot(command)
        message = FakeMessage(OWNER_ID, "!tts_chatterbox_status", FakeChannel())

        await bot.on_message(message)

        self.assertEqual(command.seen, [])
        self.assertEqual(handler.messages, ["!tts_chatterbox_status"])

    async def test_bot_messages_are_ignored_entirely(self):
        command = StubCommand()
        bot, handler = make_bot(command)
        message = FakeMessage(OWNER_ID, "!tts_chatterbox hello", FakeChannel(), bot=True)

        await bot.on_message(message)

        self.assertEqual(command.seen, [])
        self.assertEqual(handler.messages, [])

    async def test_unhandled_command_error_is_reported_not_crashed(self):
        class BoomCommand(StubCommand):
            async def handle(self, bot, message) -> None:
                raise RuntimeError("kaboom")

        bot, handler = make_bot(BoomCommand())
        channel = FakeChannel()
        message = FakeMessage(OWNER_ID, "!tts_chatterbox hi", channel)

        await bot.on_message(message)

        self.assertEqual(handler.messages, [])
        self.assertIn("unexpected error", channel.last_message)

    async def test_no_command_configured_leaves_normal_behaviour(self):
        bot, handler = make_bot(None)
        message = FakeMessage(OWNER_ID, "!tts_chatterbox hi", FakeChannel())

        await bot.on_message(message)

        self.assertEqual(handler.messages, ["!tts_chatterbox hi"])

    async def test_voice_intents_enabled(self):
        bot, _ = make_bot(None)
        self.assertTrue(bot.intents.voice_states)
        self.assertTrue(bot.intents.message_content)


class VoiceActiveGuardTests(unittest.IsolatedAsyncioTestCase):
    """!voice_stop always works, but !tts_chatterbox is refused mid-session."""

    class FakeVoiceSession:
        def __init__(self, active: bool) -> None:
            self._active = active
            self.handled = []

        @property
        def is_active(self) -> bool:
            return self._active

        @staticmethod
        def is_command(content: str) -> bool:
            return content.strip() in ("!voice", "!voice_stop")

        async def handle(self, bot, message) -> None:
            self.handled.append(message.content)

    async def test_tts_command_refused_while_voice_session_active(self):
        command = StubCommand()
        bot, handler = make_bot(
            command, voice_session=self.FakeVoiceSession(active=True)
        )
        channel = FakeChannel()
        message = FakeMessage(OWNER_ID, "!tts_chatterbox hello", channel)

        await bot.on_message(message)

        self.assertEqual(command.seen, [])
        self.assertEqual(handler.messages, [])
        self.assertIn("voice session", channel.last_message.lower())

    async def test_tts_command_runs_when_voice_session_inactive(self):
        command = StubCommand()
        bot, handler = make_bot(
            command, voice_session=self.FakeVoiceSession(active=False)
        )
        message = FakeMessage(OWNER_ID, "!tts_chatterbox hello", FakeChannel())

        await bot.on_message(message)

        self.assertEqual(command.seen, ["!tts_chatterbox hello"])
        self.assertEqual(handler.messages, [])

    async def test_tts_command_runs_without_a_voice_session(self):
        command = StubCommand()
        bot, handler = make_bot(command, voice_session=None)
        message = FakeMessage(OWNER_ID, "!tts_chatterbox hello", FakeChannel())

        await bot.on_message(message)

        self.assertEqual(command.seen, ["!tts_chatterbox hello"])
        self.assertEqual(handler.messages, [])

    async def test_voice_stop_works_while_tts_blocked(self):
        command = StubCommand()
        voice_session = self.FakeVoiceSession(active=True)
        bot, handler = make_bot(command, voice_session=voice_session)
        message = FakeMessage(OWNER_ID, "!voice_stop", FakeChannel())

        await bot.on_message(message)

        self.assertEqual(command.seen, [])
        self.assertEqual(voice_session.handled, ["!voice_stop"])
        self.assertEqual(handler.messages, [], "!voice_stop never reaches the brain")


if __name__ == "__main__":
    unittest.main()