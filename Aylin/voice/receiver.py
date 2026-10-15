"""Discord voice receive component: RTP -> decrypt -> Opus decode -> VAD -> STT.

The socket-reader thread inside ``VoiceConnectionState`` hands every inbound UDP
datagram to ``handle_datagram``, which (in LISTENING state only) parses, decrypts,
decodes to 16 kHz mono PCM, and feeds the silence segmenter. Finalized utterances
go to the event loop, get transcribed, and are delivered to the utterance handler
as ``SpeechUtterance`` objects.

Half-duplex by design: while Aylin is speaking (SPEAKING state) or thinking /
transcribing, inbound audio is dropped so Aylin's own playback can never become
user input.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from enum import Enum
from typing import Awaitable, Callable, Optional

from voice.packet import PacketDecryptor, is_audio_payload_type, parse_rtp
from voice.vad import EnergyVAD, SpeechSegment

logger = logging.getLogger("aylin.voice.receiver")


class VoiceSessionState(Enum):
    """Session lifecycle. Only prevents invalid concurrent operations."""

    DISCONNECTED = "disconnected"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"
    SPEAKING = "speaking"
    STOPPING = "stopping"


@dataclass
class SpeechUtterance:
    """A transcribed, finalized utterance from the owner (or another speaker)."""

    text: str
    user_id: int
    duration_seconds: float
    channel_id: Optional[int] = None


UtteranceHandler = Callable[[SpeechUtterance], Awaitable[None]]


class OpusFrameDecoder:
    """Thin wrapper over discord.py's opus Decoder (48 kHz stereo -> PCM)."""

    def __init__(self) -> None:
        self._decoder = None
        self._reported_missing = False

    def decode(self, frame: bytes) -> Optional[bytes]:
        import discord.opus as opus

        if self._decoder is None:
            if not opus.is_loaded() and not opus._load_default():
                if not self._reported_missing:
                    self._reported_missing = True
                    logger.warning(
                        "[OPUS_NOT_LOADED] libopus unavailable — dropping received audio"
                    )
                return None
            self._decoder = opus.Decoder()
        try:
            return self._decoder.decode(frame)
        except Exception as exc:
            logger.debug("[OPUS_DECODE_FAIL] %s", exc)
            return None


