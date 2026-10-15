"""Owner-only two-way voice session: ``!voice`` and ``!voice_stop``.

This is the glue between the "ears" (``VoiceReceiver``: Discord voice receive +
VAD + faster-whisper STT) and the "mouth" (existing ``DiscordVoiceManager`` +
Chatterbox TTS). Transcripts enter the *exact same* ``ConversationManager``
pipeline as text messages — the only difference is ``source="voice"``.

Behavior is half-duplex and conservative:

- Taha speaks -> Aylin transcribes -> responds by voice.
- While Aylin is synthesizing/playing, inbound audio is ignored, so her own
  playback can never produce a transcript.
- Every blocking step (STT, brain, TTS, playback) has a configured deadline so
  a slow component can never wedge the session; failures are logged and the
  session keeps listening. Nothing ever crashes the bot.
- A stop (:code:`!voice_stop`, owner leaving, lost connection) is safe from any
  state: playback is halted, in-flight work is cancelled within
  ``voice_stop_wait_seconds``, and only then is the connection dropped.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from typing import Optional

from config.settings import Settings
from voice.interface import VoiceRequest
from voice.receiver import SpeechUtterance, VoiceReceiver, VoiceSessionState
from voice.stt import FasterWhisperProvider
from voice.vad import EnergyVAD

logger = logging.getLogger("aylin.bot.voice_session")

VOICE_COMMAND = "!voice"
VOICE_STOP_COMMAND = "!voice_stop"


def build_stt_provider(settings: Settings) -> FasterWhisperProvider:
    """Construct the faster-whisper STT provider from settings (lazy model load)."""
    return FasterWhisperProvider(
        model_id=settings.stt_model,
        compute_type=settings.stt_compute_type,
        device=settings.stt_device,
        language=settings.stt_language,
        initial_prompt=settings.stt_initial_prompt,
        beam_size=settings.stt_beam_size,
    )


class VoiceSession:
    """Manages the owner's two-way voice conversation session."""

    def __init__(
        self,
        settings: Settings,
        voice_manager,
        voice_provider,
        conversation_manager,
        stt_provider=None,
        decoder=None,
    ) -> None:
        self._settings = settings
        self._owner_id = settings.discord_owner_id
        self._voice_manager = voice_manager
        self._voice_provider = voice_provider
        self._conversation = conversation_manager
        self._stt_provider = stt_provider or build_stt_provider(settings)
        self._watch_task: Optional[asyncio.Task] = None
        self._reply_channel = None
        self._guild = None
        self._username = "Taha"
        self._display_name = "Taha"
        self._channel_id: Optional[int] = None
        self._stop_event: asyncio.Event = asyncio.Event()
        self._starting = False
        self._turn_deadline: Optional[float] = None

        self._receiver = VoiceReceiver(
            owner_id=self._owner_id,
            stt_provider=self._stt_provider,
            on_utterance=self._on_utterance,
            sample_rate=16000,
            vad=EnergyVAD(
                sample_rate=16000,
                min_speech_seconds=settings.stt_min_speech_seconds,
                silence_seconds=settings.stt_silence_seconds,
                max_utterance_seconds=settings.stt_max_utterance_seconds,
                energy_threshold=settings.stt_energy_threshold,
            ),
            decoder=decoder,
            stt_timeout_seconds=settings.voice_stt_timeout_seconds,
            stop_wait_seconds=settings.voice_stop_wait_seconds,
        )

    @property
    def receiver(self) -> VoiceReceiver:
        return self._receiver

    @property
    def is_active(self) -> bool:
        return self._receiver.state is not VoiceSessionState.DISCONNECTED

    # --- command plumbing ------------------------------------------------
    @staticmethod
    def is_command(content: str) -> bool:
        stripped = (content or "").strip()
        return stripped in (VOICE_COMMAND, VOICE_STOP_COMMAND)

    async def handle(self, bot, message) -> None:
        """Route a ``!voice`` / ``!voice_stop`` command."""
        if message.author.id != self._owner_id:
            reply_to = getattr(message, "channel", None)
            if reply_to is not None:
                await reply_to.send("This voice session is owner-only.")
            return

        stripped = (message.content or "").strip()
        if stripped == VOICE_STOP_COMMAND:
            await self._stop_session(message)
            return
        if stripped == VOICE_COMMAND:
            await self._start_session(bot, message)
            return

    # --- start -----------------------------------------------------------
    async def _start_session(self, bot, message) -> None:
        if not self._settings.voice_receive_enabled:
            await message.channel.send(
                "Voice input is disabled. Set VOICE_RECEIVE_ENABLED=true to use `!voice`."
            )
            return
        if self.is_active:
            await message.channel.send("Aylin is already listening in that voice channel.")
            return
        if self._starting:
            await message.channel.send("Aylin is already joining; one moment.")
            return
        if self._voice_manager.is_playing_audio:
            await message.channel.send("Aylin is mid-sentence; try in a moment.")
            return

        try:
            channel = await self._voice_manager.resolve_user_voice_channel(
                bot, self._owner_id, guild_hint=getattr(message, "guild", None)
            )
        except Exception as exc:
            logger.warning("[VOICE_SESSION_START_FAILED] %s", exc)
            await message.channel.send(str(exc))
            return

        self._starting = True
        try:
            try:
                connected = await self._voice_manager.connect_to_channel(bot, channel)
            except Exception as exc:
                logger.exception("[VOICE_SESSION_CONNECT_FAILED] %s", exc)
                await message.channel.send(f"Couldn't connect: {exc}")
                return
            if not connected:
                await message.channel.send("Couldn't connect to the voice channel.")
                return

            member = channel.guild.get_member(self._owner_id)
            self._guild = channel.guild
            self._username = str(member) if member else "Taha"
            self._display_name = member.display_name if member else "Taha"
            self._channel_id = channel.id
            self._reply_channel = message.channel

            try:
                self._receiver.attach(self._voice_manager.voice_client)
                self._receiver.channel_id = channel.id
                self._receiver.start()
            except Exception as exc:
                logger.exception("[VOICE_SESSION_RECEIVE_FAILED] %s", exc)
                await self._force_shutdown("receiver start failed")
                await message.channel.send(f"Couldn't start listening: {exc}")
                return

            self._stop_event.clear()
            self._watch_task = asyncio.get_running_loop().create_task(
                self._watch_connection(), name="voice-session-watch"
            )
            logger.info(
                "[VOICE_SESSION_STARTED] channel_id=%d channel=%s", channel.id, channel.name
            )
            await message.channel.send(
                f"Aylin is listening in **{channel.name}**. Speak, and she will answer by voice. "
                f"`!voice_stop` to end."
            )
        finally:
            self._starting = False

    # --- stop ------------------------------------------------------------
    async def _stop_session(self, message) -> None:
        if not self.is_active or self._stop_event.is_set():
            await message.channel.send("Aylin isn't listening right now.")
            return
        await self._force_shutdown("!voice_stop command")
        await message.channel.send("Stopped listening and disconnected.")

    async def _force_shutdown(self, reason: str) -> None:
        """Stop from any state: halt speech, stop intake, drop the connection."""
        self._stop_event.set()
        logger.info("[VOICE_SESSION_STOPPING] reason=%s", reason)
        try:
            await self._voice_manager.halt_playback()
        except Exception as exc:
            logger.warning("[VOICE_SESSION_HALT_FAILED] %s", exc)
        try:
            await self._receiver.stop()
        except Exception:
            logger.exception("[VOICE_SESSION_SHUTDOWN_RECEIVER_FAILED]")
        watch = self._watch_task
        self._watch_task = None
        if (
            watch is not None
            and not watch.done()
            and asyncio.current_task() is not watch
        ):
            watch.cancel()
            with suppress(asyncio.CancelledError):
                await watch
        try:
            await self._voice_manager.disconnect()
        except Exception as exc:
            logger.warning("[VOICE_SESSION_DISCONNECT_FAILED] %s", exc)
        logger.info("[VOICE_SESSION_STOPPED] reason=%s", reason)

    async def _watch_connection(self) -> None:
        """Cleanly end the session if the bot/user leaves voice.

        Note the check is *not* "is the receiver listening": while Aylin is
        thinking or speaking the receiver is legitimately in THINKING/SPEAKING,
        and that must not be mistaken for a dead session.
        """
        interval = self._settings.voice_session_watch_seconds
        while self.is_active:
            await asyncio.sleep(interval)
            if self._stop_event.is_set():
                return
            if not self._voice_manager.is_connected:
                await self._force_shutdown("connection lost")
                return
            member = None
            if self._guild is not None:
                member = self._guild.get_member(self._owner_id)
            in_channel = (
                member is not None
                and member.voice is not None
                and member.voice.channel is not None
                and member.voice.channel.id == self._channel_id
            )
            if not in_channel:
                await self._force_shutdown("owner left the voice channel")
                return

    # --- utterance handling ----------------------------------------------
    async def _on_utterance(self, utterance: SpeechUtterance) -> None:
        await self._run_turn(utterance)

    async def _run_turn(self, utterance: SpeechUtterance) -> None:
        """One full voice turn: brain, then a spoken reply."""
        if self._stop_event.is_set():
            return
        logger.info(
            "[VOICE_UTTERANCE] user_id=%d text=%r duration=%.2fs",
            utterance.user_id,
            utterance.text[:120],
            utterance.duration_seconds,
        )
        logger.info("[VOICE_THINKING] user_id=%d", utterance.user_id)
        self._turn_deadline = (
            asyncio.get_running_loop().time()
            + self._settings.voice_turn_timeout_seconds
        )

        response = await self._think(utterance)
        if response is None or self._stop_event.is_set():
            return
        text = getattr(response, "text", None) or ""
        text = text.strip()
        if not text:
            return
        await self._respond_by_voice(text, utterance)

    async def _think(self, utterance: SpeechUtterance):
        """Run the brain with a timeout, aborting as soon as stop is requested."""
        brain = asyncio.ensure_future(
            self._conversation.handle_message(
                user_id=utterance.user_id,
                username=self._username,
                display_name=self._display_name,
                content=utterance.text,
                channel_id=utterance.channel_id or self._channel_id,
                source="voice",
            )
        )
        stop_wait = asyncio.ensure_future(self._stop_event.wait())
        done, _pending = await asyncio.wait(
            {brain, stop_wait},
            timeout=self._settings.voice_llm_timeout_seconds,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if brain in done:
            stop_wait.cancel()
            with suppress(asyncio.CancelledError):
                await stop_wait
            try:
                return brain.result()
            except Exception:
                logger.exception("[VOICE_THINKING] brain error; keeping session alive")
                return None

        brain.cancel()
        with suppress(asyncio.CancelledError):
            await brain
        if not stop_wait.done():
            stop_wait.cancel()
            with suppress(asyncio.CancelledError):
                await stop_wait
        if self._stop_event.is_set():
            logger.info("[VOICE_THINKING] stopped mid-thought")
        else:
            logger.warning(
                "[VOICE_THINKING] brain timeout after %.0fs; keeping session alive",
                self._settings.voice_llm_timeout_seconds,
            )
        return None

    async def _respond_by_voice(
        self, text: str, utterance: SpeechUtterance
    ) -> None:
        """Synthesize and play, guarding against self-transcription + overruns."""
        loop = asyncio.get_running_loop()
        turn_remaining = (
            max(0.0, self._turn_deadline - loop.time())
            if self._turn_deadline is not None
            else None
        )
        tts_timeout = (
            min(self._settings.voice_tts_timeout_seconds, turn_remaining)
            if turn_remaining is not None
            else self._settings.voice_tts_timeout_seconds
        )

        logger.info(
            "[VOICE_TTS_START] user_id=%d chars=%d", utterance.user_id, len(text)
        )
        voice_response = None
        try:
            voice_response = await asyncio.wait_for(
                self._voice_provider.synthesize(VoiceRequest(text=text)),
                timeout=tts_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning("[VOICE_TTS_END] synthesis timed out after %.0fs", tts_timeout)
            if not self._stop_event.is_set():
                await self._text_fallback(text)
            return
        except Exception:
            logger.exception("[VOICE_SESSION_TTS_FAILED] falling back to text reply")
            if not self._stop_event.is_set():
                await self._text_fallback(text)
            return

        if voice_response is None or not getattr(voice_response, "audio_path", None):
            logger.error("[VOICE_SESSION_TTS_FAILED] provider returned nothing")
            if not self._stop_event.is_set():
                await self._text_fallback(text)
            return
        logger.info(
            "[VOICE_TTS_END] provider=%s duration=%.2fs",
            voice_response.provider,
            voice_response.duration_seconds,
        )

        if self._stop_event.is_set():
            return

        self._receiver.begin_speaking()
        try:
            played = await self._play_with_turn_budget(voice_response)
            if not played:
                logger.error("[VOICE_SESSION_PLAYBACK_FAILED]")
                if not self._stop_event.is_set():
                    await self._text_fallback(text)
        finally:
            try:
                await self._voice_manager.cleanup_audio(voice_response)
            except Exception as exc:
                logger.warning("[VOICE_SESSION_CLEANUP_FAILED] %s", exc)
            finally:
                self._receiver.end_speaking()

    async def _play_with_turn_budget(self, voice_response) -> bool:
        """Play audio, truncating it if the whole turn runs past its budget."""
        loop = asyncio.get_running_loop()
        remaining = (
            max(0.0, self._turn_deadline - loop.time())
            if self._turn_deadline is not None
            else 0.0
        )
        if remaining <= 0:
            logger.warning("[VOICE_TURN_TIMEOUT] no turn budget left for playback")
            return True
        try:
            return await asyncio.wait_for(
                self._voice_manager.play_audio(voice_response), timeout=remaining
            )
        except asyncio.TimeoutError:
            logger.warning("[VOICE_TURN_TIMEOUT] halting playback; audio truncated")
            await self._voice_manager.halt_playback()
            return True

    async def _text_fallback(self, text: str) -> None:
        if self._reply_channel is not None:
            try:
                await self._reply_channel.send(text)
            except Exception as exc:
                logger.warning("[VOICE_SESSION_TEXT_FALLBACK_FAILED] %s", exc)

    async def close(self) -> None:
        """Shutdown hook called from main process teardown."""
        if self.is_active:
            await self._force_shutdown("application shutdown")
        await self._stt_provider.close()


__all__ = ["VoiceSession", "build_stt_provider"]