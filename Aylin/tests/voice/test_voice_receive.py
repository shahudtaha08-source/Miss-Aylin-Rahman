"""Tests for the two-way voice "ears": RTP receive, VAD, STT, receiver, session.

Everything runs fully offline: Discord audio, libopus, and faster-whisper are
replaced by fakes. The transport-encryption helpers mirror the layout discord.py
uses on the send side (12-byte header, then ciphertext with mode-specific
nonce/counter), so decrypt round-trips are meaningful.
"""

from __future__ import annotations

import asyncio
import math
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.voice.fakes import (  # noqa: E402
    FakeBot,
    FakeChannel,
    FakeMessage,
    FakeVoiceChannel,
    FakeVoiceManager,
    FakeVoiceProvider,
    write_wav,
)

from bot.voice_session import VOICE_COMMAND, VOICE_STOP_COMMAND, VoiceSession  # noqa: E402
from memory.manager import MemoryManager  # noqa: E402
from memory.short_term import ShortTermMemory  # noqa: E402
from voice.packet import (  # noqa: E402
    PacketDecryptor,
    is_audio_payload_type,
    legacy_transport_decrypt,
    parse_rtp,
)
from voice.receiver import VoiceReceiver  # noqa: E402
from voice.stt import FakeSpeechToTextProvider  # noqa: E402
from voice.vad import EnergyVAD, SpeechSegment  # noqa: E402

OWNER_ID = 123456789
SSRC_OWNER = 200
SSRC_OTHER = 201
KEY = bytes(range(32))


class FakeSettings:
    discord_owner_id = OWNER_ID
    voice_receive_enabled = True
    stt_min_speech_seconds = 0.05
    stt_silence_seconds = 0.1
    stt_max_utterance_seconds = 2.0
    stt_energy_threshold = 500.0
    stt_model = "Systran/faster-whisper-tiny"
    stt_compute_type = "int8"
    stt_device = "cpu"
    stt_language = None
    stt_initial_prompt = ""
    stt_beam_size = 5
    voice_session_watch_seconds = 60.0
    voice_stt_timeout_seconds = 60.0
    voice_llm_timeout_seconds = 120.0
    voice_tts_timeout_seconds = 120.0
    voice_turn_timeout_seconds = 300.0
    voice_stop_wait_seconds = 30.0
    short_term_message_limit = 20
    memory_importance_threshold = 0.5
    memory_extraction_enabled = False


# --------------------------------------------------------------------------
# RTP encoding helpers (mirror discord.py's send-side layout)
# --------------------------------------------------------------------------
def build_datagram(
    opus_payload: bytes,
    *,
    ssrc: int,
    mode: str = "xsalsa20_poly1305",
    secret_key: bytes = KEY,
    seq: int = 0,
    ts: int = 0,
    pt: int = 120,
) -> bytes:
    import nacl.secret
    import nacl.utils

    header = bytearray(12)
    header[0] = 0x80
    header[1] = 0x80 | (pt & 0x7F)
    header[2:4] = (seq & 0xFFFF).to_bytes(2, "big")
    header[4:8] = (ts & 0xFFFFFFFF).to_bytes(4, "big")
    header[8:12] = (ssrc & 0xFFFFFFFF).to_bytes(4, "big")
    hdr = bytes(header)
    if mode == "xsalsa20_poly1305":
        nonce = bytearray(24)
        nonce[:12] = hdr
        ct = nacl.secret.SecretBox(secret_key).encrypt(opus_payload, bytes(nonce)).ciphertext
        return hdr + ct
    if mode == "xsalsa20_poly1305_suffix":
        nonce = nacl.utils.random(24)
        ct = nacl.secret.SecretBox(secret_key).encrypt(opus_payload, nonce).ciphertext
        return hdr + ct + nonce
    if mode == "xsalsa20_poly1305_lite":
        counter = 1
        nonce = bytearray(24)
        nonce[:4] = counter.to_bytes(4, "big")
        ct = nacl.secret.SecretBox(secret_key).encrypt(opus_payload, bytes(nonce)).ciphertext
        return hdr + ct + counter.to_bytes(4, "big")
    if mode == "aead_xchacha20_poly1305_rtpsize":
        counter = 1
        nonce = bytearray(24)
        nonce[:4] = counter.to_bytes(4, "big")
        ct = nacl.bindings.crypto_aead_xchacha20poly1305_ietf_encrypt(
            opus_payload, hdr, bytes(nonce), secret_key
        )
        return hdr + ct + counter.to_bytes(4, "big")
    raise ValueError(mode)


