"""Discord voice connection and audio playback management."""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import discord
from discord import VoiceClient

from voice import diagnostics
from voice.errors import (
    AudioPlaybackError,
    FFmpegNotFoundError,
    VoiceChannelUnavailable,
    VoiceConnectionError,
)

if TYPE_CHECKING:
    from voice.interface import VoiceResponse

logger = logging.getLogger("aylin.voice.discord")

FFMPEG_EXECUTABLE_NAME = "ffmpeg"
# Upper bound for a single playback wait, and the fallback budget when the WAV
# header could not be read.
DEFAULT_MAX_PLAYBACK_SECONDS = 300.0
# How long to give the Discord audio player to report playback as started.
PLAYBACK_START_GRACE_SECONDS = 5.0


class DiscordVoiceManager:
    """Manages Discord voice connections and audio playback."""

    def __init__(self, owner_id: int) -> None:
        """
        Initialize Discord voice manager.

        Args:
            owner_id: Discord user ID of Taha (the owner)
        """
        self._owner_id = owner_id
        self._voice_client: Optional[VoiceClient] = None
        self._is_playing = False
        self._current_guild_id: Optional[int] = None
        self._current_channel_id: Optional[int] = None

    @staticmethod
    def resolve_ffmpeg_executable() -> str:
        """
        Locate the ffmpeg executable already installed on PATH.

        Raises:
            FFmpegNotFoundError: If ffmpeg is not reachable from PATH.
        """
        found = shutil.which(FFMPEG_EXECUTABLE_NAME)
        if not found:
            raise FFmpegNotFoundError(
                f"'{FFMPEG_EXECUTABLE_NAME}' was not found on PATH. "
                "Install ffmpeg and restart Aylin."
            )
        return found

    async def get_user_voice_channel(
        self,
        bot: discord.Client,
        user_id: int,
        *,
        guild_hint: Optional[discord.Guild] = None,
    ) -> Optional[discord.VoiceChannel]:
        """
        Find the voice channel the user is currently in.

        Scans every guild the bot is in, preferring ``guild_hint`` (normally the
        guild the command was typed in) so the user is never dragged into a
        voice channel belonging to a different server.

        Args:
            bot: Discord bot client
            user_id: User ID to search for
            guild_hint: Guild to check first

        Returns:
            VoiceChannel if user is in one, None otherwise
        """
        diagnostics.log_user_voice_scan(bot, user_id)

        ordered = list(bot.guilds)
        if guild_hint is not None and guild_hint in ordered:
            ordered.remove(guild_hint)
            ordered.insert(0, guild_hint)

        for guild in ordered:
            member = guild.get_member(user_id)
            if member is None:
                logger.debug(
                    "[VOICE_USER_SCAN] guild_id=%d guild=%s owner not in member cache",
                    guild.id,
                    guild.name,
                )
                continue
            if member.voice is None:
                logger.debug(
                    "[VOICE_USER_SCAN] guild_id=%d guild=%s owner=%s has no voice state",
                    guild.id,
                    guild.name,
                    member,
                )
                continue
            if member.voice.channel is None:
                logger.info(
                    "[VOICE_USER_DISCONNECTED] guild_id=%d guild=%s owner=%s has a "
                    "voice state but channel=None (they are not in voice)",
                    guild.id,
                    guild.name,
                    member,
                )
                continue

            found = member.voice.channel
            logger.info(
                "[VOICE_USER_FOUND] user_id=%d guild_id=%d guild=%s channel_id=%d "
                "channel=%s type=%s",
                user_id,
                guild.id,
                guild.name,
                found.id,
                found.name,
                type(found).__name__,
            )
            return diagnostics.validate_voice_channel(found)

        logger.warning(
            "[VOICE_USER_NOT_IN_CHANNEL] user_id=%d was not found in a voice "
            "channel in any of the %d guild(s) the bot can see",
            user_id,
            len(bot.guilds),
        )
        return None

    async def resolve_user_voice_channel(
        self,
        bot: discord.Client,
        user_id: int,
        *,
        guild_hint: Optional[discord.Guild] = None,
    ) -> discord.VoiceChannel:
        """
        Same as get_user_voice_channel but raises when the user is offline.

        Raises:
            VoiceChannelUnavailable: If the user is not in a voice channel.
            VoiceChannelTypeError: If the detected object is not a VoiceChannel.
        """
        channel = await self.get_user_voice_channel(
            bot, user_id, guild_hint=guild_hint
        )
        if channel is None:
            raise VoiceChannelUnavailable(
                "You're not connected to a voice channel right now. "
                "Join one, then run the command again."
            )
        return channel

    async def connect_to_channel(
        self, bot: discord.Client, voice_channel: discord.VoiceChannel
    ) -> bool:
        """
        Connect to a voice channel.

        Logs a full preflight (bot identity, guild membership, channel type,
        every relevant permission) and the complete discord.py exception chain
        on failure, so the cause is never hidden.

        Args:
            bot: Discord bot client
            voice_channel: Voice channel to connect to

        Returns:
            True if connection successful

        Raises:
            VoiceConnectionError: With `.original` holding the discord.py error.
        """
        voice_channel = diagnostics.validate_voice_channel(voice_channel)
        diagnostics.log_connection_preflight(bot, voice_channel, self._owner_id)

        # Always talk to the bot's own cached objects.
        target = diagnostics.revalidate_channel_from_cache(bot, voice_channel)
        logger.info(
            "[VOICE_CONNECT_STARTED] channel_id=%d channel=%s guild_id=%d guild=%s",
            target.id,
            target.name,
            target.guild.id,
            target.guild.name,
        )

        try:
            # If already connected to the same channel, reuse connection
            if (
                self._voice_client
                and self._voice_client.is_connected()
                and self._current_channel_id == target.id
            ):
                logger.info("[VOICE_ALREADY_CONNECTED] Reusing existing connection")
                return True

            # Disconnect from previous connection if exists
            if self._voice_client and self._voice_client.is_connected():
                await self.disconnect()

            # Connect to new channel
            self._voice_client = await target.connect(self_deaf=False, self_mute=False)
            self._current_guild_id = target.guild.id
            self._current_channel_id = target.id

            # Wait until the voice websocket is actually usable before playing.
            if not await asyncio.to_thread(
                self._voice_client.wait_until_connected, 30.0
            ):
                raise VoiceConnectionError(
                    "discord.py reported the voice connection was not established "
                    "within 30s (wait_until_connected returned False)."
                )

            logger.info(
                "[VOICE_CONNECTED] channel_id=%d channel=%s guild_id=%d guild=%s",
                target.id,
                target.name,
                target.guild.id,
                target.guild.name,
            )
            return True

        except Exception as exc:
            # Full chain: the useful error is often __cause__ of a TimeoutError.
            logger.error(
                "[VOICE_CONNECT_FAILED] channel_id=%s channel=%s guild_id=%s\n%s",
                target.id,
                target.name,
                target.guild.id,
                diagnostics.format_exception(exc),
                exc_info=exc,
            )
            await self._force_cleanup()
            raise VoiceConnectionError(
                diagnostics.format_exception(exc), original=exc
            ) from exc

    async def _force_cleanup(self) -> None:
        """Tear down a half-open voice connection after a failed attempt."""
        client = self._voice_client
        self._voice_client = None
        self._current_guild_id = None
        self._current_channel_id = None
        self._is_playing = False
        if client is None:
            return
        try:
            await client.disconnect(force=True)
            logger.info("[VOICE_CLEANUP_DONE] dropped failed voice connection")
        except Exception as exc:
            logger.warning(
                "[VOICE_CLEANUP_FAILED] %s", diagnostics.format_exception(exc)
            )

    async def play_audio(self, voice_response: VoiceResponse) -> bool:
        """
        Play audio through Discord voice connection.

        Args:
            voice_response: Voice response with audio file path

        Returns:
            True if playback successful, False otherwise
        """
        if not self._voice_client or not self._voice_client.is_connected():
            logger.error("[VOICE_PLAYBACK_FAILED] Not connected to voice channel")
            return False

        if self._is_playing:
            logger.warning("[VOICE_PLAYBACK_SKIPPED] Already playing audio")
            return False

        audio_path = Path(voice_response.audio_path)
        if not audio_path.exists():
            logger.error("[VOICE_PLAYBACK_FAILED] Audio file not found: %s", audio_path)
            return False
        if audio_path.stat().st_size == 0:
            logger.error("[VOICE_PLAYBACK_FAILED] Audio file is empty: %s", audio_path)
            return False

        try:
            ffmpeg_exe = self.resolve_ffmpeg_executable()
        except FFmpegNotFoundError as exc:
            logger.error("[VOICE_FFMPEG_MISSING] %s", exc)
            return False

        logger.info(
            "[VOICE_PLAYBACK_STARTED] file=%s duration=%.2fs ffmpeg=%s",
            audio_path,
            voice_response.duration_seconds,
            ffmpeg_exe,
        )

        try:
            self._is_playing = True

            audio_source = discord.FFmpegPCMAudio(
                str(audio_path),
                executable=ffmpeg_exe,
                # NOTE: `-filter:a` is an OUTPUT option in ffmpeg. discord.py
                # places `before_options` BEFORE the `-i` input flag, so a
                # filter there makes ffmpeg abort and yields silent playback.
                # Volume must therefore go in `options` (after the input).
                options="-filter:a volume=0.5",  # Reduce volume to 50%
            )

            playback_error: list[BaseException] = []

            def _on_playback_done(error: Optional[BaseException]) -> None:
                if error is not None:
                    playback_error.append(error)

            self._voice_client.play(audio_source, after=_on_playback_done)

            await self._wait_for_playback_end(voice_response, playback_error)
            await self._settle_playback_error(playback_error)

            if playback_error:
                logger.error(
                    "[VOICE_PLAYBACK_FAILED] file=%s error=%s type=%s",
                    audio_path,
                    str(playback_error[0]),
                    type(playback_error[0]).__name__,
                )
                return False

            logger.info("[VOICE_PLAYBACK_FINISHED] file=%s", audio_path)
            return True

        except Exception as exc:
            logger.error(
                "[VOICE_PLAYBACK_FAILED] file=%s error=%s type=%s",
                audio_path,
                str(exc),
                type(exc).__name__,
            )
            return False
        finally:
            self._is_playing = False

    async def _settle_playback_error(
        self, playback_error: list[BaseException], timeout: float = 0.5
    ) -> None:
        """
        Give discord.py's ``after`` callback a moment to deliver its error.

        AudioPlayer.stop() flags playback as finished *before* invoking the
        ``after`` finalizer, so checking the error list the instant
        is_playing() flips to False can miss a real ffmpeg failure.
        """
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while not playback_error and loop.time() < end:
            await asyncio.sleep(0.05)

    async def _wait_for_playback_end(
        self, voice_response: VoiceResponse, playback_error: list[BaseException]
    ) -> None:
        """
        Block until the Discord audio player reports it is done.

        Prefers is_playing() (authoritative). Falls back to a bounded wait when
        ffmpeg fails before the player ever reports itself as playing, which
        would otherwise spin forever.
        """
        if voice_response.duration_seconds > 0:
            budget = voice_response.duration_seconds + 15.0
        else:
            budget = DEFAULT_MAX_PLAYBACK_SECONDS
        budget = min(budget, DEFAULT_MAX_PLAYBACK_SECONDS)

        loop = asyncio.get_running_loop()
        end = loop.time() + budget
        start_grace_end = loop.time() + PLAYBACK_START_GRACE_SECONDS

        while True:
            if self._voice_client is None or not self._voice_client.is_connected():
                raise AudioPlaybackError("Lost voice connection during playback")
            if playback_error:
                return
            if self._voice_client.is_playing():
                # Playback confirmed started: wait for it to end.
                while loop.time() < end:
                    if playback_error:
                        return
                    if not self._voice_client.is_playing():
                        return
                    await asyncio.sleep(0.1)
                logger.warning(
                    "[VOICE_PLAYBACK_TIMEOUT] still playing after %.1fs", budget
                )
                return
            if loop.time() >= end:
                raise AudioPlaybackError(
                    f"Audio never started within {budget:.1f}s (ffmpeg may have failed)"
                )
            if loop.time() >= start_grace_end:
                raise AudioPlaybackError(
                    "Discord audio player never reported playback as started "
                    "(ffmpeg may have failed to decode the audio)"
                )
            await asyncio.sleep(0.05)

    async def halt_playback(self) -> None:
        """Immediately stop any audio currently playing and reset the flag.

        Safe to call when nothing is playing. ``session.stop()``'ing mid-speech
        must never leave discord.py's audio player running, otherwise Aylin's
        own voice would keep occupying the receive pipeline.
        """
        client = self._voice_client
        if client is not None:
            stop_fn = getattr(client, "stop", None)
            if callable(stop_fn):
                try:
                    stop_fn()
                except Exception as exc:
                    logger.warning("[VOICE_HALT_PLAYBACK_FAILED] %s", exc)
        self._is_playing = False

    async def disconnect(self) -> None:
        """Disconnect from voice channel and clean up."""
        if self._voice_client and self._voice_client.is_connected():
            logger.info("[VOICE_DISCONNECTED] Disconnecting from voice channel")
            try:
                await self._voice_client.disconnect()
            except Exception as exc:
                logger.warning("[VOICE_DISCONNECT_FAILED] error=%s", exc)
            finally:
                self._voice_client = None
                self._current_guild_id = None
                self._current_channel_id = None
                self._is_playing = False
        else:
            self._voice_client = None
            self._current_guild_id = None
            self._current_channel_id = None
            self._is_playing = False

    async def cleanup_audio(self, voice_response: VoiceResponse) -> None:
        """
        Clean up temporary audio file.

        Args:
            voice_response: Voice response with audio file path
        """
        try:
            audio_path = Path(voice_response.audio_path)
            if audio_path.exists():
                audio_path.unlink()
                logger.debug("[VOICE_AUDIO_CLEANED] file=%s", audio_path)
        except Exception as exc:
            logger.warning(
                "[VOICE_AUDIO_CLEANUP_FAILED] file=%s error=%s",
                voice_response.audio_path,
                str(exc),
            )

    @property
    def voice_client(self) -> Optional[VoiceClient]:
        """The underlying discord.VoiceClient, if connected (needed by the receive path)."""
        return self._voice_client

    @property
    def is_connected(self) -> bool:
        """Check if currently connected to a voice channel."""
        return self._voice_client is not None and self._voice_client.is_connected()

    @property
    def is_playing_audio(self) -> bool:
        """Check if currently playing audio."""
        return self._is_playing