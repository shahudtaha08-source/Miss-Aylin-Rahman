"""Tests for the Discord voice diagnostics helpers.

These cover the diagnostic contract itself: the exception chain must never be
truncated away, permissions must be reported per-channel (overwrites applied),
and a non-VoiceChannel object must be rejected rather than passed to connect().
"""

from __future__ import annotations

import asyncio
import logging
import unittest

import discord

from voice import diagnostics
from voice.errors import VoiceChannelTypeError

_DIAG_LOGGER = logging.getLogger("aylin.voice.diagnostics")


def setUpModule():
    """These tests assert on records via assertLogs, so don't echo them to stderr."""
    _DIAG_LOGGER.addHandler(logging.NullHandler())
    _DIAG_LOGGER.propagate = False


def tearDownModule():
    _DIAG_LOGGER.propagate = True


def make_permissions(**overrides) -> discord.Permissions:
    """Build a real Permissions object with everything granted except overrides."""
    perms = discord.Permissions.all()
    for name in discord.Permissions.VALID_FLAGS:
        if name in overrides:
            setattr(perms, name, overrides[name])
    return perms


class FakeVoiceState:
    def __init__(self, channel, session_id="sess-1"):
        self.channel = channel
        self.session_id = session_id
        self.deaf = False
        self.mute = False
        self.self_deaf = False
        self.self_mute = False


class FakeMember:
    def __init__(self, name, channel=None, has_voice=True, member_id=1):
        self.name = name
        self.id = member_id
        self.voice = FakeVoiceState(channel) if has_voice else None

    def __str__(self):
        return self.name


class FakeBotMember(FakeMember):
    def __init__(self, guild_permissions, channel_permissions, member_id=2):
        super().__init__("Aylin", member_id=member_id)
        self.guild_permissions = guild_permissions
        self.top_role = "BotRole"
        self._channel_permissions = channel_permissions

    def permissions_for(self, channel=None):
        return self._channel_permissions


class FakeVoiceChannel:
    """Duck-typed stand-in; validate_voice_channel() is tested separately."""

    def __init__(self, guild, guild_me, name="General", channel_id=10, perms=None):
        self.guild = guild
        self.name = name
        self.id = channel_id
        self._perms = perms or make_permissions()

    def permissions_for(self, member=None):
        return self._perms


class FakeGuild:
    def __init__(self, me, guild_id=999, name="Aylin Server"):
        self.me = me
        self.id = guild_id
        self.name = name
        self.voice_client = None

    def get_member(self, user_id):
        if self.me is not None and getattr(self.me, "id", None) == user_id:
            return self.me
        return None

    def get_channel(self, channel_id):
        return None

    def __str__(self):
        return self.name


class FakeBot:
    def __init__(self, guilds, user=None):
        self.guilds = guilds
        self.user = user or type("U", (), {"id": 2, "__str__": lambda s: "Aylin#1234"})()
        self.intents = type("I", (), {"voice_states": True, "members": True})()


class ExceptionChainTests(unittest.TestCase):
    def test_formats_type_and_message(self):
        text = diagnostics.format_exception(ValueError("boom"))
        self.assertIn("builtins.ValueError", text)
        self.assertIn("boom", text)

    def test_includes_cause_chain(self):
        try:
            try:
                raise discord.ClientException("Missing Permissions")
            except discord.ClientException as inner:
                raise TimeoutError("voice handshake timed out") from inner
        except TimeoutError as outer:
            text = diagnostics.format_exception(outer)
        # On Python 3.11+ asyncio.TimeoutError is an alias of builtins.TimeoutError,
        # so assert on the module actually reported.
        self.assertIn(f"{TimeoutError.__module__}.TimeoutError", text)
        self.assertIn("voice handshake timed out", text)
        self.assertIn("caused by", text)
        self.assertIn("discord.errors.ClientException", text)
        self.assertIn("Missing Permissions", text)

    def test_handles_exception_without_cause(self):
        text = diagnostics.format_exception(discord.ClientException("nope"))
        self.assertNotIn("caused by", text)

    def test_survives_self_referential_chain(self):
        exc = RuntimeError("loop")
        exc.__cause__ = exc
        text = diagnostics.format_exception(exc)
        self.assertIn("loop", text)

    def test_explains_bare_timeout_error(self):
        """discord.py's handshake timeout has an empty message; explain it."""
        text = diagnostics.format_exception(asyncio.TimeoutError())
        self.assertIn("TimeoutError", text)
        self.assertIn("voice-handshake timeout", text)
        self.assertIn("Connect permission", text)

    def test_explains_bare_connection_error(self):
        text = diagnostics.format_exception(ConnectionResetError())
        self.assertIn("connection-level failure", text)

    def test_includes_pep678_notes(self):
        exc = ValueError("bad state")
        if hasattr(exc, "add_note"):
            exc.add_note("voice_client was None")
            self.assertIn("voice_client was None", diagnostics.format_exception(exc))

    def test_does_not_override_real_message(self):
        text = diagnostics.format_exception(ValueError("actual problem"))
        self.assertIn("actual problem", text)
        self.assertNotIn("<no message>", text)