def build_token(incoming: bytes, mode: str = "xsalsa20_poly1305") -> bytes:
    """A valid transport-decrypted opus payload for round-trip checks."""
    pkt = parse_rtp(incoming)
    assert pkt is not None
    p = legacy_transport_decrypt(incoming, mode=mode, secret_key=KEY)
    assert p is not None
    return p


def stereo48_frame(amp: int = 12000, freq: float = 440.0) -> bytes:
    """One 20 ms 48 kHz stereo PCM frame (960 sample pairs, 3840 bytes)."""
    samples = []
    for i in range(960):
        s = int(amp * math.sin(2 * math.pi * freq * i / 48000))
        samples += [s, s]
    return struct.pack(f"<{len(samples)}h", *samples)


def pcm16_tone(frames: int, amp: int = 12000, freq: float = 440.0) -> bytes:
    """16 kHz mono tone chunk, ``frames`` = number of samples."""
    return struct.pack(
        f"<{frames}h",
        *[int(amp * math.sin(2 * math.pi * freq * i / 16000)) for i in range(frames)],
    )


def pcm16_silence(frames: int) -> bytes:
    return b"\x00\x00" * frames


def feed_utterance(
    receiver: VoiceReceiver,
    *,
    tone_frames: int = 8,
    silence_frames: int = 6,
    ssrc: int = SSRC_OTHER,
    mode: str = "xsalsa20_poly1305",
) -> list[bytes]:
    """Push enough encrypted tone+silence datagrams to finalize one utterance."""
    datagrams = []
    for _ in range(tone_frames):
        datagrams.append(build_datagram(stereo48_frame(), ssrc=ssrc, seq=len(datagrams), ts=len(datagrams) * 960, mode=mode))
    for _ in range(silence_frames):
        datagrams.append(build_datagram(b"\x00\x00" * 320 * 2, ssrc=ssrc, seq=len(datagrams), ts=len(datagrams) * 960, mode=mode))
    for datagram in datagrams:
        receiver.handle_datagram(datagram)
    return datagrams


class UtteranceCollector:
    def __init__(self) -> None:
        self.utterances = []
        self.event = asyncio.Event()

    async def __call__(self, utterance) -> None:
        self.utterances.append(utterance)
        self.event.set()


class FakeFrameDecoder:
    """Replaces libopus: emits ``tone_frames`` tone frames, then silence."""

    def __init__(self, tone_frames: int = 8, missing_libopus: bool = False) -> None:
        self.tone_remaining = tone_frames
        self.missing_libopus = missing_libopus
        self.requests = 0

    def decode(self, frame: bytes):
        self.requests += 1
        if self.missing_libopus:
            return None
        if self.tone_remaining > 0:
            self.tone_remaining -= 1
            return stereo48_frame()
        return b"\x00\x00\x00\x00" * 960  # silence forever


class FakeVoiceConnection:
    def __init__(self, *, can_encrypt: bool = False, dave_session=None) -> None:
        self.listeners = []
        self.can_encrypt = can_encrypt
        self.dave_session = dave_session

    def add_socket_listener(self, handler) -> None:
        self.listeners.append(handler)

    def remove_socket_listener(self, handler) -> None:
        if handler in self.listeners:
            self.listeners.remove(handler)


class FakeVoiceClient:
    def __init__(
        self,
        *,
        ssrc: int = SSRC_OWNER,
        mode: str = "xsalsa20_poly1305",
        secret_key: bytes = KEY,
        can_encrypt: bool = False,
    ) -> None:
        self.ssrc = ssrc
        self.mode = mode
        self.secret_key = secret_key
        self._connection = FakeVoiceConnection(can_encrypt=can_encrypt)


