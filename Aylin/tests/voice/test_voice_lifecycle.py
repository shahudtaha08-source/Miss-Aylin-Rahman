"""Phase 4B: conversational voice lifecycle and reliability.

These tests exercise the *behavioral* contract on top of the Phase 4A
architecture, fully offline:

- explicit state machine turns and stop-from-any-state
- turn serialization (a second capture is locked out while transcribing)
- per-step timeouts (STT / brain / TTS / playback) keep the session alive
- a stop halts playback before the connection is dropped
- the connection watcher no longer mistakes THINKING/SPEAKING for a dead session
- metadata/source and no-duplicate invariants of the voice pipeline
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.voice.fakes import (  # noqa: E402
    FakeBot,
    FakeChannel,
    FakeGuild,
    FakeMember,
    FakeMessage,
    FakeVoiceChannel,
    FakeVoiceManager,
    FakeVoiceProvider,
    write_wav,
)
from tests.voice.test_voice_receive import (  # noqa: E402
    OWNER_ID,
    SSRC_OWNER,
    FakeConversation,
    FakeFrameDecoder,
    FakeVoiceClient,
    UtteranceCollector,
    feed_utterance,
)

from bot.voice_session import VOICE_COMMAND, VOICE_STOP_COMMAND, VoiceSession  # noqa: E402
from voice.interface import VoiceRequest, VoiceResponse  # noqa: E402
from voice.receiver import VoiceReceiver, VoiceSessionState  # noqa: E402
from voice.stt import FakeSpeechToTextProvider  # noqa: E402
from voice.vad import EnergyVAD  # noqa: E402


def make_settings(**overrides) -> SimpleNamespace:
    """Build a settings namespace the session needs, mirroring FakeSettings."""
    base = dict(
        discord_owner_id=OWNER_ID,
        voice_receive_enabled=True,
        stt_min_speech_seconds=0.05,
        stt_silence_seconds=0.1,
        stt_max_utterance_seconds=2.0,
        stt_energy_threshold=500.0,
        voice_session_watch_seconds=60.0,
        voice_stt_timeout_seconds=60.0,
        voice_llm_timeout_seconds=120.0,
        voice_tts_timeout_seconds=120.0,
        voice_turn_timeout_seconds=300.0,
        voice_stop_wait_seconds=30.0,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


# --------------------------------------------------------------------------
# Deterministic fakes for gating/slowing each pipeline stage
# --------------------------------------------------------------------------
class GatedStt(FakeSpeechToTextProvider):
    """STT that reports "started" and then blocks until released."""

    def __init__(self, transcript: str = "hello aylin") -> None:
        super().__init__(transcript=transcript)
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def transcribe(self, pcm: bytes, sample_rate: int):
        self.calls.append((pcm, sample_rate))
        self.started.set()
        await self.release.wait()
        if self.raises is not None:
            raise self.raises
        if not self.available_flag:
            return None
        return self.transcript


class GatedConversation:
    """Brain that reports "started" and then blocks until released."""

    def __init__(self, reply: str = "understood") -> None:
        self.reply = reply
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = []

    async def handle_message(self, **kwargs):
        self.calls.append(kwargs)
        self.started.set()
        await self.release.wait()
        return SimpleNamespace(text=self.reply)


class BlockingProvider(FakeVoiceProvider):
    """TTS that reports "started" and then blocks until released."""

    def __init__(self, audio_path: Path) -> None:
        super().__init__(audio_path=audio_path)
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        self.requests.append(request)
        self.started.set()
        await self.release.wait()
        return VoiceResponse(
            audio_path=self.audio_path,
            duration_seconds=1.5,
            provider="chatterbox",
        )


class HaltAwareVoiceManager(FakeVoiceManager):
    """Playback blocks until ``halt_playback`` releases it (mirrors reality)."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.play_release = asyncio.Event()

    async def play_audio(self, voice_response):
        self.calls.append("play")
        if self.play_raises is not None:
            raise self.play_raises
        await self.play_release.wait()
        return self.play_ok

    async def halt_playback(self):
        self.calls.append("halt_playback")
        self.play_release.set()


class BlockingConnectManager(FakeVoiceManager):
    """``!voice`` connect blocks until the test lets it through."""

    def __init__(self, channel) -> None:
        super().__init__(channel=channel)
        self.connecting = asyncio.Event()
        self.can_connect = asyncio.Event()

    async def connect_to_channel(self, bot, voice_channel):
        self.calls.append("connect")
        self.connecting.set()
        await self.can_connect.wait()
        return True


