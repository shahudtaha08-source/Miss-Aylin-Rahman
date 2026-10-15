"""Owner-only ``/clear`` slash command.

Removes the previous Discord messages from the conversation channel so old
exchanges are no longer visible. This only touches Discord history - it never
touches the memory system, conversation state, or the database.

Discord only allows bulk-deleting messages newer than 14 days; ``TextChannel.purge``
handles that split internally and falls back to individual deletes for older
messages. DM channels have no ``purge`` helper, so they fall back to a manual
history sweep.
"""

from __future__ import annotations

import logging
from typing import Any

import discord

logger = logging.getLogger("aylin.bot.clear_command")

CLEAR_CONFIRMATION = "🧹 Chat clear kar diya."
OWNER_ONLY_MESSAGE = "This command is owner-only."
NO_PERMISSION_MESSAGE = "I don't have permission to delete messages here."
PURGE_FAILED_MESSAGE = "Couldn't clear the messages right now."
UNKNOWN_CHANNEL_MESSAGE = "I can't determine which channel to clear."


class ClearCommand:
    """Handles the owner-only ``/clear`` slash command."""

    def __init__(self, settings: Any) -> None:
        self._owner_id = settings.discord_owner_id

    def is_authorized(self, user_id: Any) -> bool:
        """Only Taha (the configured owner) may clear the conversation."""
        return user_id is not None and user_id == self._owner_id

    def register(self, bot: discord.Client) -> None:
        """Attach the ``/clear`` command to the bot's command tree."""
        tree = bot.tree

        @tree.command(name="clear", description="Clear previous messages in this channel.")
        async def clear(interaction: discord.Interaction) -> None:
            await self.handle(interaction)

    async def handle(self, interaction: discord.Interaction) -> None:
        """Clear the channel's previous messages and report the outcome."""
        user = getattr(interaction, "user", None)
        if not self.is_authorized(getattr(user, "id", None)):
            await interaction.response.send_message(OWNER_ONLY_MESSAGE, ephemeral=True)
            return

        channel = getattr(interaction, "channel", None)
        if channel is None:
            await interaction.response.send_message(
                UNKNOWN_CHANNEL_MESSAGE, ephemeral=True
            )
            return

        # Acknowledge immediately so the interaction token cannot expire while
        # a potentially large backlog is removed. Ephemeral means the
        # acknowledgement is never itself part of what gets deleted.
        try:
            await interaction.response.defer(ephemeral=True)
        except Exception:
            logger.exception(
                "[CLEAR_DEFER_FAILED] channel_id=%s", getattr(channel, "id", "?")
            )

        try:
            await self._purge(channel)
        except discord.Forbidden:
            logger.warning("[CLEAR_FORBIDDEN] channel_id=%s", getattr(channel, "id", "?"))
            await self._followup(interaction, NO_PERMISSION_MESSAGE)
            return
        except discord.HTTPException:
            logger.exception("[CLEAR_HTTP_ERROR] channel_id=%s", getattr(channel, "id", "?"))
            await self._followup(interaction, PURGE_FAILED_MESSAGE)
            return
        except Exception:
            logger.exception("[CLEAR_ERROR] channel_id=%s", getattr(channel, "id", "?"))
            await self._followup(interaction, PURGE_FAILED_MESSAGE)
            return

        await self._followup(interaction, CLEAR_CONFIRMATION)

    async def _purge(self, channel: Any) -> int:
        """Delete the channel's messages, returning how many were removed."""
        if hasattr(channel, "purge"):
            deleted = await channel.purge(limit=None)
            return len(deleted)

        # DM channels have no `purge`; delete individually and tolerate
        # per-message failures so one undeletable message can't abort the sweep.
        deleted = 0
        async for message in channel.history(limit=None):
            try:
                await message.delete()
                deleted += 1
            except discord.Forbidden:
                raise
            except discord.HTTPException:
                logger.warning("[CLEAR_MESSAGE_SKIPPED] message_id=%s", getattr(message, "id", "?"))
        return deleted

    @staticmethod
    async def _followup(interaction: discord.Interaction, text: str) -> None:
        """Send an ephemeral follow-up after the interaction was deferred."""
        await interaction.followup.send(text, ephemeral=True)