class FakeDaveSession:
    def __init__(self, raises: bool = True) -> None:
        self.raises = raises

    def get_user_ids(self):
        return [999]

    def decrypt(self, user_id, media_type, packet):
        if self.raises:
            raise RuntimeError("davey decrypt boom")
        return None


class FakeShortTerm:
    def __init__(self) -> None:
        self.user_calls = []
        self.assistant_calls = []

    async def add_user_message(self, user_id, content, channel_id=None, metadata=None):
        self.user_calls.append(
            dict(user_id=user_id, content=content, channel_id=channel_id, metadata=metadata)
        )
        return SimpleNamespace(id=1)

    async def add_assistant_message(self, user_id, content, channel_id=None, emotion=None):
        self.assistant_calls.append(
            dict(user_id=user_id, content=content, channel_id=channel_id, emotion=emotion)
        )
        return SimpleNamespace(id=2)

    async def get_messages(self, user_id):
        return []


class FakeConversation:
    def __init__(self, reply: str = "acha sun keh rahi hun") -> None:
        self.reply = reply
        self.calls = []
        self.event = asyncio.Event()

    async def handle_message(self, **kwargs):
        self.calls.append(kwargs)
        self.event.set()
        return SimpleNamespace(text=self.reply)


# --------------------------------------------------------------------------
# RTP parsing
# --------------------------------------------------------------------------
class RtpparseTests(unittest.TestCase):
    def test_parse_rtp_valid_packet(self):
        dg = build_datagram(b"x" * 40, ssrc=SSRC_OWNER, seq=7, ts=9600, pt=121)
        pkt = parse_rtp(dg)
        self.assertIsNotNone(pkt)
        self.assertEqual(pkt.ssrc, SSRC_OWNER)
        self.assertEqual(pkt.sequence, 7)
        self.assertEqual(pkt.timestamp, 9600)
        self.assertEqual(pkt.payload_type, 121)
        self.assertEqual(pkt.header_length, 12)

    def test_parse_rtp_rejects_short_and_bad_version(self):
        self.assertIsNone(parse_rtp(b""))
        self.assertIsNone(parse_rtp(b"\x00\x01\x02"))
        wrong_version = bytearray(build_datagram(b"x" * 20, ssrc=1))
        wrong_version[0] = 0x00
        self.assertIsNone(parse_rtp(bytes(wrong_version)))

    def test_audio_payload_type_rules(self):
        self.assertTrue(is_audio_payload_type(96))
        self.assertTrue(is_audio_payload_type(127))
        self.assertFalse(is_audio_payload_type(95))
        self.assertFalse(is_audio_payload_type(128))
        self.assertFalse(is_audio_payload_type(192))


# --------------------------------------------------------------------------
# Transport decryption round-trips (all four modes)
# --------------------------------------------------------------------------
class TransportDecryptTests(unittest.TestCase):
    def test_xsalsa20_mode_roundtrip(self):
        payload = b"\x0f" * 40
        dg = build_datagram(payload, ssrc=1, mode="xsalsa20_poly1305")
        self.assertEqual(legacy_transport_decrypt(dg, mode="xsalsa20_poly1305", secret_key=KEY), payload)

    def test_suffix_mode_roundtrip(self):
        payload = b"\x9a" * 30
        dg = build_datagram(payload, ssrc=2, mode="xsalsa20_poly1305_suffix")
        self.assertEqual(
            legacy_transport_decrypt(dg, mode="xsalsa20_poly1305_suffix", secret_key=KEY),
            payload,
        )

    def test_lite_mode_roundtrip(self):
        payload = b"\x10" * 32
        dg = build_datagram(payload, ssrc=3, mode="xsalsa20_poly1305_lite")
        self.assertEqual(
            legacy_transport_decrypt(dg, mode="xsalsa20_poly1305_lite", secret_key=KEY),
            payload,
        )

    def test_aead_mode_roundtrip(self):
        payload = b"\x42" * 36
        dg = build_datagram(payload, ssrc=4, mode="aead_xchacha20_poly1305_rtpsize")
        self.assertEqual(
            legacy_transport_decrypt(dg, mode="aead_xchacha20_poly1305_rtpsize", secret_key=KEY),
            payload,
        )

    def test_tampered_payload_is_rejected(self):
        dg = bytearray(build_datagram(b"a" * 40, ssrc=5))
        dg[-1] ^= 0xFF
        self.assertIsNone(legacy_transport_decrypt(bytes(dg), mode="xsalsa20_poly1305", secret_key=KEY))

    def test_unknown_mode_returns_none(self):
        dg = build_datagram(b"a" * 40, ssrc=6)
        self.assertIsNone(legacy_transport_decrypt(dg, mode="madeup", secret_key=KEY))