class DescribeVoiceStateTests(unittest.TestCase):
    def test_member_not_cached(self):
        self.assertIn("not in cache", diagnostics.describe_voice_state(None, None))

    def test_member_without_voice_state(self):
        member = FakeMember("Taha", has_voice=False)
        self.assertIn("voice=<None>", diagnostics.describe_voice_state(member, None))

    def test_voice_state_but_no_channel_is_flagged(self):
        member = FakeMember("Taha", channel=None)
        text = diagnostics.describe_voice_state(member, None)
        self.assertIn("voice.channel=<None>", text)
        self.assertIn("disconnected or stale", text)

    def test_connected_member(self):
        member = FakeMember("Taha", channel=FakeVoiceChannel(None, None))
        text = diagnostics.describe_voice_state(member, None)
        self.assertIn("channel_id=10", text)
        self.assertIn("session_id=sess-1", text)


class ScanTests(unittest.TestCase):
    def test_warns_when_bot_in_zero_guilds(self):
        bot = FakeBot(guilds=[])
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_user_voice_scan(bot, 1)
        joined = "\n".join(captured.output)
        self.assertIn("VOICE_SCAN_EMPTY", joined)
        self.assertIn("0 guilds", joined)

    def test_logs_each_guild_when_member_not_cached(self):
        """Uncached member must be distinguishable from cached-but-not-in-voice."""
        guild = FakeGuild(FakeBotMember(make_permissions(), make_permissions()))
        bot = FakeBot(guilds=[guild])
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_user_voice_scan(bot, 999)
        joined = "\n".join(captured.output)
        self.assertIn("VOICE_SCAN_GUILD", joined)
        self.assertIn("Aylin Server", joined)
        self.assertIn("owner_member=NOT_CACHED", joined)

    def test_logs_cached_member_that_is_not_in_voice(self):
        me = FakeBotMember(make_permissions(), make_permissions())
        me.voice = None  # cached member, never joined voice
        guild = FakeGuild(me)
        bot = FakeBot(guilds=[guild])
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_user_voice_scan(bot, 2)
        joined = "\n".join(captured.output)
        self.assertIn("CACHED_NOT_IN_VOICE", joined)

    def test_logs_stale_voice_state_with_no_channel(self):
        """Cached member with a VoiceState that has channel=None: stale object."""
        me = FakeBotMember(make_permissions(), make_permissions())
        me.voice = FakeVoiceState(channel=None)  # exists, but no channel
        guild = FakeGuild(me)
        bot = FakeBot(guilds=[guild])
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_user_voice_scan(bot, 2)
        joined = "\n".join(captured.output)
        self.assertIn("voice.channel=<None>", joined)
        self.assertIn("disconnected or stale", joined)


class PreflightTests(unittest.TestCase):
    def _channel(self, channel_perms, guild_perms=None):
        guild_perms = guild_perms or make_permissions()
        me = FakeBotMember(guild_perms, channel_perms)
        guild = FakeGuild(me)
        return FakeVoiceChannel(guild, me, perms=channel_perms)

    def test_logs_identity_guild_and_channel(self):
        channel = self._channel(make_permissions())
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([channel.guild]), channel, 42)
        joined = "\n".join(captured.output)
        self.assertIn("bot_user_id=2", joined)
        self.assertIn("guild_id=999", joined)
        self.assertIn("channel_id=10", joined)
        self.assertIn("channel_name='General'", joined)
        self.assertIn("owner_id=42", joined)
        self.assertIn("intents.voice_states=True", joined)

    def test_logs_every_required_permission(self):
        channel = self._channel(make_permissions())
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([channel.guild]), channel, 42)
        joined = "\n".join(captured.output)
        for perm in ("view_channel", "connect", "speak", "use_voice_activation"):
            self.assertIn(perm, joined)

    def test_reports_missing_required_permissions(self):
        channel = self._channel(
            make_permissions(connect=False, speak=False)
        )
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([channel.guild]), channel, 42)
        joined = "\n".join(captured.output)
        self.assertIn("MISSING REQUIRED PERMISSIONS", joined)
        self.assertIn("connect", joined)
        self.assertIn("speak", joined)

    def test_reports_channel_overwrite_that_revokes_connect(self):
        """Guild-level Connect=True but the channel overwrites it to False."""
        channel = self._channel(
            make_permissions(connect=False), guild_perms=make_permissions()
        )
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([channel.guild]), channel, 42)
        joined = "\n".join(captured.output)
        self.assertIn("MISSING REQUIRED PERMISSIONS", joined)
        self.assertRegex(joined, r"connect\s+guild=True\s+channel_effective=False")

    def test_warns_when_bot_already_in_voice_in_that_guild(self):
        channel = self._channel(make_permissions())
        existing = type("VC", (), {"is_connected": lambda self: True,
                                   "channel": "#general"})()
        channel.guild.voice_client = existing
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([channel.guild]), channel, 42)
        joined = "\n".join(captured.output)
        self.assertIn("bot_already_in_voice_in_this_guild=True", joined)

    def test_handles_missing_guild_me(self):
        me = FakeBotMember(make_permissions(), make_permissions())
        guild = FakeGuild(me)
        guild.me = None
        channel = FakeVoiceChannel(guild, me)
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([guild]), channel, 42)
        joined = "\n".join(captured.output)
        self.assertIn("guild.me=<None>", joined)

    def test_warns_when_use_voice_activation_missing(self):
        channel = self._channel(make_permissions(use_voice_activation=False))
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([channel.guild]), channel, 42)
        joined = "\n".join(captured.output)
        self.assertIn("use_voice_activation=False", joined)
        # It is a warning, not a hard requirement.
        self.assertNotIn("MISSING REQUIRED PERMISSIONS: use_voice_activation", joined)

    def test_permission_lookup_failure_does_not_raise(self):
        """Diagnostics must never be the thing that breaks a real connection."""
        me = FakeBotMember(make_permissions(), make_permissions())
        guild = FakeGuild(me)
        channel = FakeVoiceChannel(guild, me)

        def boom(_member=None):
            raise RuntimeError("cache not ready")

        channel.permissions_for = boom
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([guild]), channel, 42)
        joined = "\n".join(captured.output)
        self.assertIn("permissions could not be computed", joined)
        self.assertIn("cache not ready", joined)

    def test_isolated_voice_client_failure_does_not_raise(self):
        channel = self._channel(make_permissions())

        class BrokenVoiceClient:
            def is_connected(self):
                raise RuntimeError("socket already closed")

        channel.guild.voice_client = BrokenVoiceClient()
        with self.assertLogs("aylin.voice.diagnostics", level="INFO") as captured:
            diagnostics.log_connection_preflight(FakeBot([channel.guild]), channel, 42)
        joined = "\n".join(captured.output)
        self.assertIn("bot_already_in_voice_in_this_guild", joined)
        self.assertIn("socket already closed", joined)