class PlayingManager(FakeVoiceManager):
    @property
    def is_playing_audio(self) -> bool:
        return True


# --------------------------------------------------------------------------
# Session test harness
# --------------------------------------------------------------------------
class _LifecycleSessionBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.channel = FakeChannel()
        self.bot = FakeBot()
        self.session = None

    async def asyncTearDown(self):
        if self.session is not None:
            await self.session.close()
        self._tmp.cleanup()

    def build(
        self,
        *,
        settings=None,
        transcript: str = "kya haal hai",
        reply: str = "theek hoon",
        vm=None,
        provider=None,
        conversation=None,
        stt=None,
    ) -> VoiceSession:
        self.settings = settings or make_settings()
        self.vm = vm or FakeVoiceManager(channel=FakeVoiceChannel())
        self.vm.voice_client = FakeVoiceClient(ssrc=SSRC_OWNER)
        self.provider = provider or FakeVoiceProvider(
            audio_path=write_wav(self.tmp_path / "reply.wav")
        )
        self.conversation = conversation or FakeConversation(reply=reply)
        self.session = VoiceSession(
            settings=self.settings,
            voice_manager=self.vm,
            voice_provider=self.provider,
            conversation_manager=self.conversation,
            stt_provider=stt or FakeSpeechToTextProvider(transcript=transcript),
            decoder=FakeFrameDecoder(),
        )
        return self.session

    def message(self, content: str, author_id: int = OWNER_ID) -> FakeMessage:
        return FakeMessage(author_id, content, self.channel)

    async def start_session(self) -> None:
        await self.session.handle(self.bot, self.message(VOICE_COMMAND))

    async def wait_for(self, predicate, timeout: float = 5.0) -> None:
        for _ in range(int(timeout * 50)):
            if predicate():
                return
            await asyncio.sleep(0.02)
        raise AssertionError("condition not reached in time")


# --------------------------------------------------------------------------
# State machine: turn serialization and stop-from-any-state
# --------------------------------------------------------------------------
class TurnSerializationTests(unittest.IsolatedAsyncioTestCase):
    async def test_second_utterance_is_locked_out_while_transcribing(self):
        stt = GatedStt()
        collector = UtteranceCollector()
        recv = VoiceReceiver(
            owner_id=OWNER_ID,
            stt_provider=stt,
            on_utterance=collector,
            vad=EnergyVAD(
                sample_rate=16000,
                min_speech_seconds=0.05,
                silence_seconds=0.05,
                max_utterance_seconds=1.0,
                energy_threshold=500.0,
            ),
            decoder=FakeFrameDecoder(),
        )
        recv.attach(FakeVoiceClient())
        recv.start()
        try:
            feed_utterance(recv)
            await asyncio.wait_for(stt.started.wait(), timeout=10)
            self.assertIs(recv.state, VoiceSessionState.TRANSCRIBING)

            calls_before = len(stt.calls)
            feed_utterance(recv)
            await asyncio.sleep(0.05)
            self.assertEqual(
                len(stt.calls),
                calls_before,
                "audio arriving mid-transcription must be dropped",
            )

            stt.release.set()
            await asyncio.wait_for(collector.event.wait(), timeout=10)
            self.assertEqual(len(collector.utterances), 1)
            self.assertTrue(recv.is_listening)
        finally:
            stt.release.set()
            await recv.stop()

    async def test_stop_during_transcribing_discards_utterance(self):
        stt = GatedStt()
        collector = UtteranceCollector()
        recv = VoiceReceiver(
            owner_id=OWNER_ID,
            stt_provider=stt,
            on_utterance=collector,
            vad=EnergyVAD(
                sample_rate=16000,
                min_speech_seconds=0.05,
                silence_seconds=0.05,
                max_utterance_seconds=1.0,
                energy_threshold=500.0,
            ),
            decoder=FakeFrameDecoder(),
            stt_timeout_seconds=0.1,
            stop_wait_seconds=5.0,
        )
        recv.attach(FakeVoiceClient())
        recv.start()
        try:
            feed_utterance(recv)
            await asyncio.wait_for(stt.started.wait(), timeout=10)
            await recv.stop()
            # Even if the gate were released, the utterance was abandoned.
            stt.release.set()
            await asyncio.sleep(0.05)
            self.assertEqual(collector.utterances, [])
            self.assertIs(recv.state, VoiceSessionState.DISCONNECTED)
            self.assertIsNone(recv._task)
        finally:
            stt.release.set()
            await recv.stop()

    async def test_speaking_state_transitions_then_returns_to_listening(self):
        collector = UtteranceCollector()
        recv = VoiceReceiver(
            owner_id=OWNER_ID,
            stt_provider=FakeSpeechToTextProvider(),
            on_utterance=collector,
            vad=EnergyVAD(
                sample_rate=16000,
                min_speech_seconds=0.05,
                silence_seconds=0.05,
                max_utterance_seconds=1.0,
                energy_threshold=500.0,
            ),
            decoder=FakeFrameDecoder(),
        )
        recv.attach(FakeVoiceClient())
        recv.start()
        try:
            self.assertTrue(recv.is_listening)
            recv.begin_speaking()
            self.assertIs(recv.state, VoiceSessionState.SPEAKING)
            recv.end_speaking()
            self.assertTrue(recv.is_listening)
        finally:
            await recv.stop()