class PacketDecryptorTests(unittest.TestCase):
    def test_legacy_mode_returns_none_user(self):
        vc = FakeVoiceClient()
        pd = PacketDecryptor(vc, owner_user_id=OWNER_ID)
        payload = b"\x55" * 40
        dg = build_datagram(payload, ssrc=SSRC_OWNER)
        self.assertEqual(pd.decrypt(dg), (None, payload))

    def test_missing_secret_key_returns_none(self):
        vc = FakeVoiceClient(secret_key=None)
        pd = PacketDecryptor(vc, owner_user_id=OWNER_ID)
        dg = build_datagram(b"x" * 40, ssrc=SSRC_OWNER)
        self.assertIsNone(pd.decrypt(dg))

    def test_davey_failure_returns_none(self):
        vc = FakeVoiceClient(can_encrypt=True, secret_key=KEY)
        vc._connection.dave_session = FakeDaveSession(raises=True)
        pd = PacketDecryptor(vc, owner_user_id=OWNER_ID)
        dg = build_datagram(b"x" * 40, ssrc=SSRC_OWNER)
        self.assertIsNone(pd.decrypt(dg))

    def test_davey_missing_session_returns_none(self):
        vc = FakeVoiceClient(can_encrypt=True, secret_key=KEY)
        pd = PacketDecryptor(vc, owner_user_id=OWNER_ID)
        dg = build_datagram(b"x" * 40, ssrc=SSRC_OWNER)
        self.assertIsNone(pd.decrypt(dg))


# --------------------------------------------------------------------------
# Energy VAD
# --------------------------------------------------------------------------
CHUNK = pcm16_tone(320)  # 20 ms @ 16 kHz
SILENT = pcm16_silence(320)


class VadTests(unittest.TestCase):
    def make_vad(self, **kw) -> EnergyVAD:
        base = dict(
            sample_rate=16000,
            min_speech_seconds=0.05,
            silence_seconds=0.05,
            max_utterance_seconds=0.3,
            energy_threshold=500.0,
        )
        base.update(kw)
        return EnergyVAD(**base)

    def test_silence_only_produces_nothing(self):
        vad = self.make_vad()
        for _ in range(20):
            self.assertIsNone(vad.feed(SILENT))
        self.assertIsNone(vad.flush())

    def test_finalizes_after_trailing_silence(self):
        vad = self.make_vad()
        for _ in range(4):
            self.assertIsNone(vad.feed(CHUNK))
        seg = None
        for _ in range(3):
            seg = seg or vad.feed(SILENT)
        self.assertIsInstance(seg, SpeechSegment)
        self.assertGreaterEqual(seg.speech_seconds, 0.08)
        self.assertGreaterEqual(seg.silence_seconds, 0.05)

    def test_drops_too_short_utterance(self):
        vad = self.make_vad()
        self.assertIsNone(vad.feed(CHUNK))
        for _ in range(3):
            self.assertIsNone(vad.feed(SILENT))
        self.assertIsNone(vad.flush())

    def test_max_duration_cap_finalizes(self):
        vad = self.make_vad(max_utterance_seconds=0.1)
        seg = None
        for _ in range(6):
            seg = vad.feed(CHUNK) or seg
        self.assertIsInstance(seg, SpeechSegment)
        self.assertGreaterEqual(seg.speech_seconds, 0.1)

    def test_flush_finalizes_partial_utterance(self):
        vad = self.make_vad()
        for _ in range(3):
            self.assertIsNone(vad.feed(CHUNK))
        seg = vad.flush()
        self.assertIsInstance(seg, SpeechSegment)
        self.assertGreaterEqual(seg.speech_seconds, 0.06)
        self.assertFalse(vad.in_speech)

    def test_reset_clears_in_progress_speech(self):
        vad = self.make_vad()
        vad.feed(CHUNK)
        self.assertTrue(vad.in_speech)
        vad.reset()
        self.assertFalse(vad.in_speech)
        for _ in range(3):
            self.assertIsNone(vad.feed(SILENT))
        self.assertIsNone(vad.flush())