class VoiceReceiver:
    """Owns audio intake for the current voice session."""

    def __init__(
        self,
        *,
        owner_id: int,
        stt_provider,
        on_utterance: Optional[UtteranceHandler] = None,
        sample_rate: int = 16000,
        vad: Optional[EnergyVAD] = None,
        loop: Optional[asyncio.AbstractEventLoop] = None,
        decoder=None,
        stt_timeout_seconds: float = 60.0,
        stop_wait_seconds: float = 30.0,
    ) -> None:
        self._owner_id = owner_id
        self._stt = stt_provider
        self._on_utterance = on_utterance
        self._sample_rate = sample_rate
        self._vad = vad or EnergyVAD(sample_rate=sample_rate)
        self._loop = loop
        self._voice_client = None
        self._decryptor: Optional[PacketDecryptor] = None
        self._decoder = decoder or OpusFrameDecoder()
        self._queue: asyncio.Queue = asyncio.Queue()
        self._task: Optional[asyncio.Task] = None
        self.channel_id: Optional[int] = None
        self._state = VoiceSessionState.DISCONNECTED
        self._stop_event: asyncio.Event = asyncio.Event()
        self._stt_timeout_seconds = stt_timeout_seconds
        self._stop_wait_seconds = stop_wait_seconds

    @property
    def state(self) -> VoiceSessionState:
        return self._state

    @property
    def is_listening(self) -> bool:
        return self._state is VoiceSessionState.LISTENING

    @property
    def is_stopping(self) -> bool:
        return self._state is VoiceSessionState.STOPPING

    def request_stop(self) -> None:
        """Ask for a graceful stop; the caller then awaits ``stop()``."""
        self._stop_event.set()

    def _transition(self, to: VoiceSessionState, *, via) -> None:
        """Move the state machine, logging map violations instead of silently
        accepting them. ``via`` is an iterable of the only allowed source states.
        """
        if self._state in via:
            previous = self._state
            self._state = to
            logger.info("[VOICE_STATE] %s -> %s", previous.value, to.value)
        elif self._state is to:
            return
        else:
            logger.warning(
                "[VOICE_STATE] blocked %s -> %s (allowed from %s)",
                self._state.value,
                to.value,
                ", ".join(s.value for s in via),
            )

    def set_utterance_handler(self, handler: UtteranceHandler) -> None:
        self._on_utterance = handler

    def attach(self, voice_client) -> None:
        """Register the datagram callback on the underlying voice connection."""
        if self._voice_client is not None:
            raise RuntimeError("receiver already attached to a voice client")
        state = getattr(voice_client, "_connection", None)
        if state is None or not hasattr(state, "add_socket_listener"):
            raise TypeError("voice_client exposes no socket listener hook")
        self._voice_client = voice_client
        self._decryptor = PacketDecryptor(voice_client, owner_user_id=self._owner_id)
        state.add_socket_listener(self.handle_datagram)
        logger.info("[VOICE_RECEIVER_ATTACHED] ssrc=%s", getattr(voice_client, "ssrc", None))

    def detach(self) -> None:
        if self._voice_client is not None:
            state = getattr(self._voice_client, "_connection", None)
            if state is not None and hasattr(state, "remove_socket_listener"):
                try:
                    state.remove_socket_listener(self.handle_datagram)
                except Exception as exc:
                    logger.warning("[VOICE_RECEIVER_DETACH_FAIL] %s", exc)
            self._voice_client = None
        self._decryptor = None

    def start(self) -> None:
        """Begin listening on an attached voice client."""
        if self._voice_client is None:
            raise RuntimeError("receiver not attached")
        if self._state is not VoiceSessionState.DISCONNECTED:
            return
        self._stop_event = asyncio.Event()
        self._loop = self._loop or asyncio.get_running_loop()
        self._task = self._loop.create_task(self._consume(), name="voice-receiver")
        self._state = VoiceSessionState.LISTENING
        logger.info("[VOICE_RECEIVER_STARTED] listening")

    async def stop(self) -> None:
        """Discard any partial speech, stop transcription, detach.

        Deliberately does **not** flush an in-progress VAD utterance: once a
        stop is requested the capture is abandoned so a ``!voice_stop`` mid-word
        can never deliver a half-thought to the brain.
        """
        if self._state is VoiceSessionState.DISCONNECTED and self._task is None:
            return
        self._stop_event.set()
        self._state = VoiceSessionState.STOPPING
        self._queue.put_nowait(None)
        if self._task is not None and not self._task.done():
            try:
                await asyncio.wait_for(
                    asyncio.shield(self._task), timeout=self._stop_wait_seconds
                )
            except (asyncio.TimeoutError, asyncio.CancelledError):
                logger.warning("[VOICE_RECEIVER_STOP_TIMEOUT] cancelling consumer")
                self._task.cancel()
        self._task = None
        self.detach()
        self._vad.reset()
        # The consumer may have moved state around while draining; the session
        # is over, so clamp it.
        self._state = VoiceSessionState.DISCONNECTED
        logger.info("[VOICE_RECEIVER_STOPPED]")

    # --- half-duplex playback guard ---------------------------------------
    def begin_speaking(self) -> None:
        """Enter SPEAKING: inbound audio is ignored until ``end_speaking``."""
        if self._stop_event.is_set():
            return
        self._transition(VoiceSessionState.SPEAKING, via=(VoiceSessionState.LISTENING, VoiceSessionState.THINKING))
        if self._state is VoiceSessionState.SPEAKING:
            self._vad.reset()

    def end_speaking(self) -> None:
        if self._state is VoiceSessionState.SPEAKING:
            target = (
                VoiceSessionState.STOPPING
                if self._stop_event.is_set()
                else VoiceSessionState.LISTENING
            )
            self._transition(target, via=(VoiceSessionState.SPEAKING,))
            self._vad.reset()

    # --- datagram intake (socket-reader thread) ---------------------------
    def handle_datagram(self, data: bytes) -> None:
        """Entry point invoked by the socket reader thread per inbound datagram."""
        if self._state is not VoiceSessionState.LISTENING:
            return
        packet = parse_rtp(data)
        if packet is None or not is_audio_payload_type(packet.payload_type):
            return
        own_ssrc = getattr(self._voice_client, "ssrc", None)
        if own_ssrc is not None and packet.ssrc == own_ssrc:
            return  # Aylin's own playback echo
        if self._decryptor is None:
            return
        decrypted = self._decryptor.decrypt(data)
        if decrypted is None:
            logger.debug("[VOICE_DROP] undecryptable packet ssrc=%s", packet.ssrc)
            return
        _, opus_payload = decrypted
        pcm48 = self._decoder.decode(opus_payload)
        if pcm48 is None:
            return
        pcm16 = _to_mono_16k(pcm48)
        segment = self._vad.feed(pcm16)
        if segment is not None and self._loop is not None:
            # Lock out a second capture immediately: the finalized segment is
            # queued under TRANSCRIBING so new inbound audio is dropped while
            # this one is being transcribed.
            self._transition(
                VoiceSessionState.TRANSCRIBING,
                via=(VoiceSessionState.LISTENING,),
            )
            logger.info(
                "[VAD_FINALIZED] speech=%.2fs silence=%.2fs ssrc=%s",
                segment.speech_seconds,
                segment.silence_seconds,
                packet.ssrc,
            )
            self._loop.call_soon_threadsafe(self._queue.put_nowait, segment)

    # --- transcription (event loop) ---------------------------------------
    async def _consume(self) -> None:
        while True:
            segment = await self._queue.get()
            if segment is None:
                return
            await self._process_segment(segment)

    async def _process_segment(self, segment: SpeechSegment) -> None:
        if self._state is VoiceSessionState.LISTENING:
            self._transition(VoiceSessionState.TRANSCRIBING, via=(VoiceSessionState.LISTENING,))
        elif self._state is not VoiceSessionState.TRANSCRIBING:
            # A stop landed between finalize and this task running.
            self._vad.reset()
            return

        if self._stop_event.is_set():
            self._transition(VoiceSessionState.STOPPING, via=(VoiceSessionState.TRANSCRIBING,))
            self._vad.reset()
            return

        try:
            text = await asyncio.wait_for(
                self._stt.transcribe(segment.pcm, self._sample_rate),
                timeout=self._stt_timeout_seconds,
            )
        except asyncio.TimeoutError:
            logger.warning("[STT_TIMEOUT] utterance dropped after %.0fs", self._stt_timeout_seconds)
            text = None
        except Exception:
            logger.exception("[STT_UNHANDLED_ERROR] utterance dropped")
            text = None

        if self._stop_event.is_set():
            self._transition(
                VoiceSessionState.STOPPING, via=(VoiceSessionState.TRANSCRIBING,)
            )
            self._vad.reset()
            return

        if not text or not text.strip():
            logger.info("[STT_EMPTY] finalized speech decoded to nothing")
            self._transition(VoiceSessionState.LISTENING, via=(VoiceSessionState.TRANSCRIBING,))
            self._vad.reset()
            return

        utterance = SpeechUtterance(
            text=text,
            user_id=self._owner_id,
            duration_seconds=segment.duration_seconds,
            channel_id=self.channel_id,
        )
        self._transition(VoiceSessionState.THINKING, via=(VoiceSessionState.TRANSCRIBING,))
        try:
            if self._on_utterance is not None:
                await self._on_utterance(utterance)
        except Exception:
            logger.exception("[UTTERANCE_HANDLER_FAILED]")
        finally:
            if self._state is VoiceSessionState.THINKING:
                target = (
                    VoiceSessionState.STOPPING
                    if self._stop_event.is_set()
                    else VoiceSessionState.LISTENING
                )
                self._transition(target, via=(VoiceSessionState.THINKING,))
                self._vad.reset()


def _to_mono_16k(pcm48_stereo: bytes) -> bytes:
    """Downmix interleaved stereo 48 kHz int16 -> mono 16 kHz int16."""
    import array as _array

    mono = _array.array("h")
    values = _array.array("h")
    values.frombytes(pcm48_stereo)
    for i in range(0, len(values) - 1, 2):
        mono.append((values[i] + values[i + 1]) // 2)
    decimated = _array.array("h", mono[::3])
    return decimated.tobytes()


__all__ = ["OpusFrameDecoder", "SpeechUtterance", "VoiceReceiver", "VoiceSessionState"]