"""Temporary owner-only manual Chatterbox voice playback test.

This command exists purely as a controlled smoke test for the voice milestone:

    !tts_chatterbox <text>

It deliberately does *not* route through the brain / conversation manager. It
takes the raw text after the prefix, sends it to the existing
``ChatterboxVoiceProvider``, plays the resulting WAV in the owner's voice
channel, then disconnects.

Aylin does **not** speak normal messages yet - that is a separate step.
"""

from __future__ import annotations

import logging
from typing import Optional

import discord

from config.settings import Settings
from voice import diagnostics
from voice.chatterbox_provider import ChatterboxVoiceProvider
from voice.discord_voice import DiscordVoiceManager
from voice.errors import (
    TTSGenerationError,
    TTSServiceUnavailable,
    VoiceChannelUnavailable,
    VoiceConnectionError,
)
from voice.interface import VoiceRequest, VoiceProvider

logger = logging.getLogger("aylin.bot.tts_command")

TTS_COMMAND_PREFIX = "!tts_chatterbox"
MAX_TEST_TEXT_LENGTH = 300
# Discord rejects messages longer than 2000 characters.
_MAX_DETAIL_LENGTH = 1400


def _clip(text: str, limit: int = _MAX_DETAIL_LENGTH) -> str:
    """Trim a diagnostic block so it fits inside one Discord message."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... (truncated, {len(text)} chars total)"


class ChatterboxTTSCommand:
    """Handles the owner-only ``!tts_chatterbox`` voice test command."""

    def __init__(
        self,
        settings: Settings,
        voice_provider: VoiceProvider,
        voice_manager: DiscordVoiceManager,
    ) -> None:
        self._owner_id = settings.discord_owner_id
        self._voice_provider = voice_provider
        self._voice_manager = voice_manager
        self._busy = False

    @staticmethod
    def parse(content: str) -> Optional[str]:
        """
        Extract the text to speak from a raw message.

        Returns None when the message is not this command (or has no text).
        """
        matched = ChatterboxTTSCommand._match(content)
        if matched is None:
            return None
        return matched.strip() or None

    @staticmethod
    def _match(content: str) -> Optional[str]:
        """
        Return the raw remainder after the prefix, or None if not a command.

        The prefix must be followed by whitespace or end-of-string so that
        unrelated commands like `!tts_chatterbox_status` are not captured.
        """
        if not content:
            return None
        stripped = content.strip()
        if not stripped.startswith(TTS_COMMAND_PREFIX):
            return None
        remainder = stripped[len(TTS_COMMAND_PREFIX) :]
        if remainder and not remainder[0].isspace():
            return None
        return remainder

    @staticmethod
    def is_command(content: str) -> bool:
        return ChatterboxTTSCommand._match(content) is not None

    async def handle(self, bot: discord.Client, message: discord.Message) -> None:
        """Execute the test, reporting each failure mode back to the owner."""
        if message.author.id != self._owner_id:
            await message.channel.send("This command is owner-only.")
            return

        text = self.parse(message.content) or ""
        if not text:
            await message.channel.send(
                "Nothing to say. Usage: `!tts_chatterbox <text>`"
            )
            return

        if len(text) > MAX_TEST_TEXT_LENGTH:
            await message.channel.send(
                f"Text is too long for this test ({len(text)} chars, "
                f"max {MAX_TEST_TEXT_LENGTH})."
            )
            return

        if self._busy:
            await message.channel.send(
                "A voice test is already running. Give it a moment."
            )
            return

        self._busy = True
        try:
            await self._run(bot, message, text)
        finally:
            self._busy = False

    async def _run(
        self, bot: discord.Client, message: discord.Message, text: str
    ) -> None:
        # Prefer the guild the command was typed in so we never join a voice
        # channel belonging to a different server.
        guild_hint = getattr(message, "guild", None)

        try:
            voice_channel = await self._voice_manager.resolve_user_voice_channel(
                bot, message.author.id, guild_hint=guild_hint
            )
        except VoiceChannelUnavailable as exc:
            logger.warning("[TTS_TEST_NO_VOICE_CHANNEL] %s", exc)
            await message.channel.send(str(exc))
            return

        logger.info(
            "[TTS_TEST_TARGET] channel_id=%d channel=%r guild_id=%d guild=%r "
            "type=%s",
            voice_channel.id,
            voice_channel.name,
            voice_channel.guild.id,
            voice_channel.guild.name,
            type(voice_channel).__name__,
        )

        if not await self._voice_provider.is_available():
            logger.warning("[TTS_TEST_SERVICE_UNAVAILABLE]")
            await message.channel.send(
                f"Chatterbox service isn't reachable at "
                f"`{getattr(self._voice_provider, 'service_url', 'the configured URL')}`. "
                "Start it, then try again."
            )
            return

        try:
            await self._voice_manager.connect_to_channel(bot, voice_channel)
        except VoiceConnectionError as exc:
            # Surface the real discord.py exception, never a generic message.
            detail = (
                diagnostics.format_exception(exc.original)
                if exc.original is not None
                else str(exc)
            )
            logger.error(
                "[TTS_TEST_CONNECT_FAILED] channel_id=%s channel=%r guild_id=%s\n%s",
                voice_channel.id,
                voice_channel.name,
                voice_channel.guild.id,
                detail,
                exc_info=exc.original or exc,
            )
            await message.channel.send(
                f"Couldn't connect to **{voice_channel.name}**:\n"
                f"```\n{_clip(detail)}\n```"
            )
            return
        except Exception as exc:
            detail = diagnostics.format_exception(exc)
            logger.error(
                "[TTS_TEST_CONNECT_ERROR] channel_id=%s\n%s",
                voice_channel.id,
                detail,
                exc_info=exc,
            )
            await message.channel.send(
                f"Unexpected error connecting to **{voice_channel.name}**:\n"
                f"```\n{_clip(detail)}\n```"
            )
            return

        try:
            await self._speak_and_play(message, voice_channel, text)
        finally:
            # Requirement: always leave the voice channel after a test run.
            await self._voice_manager.disconnect()

    async def _speak_and_play(
        self,
        message: discord.Message,
        voice_channel: discord.abc.GuildChannel,
        text: str,
    ) -> None:
        voice_response = None
        try:
            async with message.channel.typing():
                try:
                    voice_response = await self._voice_provider.synthesize(
                        VoiceRequest(text=text)
                    )
                except TTSServiceUnavailable as exc:
                    logger.error("[TTS_TEST_SERVICE_UNAVAILABLE] %s", exc)
                    await message.channel.send(f"Chatterbox service error: {exc}")
                    return
                except TTSGenerationError as exc:
                    logger.error("[TTS_TEST_GENERATION_FAILED] %s", exc)
                    await message.channel.send(f"Couldn't generate audio: {exc}")
                    return
                except Exception as exc:
                    logger.exception("[TTS_TEST_GENERATION_ERROR] %s", exc)
                    await message.channel.send(f"TTS generation failed: {exc}")
                    return

                if voice_response is None or not voice_response.audio_path.exists():
                    await message.channel.send(
                        "Chatterbox returned no audio file. Nothing to play."
                    )
                    return

                try:
                    played = await self._voice_manager.play_audio(voice_response)
                except Exception as exc:
                    logger.exception("[TTS_TEST_PLAYBACK_ERROR] %s", exc)
                    await message.channel.send(f"Audio playback error: {exc}")
                    return

            if played:
                logger.info(
                    "[TTS_TEST_SUCCESS] provider=%s duration=%.2fs",
                    voice_response.provider,
                    voice_response.duration_seconds,
                )
                await message.channel.send(
                    f"Played {voice_response.duration_seconds:.1f}s of audio in "
                    f"**{voice_channel.name}**. Disconnected."
                )
            else:
                await message.channel.send(
                    "Audio playback failed. ffmpeg or the Discord voice "
                    "pipeline rejected the file - check the logs."
                )
        finally:
            if voice_response is not None:
                await self._voice_manager.cleanup_audio(voice_response)

    async def close(self) -> None:
        """Release the voice connection if the process shuts down mid-playback."""
        try:
            await self._voice_manager.disconnect()
        except Exception as exc:
            logger.warning("[TTS_TEST_CLEANUP_FAILED] %s", exc)


def build_chatterbox_provider(settings: Settings) -> ChatterboxVoiceProvider:
    """Construct the Chatterbox provider from the configured service URL."""
    return ChatterboxVoiceProvider(
        api_key=settings.chatterbox_api_key,
        service_url=settings.chatterbox_tts_url,
        voice_id=settings.chatterbox_voice_id,
        voice_reference=settings.chatterbox_voice_reference,
        exaggeration=settings.chatterbox_exaggeration,
        cfg_weight=settings.chatterbox_cfg_weight,
        temperature=settings.chatterbox_temperature,
        timeout=settings.chatterbox_timeout,
        health_timeout=settings.chatterbox_health_timeout,
    )