# --------------------------------------------------------------------------
# VoiceSession: stop-from-any-state
# --------------------------------------------------------------------------
class StopFromAnyStateTests(_LifecycleSessionBase):
    async def test_stop_while_thinking_does_not_speak(self):
        conv = GatedConversation(reply="should never play")
        session = self.build(
            conversation=conv, settings=make_settings(voice_llm_timeout_seconds=30.0)
        )
        await self.start_session()
        feed_utterance(session.receiver)
        await asyncio.wait_for(conv.started.wait(), timeout=10)
        self.assertIs(session.receiver.state, VoiceSessionState.THINKING)

        await session._force_shutdown("test stop mid-thought")

        self.assertEqual(self.provider.requests, [])
        self.assertNotIn("play", self.vm.calls)
        self.assertFalse(session.is_active)
        self.assertIs(session.receiver.state, VoiceSessionState.DISCONNECTED)

    async def test_stop_command_during_thinking(self):
        conv = GatedConversation(reply="never")
        session = self.build(
            conversation=conv, settings=make_settings(voice_llm_timeout_seconds=30.0)
        )
        await self.start_session()
        feed_utterance(session.receiver)
        await asyncio.wait_for(conv.started.wait(), timeout=10)

        await session.handle(self.bot, self.message(VOICE_STOP_COMMAND))

        self.assertEqual(self.channel.last_message, "Stopped listening and disconnected.")
        self.assertFalse(session.is_active)
        self.assertEqual(self.provider.requests, [])

    async def test_stop_during_speaking_halts_playback_before_disconnect(self):
        vm = HaltAwareVoiceManager(channel=FakeVoiceChannel())
        vm.voice_client = FakeVoiceClient()
        session = self.build(vm=vm, reply="a long spoken reply")
        await self.start_session()
        feed_utterance(session.receiver)
        await self.wait_for(lambda: "play" in self.vm.calls)
        self.assertIs(session.receiver.state, VoiceSessionState.SPEAKING)

        await session._force_shutdown("test stop mid-speech")

        self.assertIn("halt_playback", self.vm.calls)
        self.assertLess(
            self.vm.calls.index("halt_playback"),
            self.vm.calls.index("disconnect"),
            "playback must be halted before the connection drops",
        )
        self.assertFalse(session.is_active)
        self.assertIs(session.receiver.state, VoiceSessionState.DISCONNECTED)

    async def test_stop_sequence_calls_halt_playback_before_disconnect(self):
        session = self.build()
        await self.start_session()
        await session._force_shutdown("test")
        self.assertIn("halt_playback", self.vm.calls)
        self.assertLess(
            self.vm.calls.index("halt_playback"),
            self.vm.calls.index("disconnect"),
        )
        self.assertFalse(session.is_active)

    async def test_double_stop_is_safe_and_idempotent(self):
        session = self.build()
        await self.start_session()
        await session._force_shutdown("first")
        await session._force_shutdown("second")
        self.assertFalse(session.is_active)

    async def test_stop_logs_stopping_markers(self):
        session = self.build()
        await self.start_session()
        with self.assertLogs("aylin.bot.voice_session", level="INFO") as logs:
            await session._force_shutdown("marker test")
        joined = "\n".join(logs.output)
        self.assertIn("[VOICE_SESSION_STOPPING]", joined)
        self.assertIn("[VOICE_SESSION_STOPPED]", joined)


