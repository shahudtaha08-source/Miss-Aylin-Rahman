"""Discord event handlers."""

from __future__ import annotations

import asyncio
import logging
import random
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import discord

from bot.typing_simulator import TypingSimulator
from utils.text_processing import chunk_message, strip_markdown_for_discord
from voice.interface import VoiceRequest

if TYPE_CHECKING:
    from bot.client import AylinBot
    from brain.conversation_manager import ConversationManager

logger = logging.getLogger("aylin.bot.events")


class _UserLockPool:
    """Bounded per-user asyncio locks.

    Each user id maps to exactly one lock so a user's messages are processed
    one at a time (preserving order) while different users never block each
    other. Reference counts let an idle entry be removed safely without a
    waiter racing onto a fresh lock object.
    """

    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}
        self._refcounts: dict[int, int] = {}

    @asynccontextmanager
    async def acquire(self, key: int):
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        self._refcounts[key] = self._refcounts.get(key, 0) + 1
        try:
            async with lock:
                yield
        finally:
            remaining = self._refcounts.get(key, 1) - 1
            if remaining <= 0:
                self._refcounts.pop(key, None)
                if self._locks.get(key) is lock and not lock.locked():
                    self._locks.pop(key, None)
            else:
                self._refcounts[key] = remaining


class EventHandler:
    """Handles Discord events and delegates to conversation manager."""

    def __init__(
        self,
        conversation_manager: ConversationManager,
        typing_simulator: TypingSimulator,
        owner_id: int,
        voice_provider=None,
        voice_manager=None,
    ) -> None:
        self._conversation = conversation_manager
        self._typing = typing_simulator
        self._owner_id = owner_id
        self._ready = False
        self._voice_provider = voice_provider
        self._voice_manager = voice_manager
        # Per-user serialization: one lock per Discord user id.
        self._user_locks = _UserLockPool()

    @property
    def is_ready(self) -> bool:
        return self._ready

    async def on_ready(self, bot: AylinBot) -> None:
        self._ready = True
        logger.info("Aylin is online as %s (ID: %s)", bot.user, bot.user.id if bot.user else "?")
        await self._conversation.on_bot_ready(bot)

    async def on_message(self, bot: AylinBot, message: discord.Message) -> None:
        if not self._should_respond(message):
            return

        try:
            attachments = []
            if message.attachments:
                for att in message.attachments:
                    if att.content_type and att.content_type.startswith("image/"):
                        attachments.append({"url": att.url, "filename": att.filename})

            # Diagnostic correlation: one RECV log per incoming message, one
            # GENERATION log per generation, one SEND log per Discord send
            # (with the returned message id). This makes any accidental
            # duplicate send visible without deduplicating by text.
            incoming_id = getattr(message, "id", None)
            logger.info(
                "[DISCORD RECV] message_id=%s author_id=%s channel_id=%s content_preview=%r",
                incoming_id,
                message.author.id,
                message.channel.id,
                message.content[:120],
            )

            async with self._user_locks.acquire(message.author.id):
                response = await self._conversation.handle_message(
                    user_id=message.author.id,
                    username=str(message.author),
                    display_name=message.author.display_name,
                    content=message.content,
                    channel_id=message.channel.id,
                    attachments=attachments,
                )

                if not response:
                    return

                logger.info(
                    "[GENERATION DONE] message_id=%s response_chars=%d",
                    incoming_id,
                    len(response.text),
                )

                reply_text = strip_markdown_for_discord(response.text)
                await self._typing.simulate_typing(message.channel, reply_text)

                chunks = chunk_message(reply_text, max_length=2000)
                for i, chunk in enumerate(chunks):
                    if i == 0 and message.reference:
                        sent = await message.reply(chunk, mention_author=False)
                    else:
                        sent = await message.channel.send(chunk)
                    logger.info(
                        "[DISCORD SEND] in_reply_to_message_id=%s sent_message_id=%s "
                        "chunk=%d/%d chars=%d",
                        incoming_id,
                        getattr(sent, "id", None),
                        i + 1,
                        len(chunks),
                        len(chunk),
                    )

                # Voice playback if enabled and user is in voice channel
                if self._voice_provider and self._voice_manager:
                    await self._handle_voice_playback(
                        bot, message.author.id, response.text
                    )

        except Exception as exc:
            logger.exception(
                "[DISCORD EVENT HANDLER ERROR] user_id=%s user_input=%r error=%s error_type=%s",
                message.author.id,
                message.content,
                str(exc),
                type(exc).__name__,
            )
            fallback = self._fallback_reply(message.content)
            await message.channel.send(fallback)

    @staticmethod
    def _fallback_reply(user_input: str) -> str:
        """Minimal generic fallback when an unexpected error occurs."""
        # Provide a short apology without assuming intent or using canned affectionate phrases.
        return "Sorry, I didn't catch that. Could you say it again?"

    def _should_respond(self, message: discord.Message) -> bool:
        """Respond to owner DMs or when mentioned."""
        if isinstance(message.channel, discord.DMChannel):
            return message.author.id == self._owner_id

        if message.author.id != self._owner_id:
            return False

        if self._bot_mentioned(message):
            return True

        return False

    @staticmethod
    def _bot_mentioned(message: discord.Message) -> bool:
        if not message.guild or not message.guild.me:
            return False
        return message.guild.me in message.mentions

    async def _handle_voice_playback(
        self, bot: AylinBot, user_id: int, text: str
    ) -> None:
        """
        Handle voice playback for the generated response.

        Args:
            bot: Discord bot client
            user_id: User ID to check for voice channel
            text: Text to synthesize and play
        """
        try:
            # Check if user is in a voice channel
            voice_channel = await self._voice_manager.get_user_voice_channel(bot, user_id)
            if not voice_channel:
                logger.info("[VOICE_SKIPPED] User not in voice channel")
                return

            # Check if voice provider is available
            if not await self._voice_provider.is_available():
                logger.warning("[VOICE_SKIPPED] Voice provider not available")
                return

            # Connect to voice channel
            if not await self._voice_manager.connect_to_channel(bot, voice_channel):
                logger.error("[VOICE_SKIPPED] Failed to connect to voice channel")
                return

            # Synthesize speech
            voice_request = VoiceRequest(text=text)
            voice_response = await self._voice_provider.synthesize(voice_request)

            # Play audio
            if await self._voice_manager.play_audio(voice_response):
                logger.info("[VOICE_SUCCESS] Audio playback completed")
            else:
                logger.error("[VOICE_FAILED] Audio playback failed")

            # Clean up temporary audio file
            await self._voice_manager.cleanup_audio(voice_response)

        except Exception as exc:
            logger.exception(
                "[VOICE_ERROR] user_id=%s error=%s type=%s",
                user_id,
                str(exc),
                type(exc).__name__,
            )
