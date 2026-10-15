"""Discord bot client wrapper."""

from __future__ import annotations

import logging
from typing import Optional

import discord
from discord.ext import commands

from bot.clear_command import ClearCommand
from bot.events import EventHandler
from bot.tts_command import ChatterboxTTSCommand
from bot.voice_session import VoiceSession
from config.settings import Settings

logger = logging.getLogger("aylin.bot")


class AylinBot(commands.Bot):
    """Custom Discord bot with required intents and event wiring."""

    def __init__(
        self,
        settings: Settings,
        event_handler: EventHandler,
        tts_command: Optional[ChatterboxTTSCommand] = None,
        clear_command: Optional[ClearCommand] = None,
        voice_session: Optional[VoiceSession] = None,
    ) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.dm_messages = True
        intents.voice_states = True  # Required for voice channel detection

        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,
        )
        self.settings = settings
        self.event_handler = event_handler
        self.tts_command = tts_command
        self.clear_command = clear_command
        self.voice_session = voice_session

    async def setup_hook(self) -> None:
        """Called once before bot connects."""
        if self.clear_command is not None:
            self.clear_command.register(self)
            await self._sync_commands()
        logger.info("Aylin bot setup complete")

    async def _sync_commands(self) -> None:
        """Publish slash commands. A sync failure must never block startup."""
        try:
            guild_id = getattr(self.settings, "discord_guild_id", None)
            if guild_id:
                guild = discord.Object(id=guild_id)
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
            else:
                await self.tree.sync()
        except Exception:
            logger.exception("Slash command sync failed")

    async def on_ready(self) -> None:
        await self.event_handler.on_ready(self)

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return

        # Owner-only two-way voice session (!voice / !voice_stop). Also handled
        # before the brain so the raw text never enters conversation history.
        if self.voice_session is not None and self.voice_session.is_command(
            message.content or ""
        ):
            try:
                await self.voice_session.handle(self, message)
            except Exception:
                logger.exception(
                    "[VOICE_SESSION_UNHANDLED_ERROR] user_id=%s", message.author.id
                )
                await message.channel.send(
                    "The voice session hit an unexpected error. Check the logs."
                )
            return

        # While a voice session is active, the manual TTS test must not run: it
        # would grab the same voice connection mid-conversation (and its key
        # channel ID belongs to the received audio session). !voice_stop is
        # routed above, so the owner can always end the session.
        if (
            self.voice_session is not None
            and self.voice_session.is_active
            and self.tts_command is not None
            and self.tts_command.is_command(message.content or "")
        ):
            await message.channel.send(
                "Aylin is already in a voice session. Use `!voice_stop` to end it first."
            )
            return

        # Owner-only voice test command. Handled here so the raw text never
        # reaches the brain / conversation manager.
        if self.tts_command is not None and self.tts_command.is_command(
            message.content or ""
        ):
            try:
                await self.tts_command.handle(self, message)
            except Exception:
                logger.exception(
                    "[TTS_TEST_UNHANDLED_ERROR] user_id=%s", message.author.id
                )
                await message.channel.send(
                    "The voice test hit an unexpected error. Check the logs."
                )
            return

        await self.event_handler.on_message(self, message)

    async def on_error(self, event_method: str, *args, **kwargs) -> None:
        logger.exception("Discord event error in %s", event_method)
