"""Tests for the owner-only /clear slash command.

These run fully offline: Discord interactions and channels are replaced by
fakes, so they verify registration, authorization, cleanup, and error handling.
"""

from __future__ import annotations

import unittest

from discord import errors as discord_errors

from bot.clear_command import (
    CLEAR_CONFIRMATION,
    ClearCommand,
)

OWNER_ID = 987654321


class FakeSettings:
    discord_owner_id = OWNER_ID


class FakeUser:
    def __init__(self, user_id: int) -> None:
        self.id = user_id


class FakeResponse:
    def __init__(self) -> None:
        self.deferred: list[bool] = []
        self.sent: list[tuple[str, bool]] = []

    async def defer(self, ephemeral: bool = False) -> None:
        self.deferred.append(ephemeral)

    async def send_message(self, content: str, ephemeral: bool = False) -> None:
        self.sent.append((content, ephemeral))


class FakeFollowup:
    def __init__(self) -> None:
        self.sent: list[tuple[str, bool]] = []

    async def send(self, content: str, ephemeral: bool = False) -> None:
        self.sent.append((content, ephemeral))


class FakePurgeChannel:
    def __init__(self, count: int = 3, raises: BaseException | None = None) -> None:
        self.id = 111
        self._count = count
        self._raises = raises
        self.purge_calls = 0

    async def purge(self, limit: int | None = None, **kwargs):
        self.purge_calls += 1
        if self._raises is not None:
            raise self._raises
        return [object() for _ in range(self._count)]


class FakeMessage:
    def __init__(self, message_id: int, raises: BaseException | None = None) -> None:
        self.id = message_id
        self.deleted = False
        self._raises = raises

    async def delete(self) -> None:
        if self._raises is not None:
            raise self._raises
        self.deleted = True


class FakeHistoryChannel:
    """Channel without `purge` (e.g. a DM) to exercise the fallback path."""

    def __init__(self, messages: list[FakeMessage]) -> None:
        self.id = 222
        self._messages = messages

    def history(self, limit: int | None = None):
        async def gen():
            for message in self._messages:
                yield message

        return gen()


class FakeInteraction:
    def __init__(self, user_id: int, channel) -> None:
        self.user = FakeUser(user_id)
        self.channel = channel
        self.response = FakeResponse()
        self.followup = FakeFollowup()


class FakeTree:
    def __init__(self) -> None:
        self.commands: dict[str, object] = {}

    def command(self, name: str, description: str | None = None):
        def decorator(func):
            self.commands[name] = func
            return func

        return decorator


class FakeBot:
    def __init__(self) -> None:
        self.tree = FakeTree()


def _forbidden() -> discord_errors.Forbidden:
    class _Response:
        status = 403
        reason = "Forbidden"

    return discord_errors.Forbidden(_Response(), "Missing Permissions")


def _http_error() -> discord_errors.HTTPException:
    class _Response:
        status = 500
        reason = "Server Error"

    return discord_errors.HTTPException(_Response(), "boom")


class RegistrationTests(unittest.TestCase):
    def test_clear_command_is_registered(self) -> None:
        bot = FakeBot()
        ClearCommand(FakeSettings()).register(bot)
        self.assertIn("clear", bot.tree.commands)

    def test_registered_callback_runs_cleanup(self) -> None:
        bot = FakeBot()
        ClearCommand(FakeSettings()).register(bot)
        interaction = FakeInteraction(OWNER_ID, FakePurgeChannel(count=2))

        import asyncio

        asyncio.run(bot.tree.commands["clear"](interaction))

        self.assertEqual(interaction.channel.purge_calls, 1)
        self.assertIn(CLEAR_CONFIRMATION, [c for c, _ in interaction.followup.sent])


class AuthorizationTests(unittest.IsolatedAsyncioTestCase):
    async def test_non_owner_is_rejected(self) -> None:
        channel = FakePurgeChannel()
        interaction = FakeInteraction(999, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        self.assertEqual(channel.purge_calls, 0)
        self.assertEqual(interaction.followup.sent, [])
        self.assertTrue(interaction.response.sent[0][1], "reply must be ephemeral")
        self.assertIn("owner-only", interaction.response.sent[0][0])


class CleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_clears_and_gets_confirmation(self) -> None:
        channel = FakePurgeChannel(count=5)
        interaction = FakeInteraction(OWNER_ID, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        self.assertEqual(channel.purge_calls, 1)
        self.assertEqual(interaction.response.deferred, [True])
        self.assertEqual(interaction.followup.sent, [(CLEAR_CONFIRMATION, True)])

    async def test_empty_channel_still_confirms(self) -> None:
        channel = FakePurgeChannel(count=0)
        interaction = FakeInteraction(OWNER_ID, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        self.assertEqual(channel.purge_calls, 1)
        self.assertEqual(interaction.followup.sent, [(CLEAR_CONFIRMATION, True)])

    async def test_confirmation_has_no_message_contents(self) -> None:
        secret = "purani baat jo dikhni nahi chahiye"
        channel = FakePurgeChannel(count=1)
        interaction = FakeInteraction(OWNER_ID, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        text = interaction.followup.sent[0][0]
        self.assertEqual(text, CLEAR_CONFIRMATION)
        self.assertNotIn(secret, text)

    async def test_dm_fallback_deletes_messages_individually(self) -> None:
        messages = [FakeMessage(1), FakeMessage(2), FakeMessage(3)]
        channel = FakeHistoryChannel(messages)
        interaction = FakeInteraction(OWNER_ID, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        self.assertTrue(all(m.deleted for m in messages))
        self.assertEqual(interaction.followup.sent, [(CLEAR_CONFIRMATION, True)])


class ErrorHandlingTests(unittest.IsolatedAsyncioTestCase):
    async def test_permission_failure_is_reported(self) -> None:
        channel = FakePurgeChannel(raises=_forbidden())
        interaction = FakeInteraction(OWNER_ID, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        text = interaction.followup.sent[0][0]
        self.assertIn("permission", text.lower())
        self.assertNotEqual(text, CLEAR_CONFIRMATION)

    async def test_http_failure_does_not_crash(self) -> None:
        channel = FakePurgeChannel(raises=_http_error())
        interaction = FakeInteraction(OWNER_ID, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        text = interaction.followup.sent[0][0]
        self.assertIn("Couldn't clear", text)

    async def test_unexpected_failure_does_not_crash(self) -> None:
        channel = FakePurgeChannel(raises=RuntimeError("kaboom"))
        interaction = FakeInteraction(OWNER_ID, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        self.assertIn("Couldn't clear", interaction.followup.sent[0][0])

    async def test_dm_forbidden_is_reported(self) -> None:
        messages = [FakeMessage(1, raises=_forbidden())]
        channel = FakeHistoryChannel(messages)
        interaction = FakeInteraction(OWNER_ID, channel)

        await ClearCommand(FakeSettings()).handle(interaction)

        self.assertIn("permission", interaction.followup.sent[0][0].lower())


if __name__ == "__main__":
    unittest.main()