# --------------------------------------------------------------------------
# VoiceReceiver
# --------------------------------------------------------------------------
class _ReceiverTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stt = FakeSpeechToTextProvider()
        self.collector = UtteranceCollector()
        self.decoder = FakeFrameDecoder()
        self.vad = EnergyVAD(
            sample_rate=16000,
            min_speech_seconds=0.05,
            silence_seconds=0.05,
            max_utterance_seconds=1.0,
            energy_threshold=500.0,
        )
        self.vc = FakeVoiceClient()
        self.receiver = VoiceReceiver(
            owner_id=OWNER_ID,
            stt_provider=self.stt,
            on_utterance=self.collector,
            vad=self.vad,
            decoder=self.decoder,
        )

    async def asyncTearDown(self):
        await self.receiver.stop()

    def start(self):
        self.receiver.attach(self.vc)
        self.receiver.start()


class ReceiverStartTests(_ReceiverTestBase):
    async def test_start_without_attachment_raises(self):
        recv = VoiceReceiver(owner_id=OWNER_ID, stt_provider=self.stt)
        with self.assertRaises(RuntimeError):
            recv.start()
        await recv.stop()

    async def test_attach_twice_raises(self):
        self.start()
        with self.assertRaises(RuntimeError):
            self.receiver.attach(FakeVoiceClient())
        self.assertTrue(self.receiver.is_listening)

    async def test_detach_removes_socket_listener(self):
        self.start()
        self.assertEqual(len(self.vc._connection.listeners), 1)
        self.receiver.detach()
        self.assertEqual(len(self.vc._connection.listeners), 0)


class ReceiverSpeechTests(_ReceiverTestBase):
    async def test_audio_becomes_utterance_with_owner_id(self):
        self.start()
        feed_utterance(self.receiver)
        await asyncio.wait_for(self.collector.event.wait(), timeout=10)
        self.assertEqual(len(self.collector.utterances), 1)
        self.assertEqual(self.collector.utterances[0].user_id, OWNER_ID)
        self.assertEqual(self.collector.utterances[0].text, "sun Aylin ek baat bolun?")
        self.assertGreater(self.collector.utterances[0].duration_seconds, 0)
        self.assertTrue(self.receiver.is_listening)

    async def test_ignores_own_ssrc_echo(self):
        self.start()
        feed_utterance(self.receiver, ssrc=self.vc.ssrc)
        await asyncio.sleep(0.05)
        self.assertEqual(self.stt.calls, [])
        self.assertEqual(self.collector.utterances, [])

    async def test_empty_transcript_never_calls_handler(self):
        self.stt.transcript = None
        self.start()
        feed_utterance(self.receiver)
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.stt.calls), 1, "audio was fed to the STT step")
        self.assertEqual(self.collector.utterances, [])
        self.assertTrue(self.receiver.is_listening)

    async def test_playback_guard_drops_audio_and_recovers(self):
        self.start()
        self.receiver.begin_speaking()
        feed_utterance(self.receiver)
        await asyncio.sleep(0.05)
        self.assertEqual(self.stt.calls, [], "Aylin's own playback must never transcribe")
        self.receiver.end_speaking()
        feed_utterance(self.receiver)
        await asyncio.wait_for(self.collector.event.wait(), timeout=10)
        self.assertEqual(len(self.collector.utterances), 1)

    async def test_non_listening_state_drops_audio(self):
        self.start()
        await self.receiver.stop()
        calls_before = len(self.stt.calls)
        feed_utterance(self.receiver)
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.stt.calls), calls_before)

    async def test_stt_failure_keeps_session_alive(self):
        self.stt.raises = RuntimeError("boom")
        self.start()
        feed_utterance(self.receiver)
        await asyncio.sleep(0.1)
        self.assertTrue(self.receiver.is_listening, "session must survive an STT failure")
        self.assertEqual(self.collector.utterances, [])

    async def test_stop_discards_pending_speech(self):
        self.start()
        self.receiver.handle_datagram(build_datagram(stereo48_frame(), ssrc=SSRC_OTHER))
        self.receiver.handle_datagram(build_datagram(stereo48_frame(), ssrc=SSRC_OTHER))
        self.receiver.handle_datagram(build_datagram(stereo48_frame(), ssrc=SSRC_OTHER))
        await self.receiver.stop()
        self.assertEqual(
            self.collector.utterances,
            [],
            "partial (unfinalized) speech must be discarded on stop, never flushed",
        )
        self.assertFalse(self.receiver.is_listening)

    async def test_bogus_datagrams_are_ignored(self):
        self.start()
        for bad in (b"", b"garbage", b"\x80\x50\x00" + b"\x00" * 40, build_datagram(b"x" * 40, ssrc=SSRC_OWNER) + b"tail"):
            self.receiver.handle_datagram(bad)
        await asyncio.sleep(0.05)
        self.assertEqual(self.collector.utterances, [])
        self.assertTrue(self.receiver.is_listening)

    async def test_libopus_missing_is_graceful(self):
        self.decoder.missing_libopus = True
        self.start()
        feed_utterance(self.receiver)
        await asyncio.sleep(0.05)
        self.assertEqual(self.collector.utterances, [])
        self.assertTrue(self.receiver.is_listening)