# --------------------------------------------------------------------------
# Timeouts keep the session alive
# --------------------------------------------------------------------------
class TimeoutBehaviourTests(_LifecycleSessionBase):
    async def test_stt_timeout_keeps_session_listening(self):
        stt = GatedStt()
        session = self.build(
            stt=stt,
            settings=make_settings(voice_stt_timeout_seconds=0.05),
            transcript="will not matter",
        )
        await self.start_session()
        feed_utterance(session.receiver)
        await asyncio.wait_for(stt.started.wait(), timeout=10)
        await self.wait_for(lambda: session.receiver.is_listening)
        self.assertEqual(self.conversation.calls, [])
        self.assertTrue(session.is_active)

    async def test_llm_timeout_keeps_session_listening(self):
        conv = GatedConversation(reply="never")
        session = self.build(
            conversation=conv, settings=make_settings(voice_llm_timeout_seconds=0.05)
        )
        await self.start_session()
        feed_utterance(session.receiver)
        await asyncio.wait_for(conv.started.wait(), timeout=10)
        await self.wait_for(lambda: session.receiver.is_listening)
        self.assertEqual(self.provider.requests, [])
        self.assertTrue(session.is_active)

    async def test_brain_failure_keeps_session_listening(self):
        class BoomConversation(GatedConversation):
            async def handle_message(self, **kwargs):
                self.calls.append(kwargs)
                raise RuntimeError("brain blew up")

        session = self.build(conversation=BoomConversation())
        await self.start_session()
        feed_utterance(session.receiver)
        await self.wait_for(
            lambda: session.receiver.is_listening and len(self.conversation.calls) == 1
        )
        self.assertEqual(self.provider.requests, [])

    async def test_tts_timeout_falls_back_to_text(self):
        provider = BlockingProvider(audio_path=write_wav(self.tmp_path / "blocked.wav"))
        session = self.build(
            provider=provider,
            reply="main bol nahi payi, text me keh rahi hun",
            settings=make_settings(voice_tts_timeout_seconds=0.05),
        )
        await self.start_session()
        feed_utterance(session.receiver)
        await asyncio.wait_for(provider.started.wait(), timeout=10)
        await self.wait_for(
            lambda: "main bol nahi payi, text me keh rahi hun" in self.channel.sent
        )
        self.assertNotIn("play", self.vm.calls)
        self.assertNotIn(
            "cleanup", self.vm.calls, "a synthesis that timed out produced no audio"
        )
        self.assertTrue(session.receiver.is_listening)

    async def test_turn_timeout_halts_playback_but_session_survives(self):
        vm = HaltAwareVoiceManager(channel=FakeVoiceChannel())
        vm.voice_client = FakeVoiceClient()
        session = self.build(
            vm=vm,
            reply="a reply far too long to finish",
            settings=make_settings(voice_turn_timeout_seconds=0.15),
        )
        await self.start_session()
        feed_utterance(session.receiver)
        await self.wait_for(lambda: "play" in self.vm.calls)
        await self.wait_for(lambda: "halt_playback" in self.vm.calls)
        self.assertLess(
            self.vm.calls.index("halt_playback"),
            self.vm.calls.index("cleanup"),
            "halt lands before the audio cleanup",
        )
        self.assertTrue(session.receiver.is_listening, "session returns to listening")


# --------------------------------------------------------------------------
# Empty / low-quality transcripts and single-turn invariants
# --------------------------------------------------------------------------
class UtteranceQualityTests(_LifecycleSessionBase):
    async def test_whitespace_transcript_is_ignored(self):
        session = self.build(transcript="   ")
        await self.start_session()
        feed_utterance(session.receiver)
        await self.wait_for(lambda: session.receiver.is_listening)
        self.assertEqual(self.conversation.calls, [])
        self.assertEqual(self.provider.requests, [])

    async def test_playback_failure_falls_back_to_text(self):
        vm = FakeVoiceManager(channel=FakeVoiceChannel(), play_ok=False)
        vm.voice_client = FakeVoiceClient()
        session = self.build(vm=vm, reply="audio failed, so here is text")
        await self.start_session()
        feed_utterance(session.receiver)
        await self.wait_for(lambda: "audio failed, so here is text" in self.channel.sent)
        self.assertIn("cleanup", self.vm.calls)
        self.assertTrue(session.receiver.is_listening)

    async def test_empty_reply_produces_no_spoken_or_text_message(self):
        session = self.build(reply="   ")
        await self.start_session()
        feed_utterance(session.receiver)
        await self.wait_for(lambda: len(self.conversation.calls) == 1)
        await self.wait_for(lambda: session.receiver.is_listening)
        self.assertEqual(self.provider.requests, [])
        self.assertNotIn("play", self.vm.calls)
        self.assertTrue(session.receiver.is_listening)

    async def test_single_utterance_single_turn_no_duplicates(self):
        session = self.build(reply="one reply only")
        await self.start_session()
        feed_utterance(session.receiver)
        await self.wait_for(lambda: "play" in self.vm.calls)
        self.assertEqual(len(self.conversation.calls), 1)
        self.assertEqual(len(self.provider.requests), 1)
        self.assertEqual(self.vm.calls.count("play"), 1)
        self.assertEqual(self.vm.calls.count("cleanup"), 1)
        self.assertTrue(session.receiver.is_listening)