class ValidateChannelTests(unittest.TestCase):
    @staticmethod
    def _stub(cls, name):
        obj = object.__new__(cls)
        obj.id = 1
        obj.name = name
        return obj

    def test_accepts_voice_channel(self):
        channel = self._stub(discord.VoiceChannel, "General")
        self.assertIs(diagnostics.validate_voice_channel(channel), channel)

    def test_rejects_stage_channel(self):
        stage = self._stub(discord.StageChannel, "Main Stage")
        with self.assertRaises(VoiceChannelTypeError) as ctx:
            diagnostics.validate_voice_channel(stage)
        self.assertIn("StageChannel", str(ctx.exception))
        self.assertIn("Main Stage", str(ctx.exception))

    def test_rejects_text_channel(self):
        text = self._stub(discord.TextChannel, "general")
        with self.assertRaises(VoiceChannelTypeError):
            diagnostics.validate_voice_channel(text)

    def test_rejects_arbitrary_object(self):
        with self.assertRaises(VoiceChannelTypeError) as ctx:
            diagnostics.validate_voice_channel(object())
        self.assertIn("not a voice channel", str(ctx.exception))


class RevalidateFromCacheTests(unittest.TestCase):
    @staticmethod
    def _real_voice_channel(guild, name, channel_id):
        """revalidate_channel_from_cache validates the result, so use a real class."""
        channel = object.__new__(discord.VoiceChannel)
        channel.id = channel_id
        channel.name = name
        channel.guild = guild
        channel._state = None
        return channel

    def test_returns_cached_object_when_present(self):
        me = FakeBotMember(make_permissions(), make_permissions())
        guild = FakeGuild(me)
        cached = self._real_voice_channel(guild, "General (cached)", 10)
        guild.get_channel = lambda cid: cached
        stale = self._real_voice_channel(guild, "General (stale)", 10)

        bot = FakeBot([guild])
        bot.get_guild = lambda gid: guild
        result = diagnostics.revalidate_channel_from_cache(bot, stale)
        self.assertIs(result, cached, "must prefer the bot's own cached channel")

    def test_warns_and_falls_back_when_guild_unknown(self):
        guild = FakeGuild(FakeBotMember(make_permissions(), make_permissions()))
        channel = FakeVoiceChannel(guild, guild.me)
        bot = FakeBot([])
        bot.get_guild = lambda gid: None
        with self.assertLogs("aylin.voice.diagnostics", level="WARNING") as captured:
            result = diagnostics.revalidate_channel_from_cache(bot, channel)
        self.assertIs(result, channel)
        self.assertIn("VOICE_STALE_GUILD", "\n".join(captured.output))

    def test_warns_when_channel_missing_from_cache(self):
        me = FakeBotMember(make_permissions(), make_permissions())
        guild = FakeGuild(me)
        channel = FakeVoiceChannel(guild, me)
        bot = FakeBot([guild])
        bot.get_guild = lambda gid: guild
        with self.assertLogs("aylin.voice.diagnostics", level="WARNING") as captured:
            result = diagnostics.revalidate_channel_from_cache(bot, channel)
        self.assertIs(result, channel)
        self.assertIn("VOICE_STALE_CHANNEL", "\n".join(captured.output))


if __name__ == "__main__":
    unittest.main()