# --------------------------------------------------------------------------
# Memory source metadata threading
# --------------------------------------------------------------------------
class MemorySourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_short_term_passes_metadata_to_repo(self):
        class FakeRepo:
            def __init__(self):
                self.saved = []

            async def add_message(self, **kwargs):
                self.saved.append(kwargs)
                return SimpleNamespace(id=7)

        repo = FakeRepo()
        short_term = ShortTermMemory(repo, message_limit=20)
        await short_term.add_user_message(
            OWNER_ID, "hello from voice", channel_id=4242, metadata={"source": "voice"}
        )
        self.assertEqual(repo.saved[0]["metadata"], {"source": "voice"})
        self.assertEqual(repo.saved[0]["role"], "user")

    async def test_record_exchange_writes_source_metadata(self):
        manager = MemoryManager(
            db=object(),
            settings=FakeSettings,
        )
        fake_short = FakeShortTerm()
        manager.short_term = fake_short
        manager._extractor = None
        manager._summarizer = None
        await manager.record_exchange(
            user_id=OWNER_ID,
            user_message="record this voice utterance",
            assistant_reply="recorded",
            channel_id=4242,
            emotion="calm",
            source="voice",
        )
        self.assertEqual(fake_short.user_calls[0]["metadata"], {"source": "voice"})
        self.assertNotIn("metadata", fake_short.assistant_calls[0])
        # Default remains "text" when the caller does not pass a source.
        await manager.record_exchange(
            user_id=OWNER_ID,
            user_message="typed not spoken",
            assistant_reply="ok",
        )
        self.assertEqual(fake_short.user_calls[1]["metadata"], {"source": "text"})


# --------------------------------------------------------------------------
# VoiceSession orchestration
# --------------------------------------------------------------------------
class _SessionTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)

    async def asyncTearDown(self):
        if getattr(self, "session", None) is not None:
            await self.session.close()
        self._tmp.cleanup()

    def build(
        self,
        *,
        transcript="salam sun, yeh voice test hai",
        reply="acha sun, main sun rahi hun",
        provider=None,
        conversation=None,
    ) -> VoiceSession:
        self.channel = FakeChannel()
        self.bot = FakeBot()
        self.vm = FakeVoiceManager(channel=FakeVoiceChannel())
        self.vm.voice_client = FakeVoiceClient()
        self.provider = provider or FakeVoiceProvider(
            audio_path=write_wav(self.tmp_path / "reply.wav")
        )
        self.conversation = conversation or FakeConversation(reply=reply)
        self.session = VoiceSession(
            settings=FakeSettings,
            voice_manager=self.vm,
            voice_provider=self.provider,
            conversation_manager=self.conversation,
            stt_provider=FakeSpeechToTextProvider(transcript=transcript),
            decoder=FakeFrameDecoder(),
        )
        return self.session

    def message(self, content: str, author_id: int = OWNER_ID) -> FakeMessage:
        return FakeMessage(author_id, content, self.channel)