# --------------------------------------------------------------------------
# Command guards
# --------------------------------------------------------------------------
class SessionCommandGuardTests(_LifecycleSessionBase):
    async def test_duplicate_voice_start_rejected_while_active(self):
        session = self.build()
        await self.start_session()
        self.assertEqual(self.vm.calls.count("connect"), 1)
        await session.handle(self.bot, self.message(VOICE_COMMAND))
        self.assertIn("already listening", self.channel.last_message)
        self.assertEqual(self.vm.calls.count("connect"), 1)

    async def test_concurrent_start_is_blocked_by_starting_flag(self):
        vm = BlockingConnectManager(channel=FakeVoiceChannel())
        vm.voice_client = FakeVoiceClient()
        session = self.build(vm=vm)
        task = asyncio.create_task(
            session.handle(self.bot, self.message(VOICE_COMMAND))
        )
        await asyncio.wait_for(vm.connecting.wait(), timeout=10)
        await session.handle(self.bot, self.message(VOICE_COMMAND))
        self.assertIn("already joining", self.channel.last_message)
        vm.can_connect.set()
        await task
        self.assertTrue(session.is_active)

    async def test_start_rejected_while_mid_sentence(self):
        session = self.build(vm=PlayingManager(channel=FakeVoiceChannel()))
        await session.handle(self.bot, self.message(VOICE_COMMAND))
        self.assertIn("mid-sentence", self.channel.last_message)
        self.assertEqual(self.vm.calls, [])

    async def test_voice_stop_when_inactive_replies(self):
        session = self.build()
        await session.handle(self.bot, self.message(VOICE_STOP_COMMAND))
        self.assertEqual(self.channel.last_message, "Aylin isn't listening right now.")
        self.assertEqual(self.vm.calls, [], "inactive stop must not touch the voice manager")


# --------------------------------------------------------------------------
# Connection watcher (regression: must not treat THINKING as a dead session)
# --------------------------------------------------------------------------
class ConnectionWatcherTests(_LifecycleSessionBase):
    def make_ring(self):
        channel = FakeVoiceChannel()
        ring_member = FakeMember(channel)
        channel.guild = FakeGuild(ring_member)
        vm = FakeVoiceManager(channel=channel)
        vm.voice_client = FakeVoiceClient(ssrc=SSRC_OWNER)
        return channel, ring_member, vm

    async def test_watcher_survives_thinking(self):
        channel, _ring_member, vm = self.make_ring()
        conv = GatedConversation(reply="still here")
        session = self.build(
            vm=vm,
            conversation=conv,
            settings=make_settings(
                voice_session_watch_seconds=0.05, voice_llm_timeout_seconds=5.0
            ),
        )
        await self.start_session()
        feed_utterance(session.receiver)
        await asyncio.wait_for(conv.started.wait(), timeout=10)
        self.assertIs(session.receiver.state, VoiceSessionState.THINKING)

        await asyncio.sleep(0.25)  # several watch intervals while brain is gated

        self.assertTrue(session.is_active, "watcher must not kill THINKING sessions")
        self.assertIs(session.receiver.state, VoiceSessionState.THINKING)

        conv.release.set()
        await self.wait_for(lambda: session.receiver.is_listening)
        self.assertEqual(self.vm.calls.count("disconnect"), 0)
        self.assertTrue(session.is_active)

    async def test_watcher_shuts_down_when_owner_leaves_channel(self):
        channel, ring_member, vm = self.make_ring()
        session = self.build(vm=vm, settings=make_settings(voice_session_watch_seconds=0.05))
        await self.start_session()
        self.assertTrue(session.is_active)

        ring_member.voice.channel = None
        await self.wait_for(lambda: not session.is_active)
        self.assertIn("disconnect", self.vm.calls)
        self.assertIs(session.receiver.state, VoiceSessionState.DISCONNECTED)


if __name__ == "__main__":
    unittest.main()