class SessionCommandTests(_SessionTestBase):
    async def test_non_owner_is_rejected(self):
        session = self.build()
        await session.handle(self.bot, self.message(VOICE_COMMAND, author_id=999))
        self.assertIn("owner-only", self.channel.last_message)
        self.assertEqual(self.vm.calls, [])

    async def test_voice_stop_when_inactive_replies(self):
        session = self.build()
        await session.handle(self.bot, self.message(VOICE_STOP_COMMAND))
        self.assertEqual(self.channel.last_message, "Aylin isn't listening right now.")

    async def test_voice_command_starts_and_stop_ends_session(self):
        session = self.build()
        await session.handle(self.bot, self.message(VOICE_COMMAND))
        self.assertIn("listening", self.channel.last_message.lower())
        self.assertEqual(self.vm.calls[:2], ["resolve_channel", "connect"])
        self.assertTrue(session.is_active)
        self.assertTrue(session.receiver.is_listening)

        await session.handle(self.bot, self.message(VOICE_STOP_COMMAND))
        self.assertEqual(self.channel.last_message, "Stopped listening and disconnected.")
        self.assertFalse(session.is_active)
        self.assertIn("disconnect", self.vm.calls)


class SessionVoiceReplyTests(_SessionTestBase):
    async def test_transcript_reaches_pipeline_as_voice_source(self):
        session = self.build(transcript="salam sun, yeh voice test hai", reply="acha sun keh rahi hun")
        await session.handle(self.bot, self.message(VOICE_COMMAND))
        feed_utterance(session.receiver)
        await asyncio.wait_for(self.conversation.event.wait(), timeout=10)
        self.assertEqual(len(self.conversation.calls), 1)
        call = self.conversation.calls[0]
        self.assertEqual(call["source"], "voice")
        self.assertEqual(call["content"], "salam sun, yeh voice test hai")
        self.assertEqual(call["user_id"], OWNER_ID)
        self.assertEqual(call["channel_id"], 4242)

    async def test_reply_is_synthesized_and_played(self):
        session = self.build(reply="acha sun keh rahi hun")
        await session.handle(self.bot, self.message(VOICE_COMMAND))
        feed_utterance(session.receiver)
        await asyncio.wait_for(self.conversation.event.wait(), timeout=10)
        # Give the speech + playback tail a moment to finish.
        for _ in range(20):
            if "play" in self.vm.calls:
                break
            await asyncio.sleep(0.05)
        self.assertIn("play", self.vm.calls)
        self.assertEqual(self.provider.requests[0].text, "acha sun keh rahi hun")
        self.assertIn("cleanup", self.vm.calls)
        self.assertTrue(session.receiver.is_listening, "must return to listening after speaking")
        # No text fallback: Aylin answered by voice.
        self.assertNotIn("acha sun keh rahi hun", self.channel.sent)

    async def test_tts_failure_falls_back_to_text(self):
        session = self.build(
            reply="main abhi bol nahi sakti",
            provider=FakeVoiceProvider(
                audio_path=write_wav(self.tmp_path / "unused.wav"),
                raises=RuntimeError("chatterbox down"),
            ),
        )
        await session.handle(self.bot, self.message(VOICE_COMMAND))
        feed_utterance(session.receiver)
        for _ in range(20):
            if "main abhi bol nahi sakti" in self.channel.sent:
                break
            await asyncio.sleep(0.05)
        self.assertIn("main abhi bol nahi sakti", self.channel.sent)
        self.assertNotIn("play", self.vm.calls)
        self.assertTrue(session.receiver.is_listening)


if __name__ == "__main__":
    unittest.main()