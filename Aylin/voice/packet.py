"""Discord voice RTP parsing and packet decryption.

Discord.py 2.7.x has no public voice-receive API, so this module reproduces the
inverse of the library's own send path:

1. transport-encrypted RTP payload (``secret_key`` + negotiated mode), then
2. if the voice channel negotiated DAVE/E2EE, the davey session unwraps the
   media to plain Opus frames.

Both steps are exact mirrors of ``VoiceClient._get_voice_packet`` +
``dave_session.encrypt_opus`` so what Aylin sends, Aylin can receive.
"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("aylin.voice.packet")

RTCP_MIN_PAYLOAD_TYPE = 192
AUDIO_PT_MIN = 96
AUDIO_PT_MAX = 128
RTP_HEADER_BYTES = 12


@dataclass
class RtpPacket:
    """Parsed RTP header fields needed for receive routing."""

    sequence: int
    timestamp: int
    ssrc: int
    payload_type: int
    header_length: int


def parse_rtp(data: bytes) -> Optional[RtpPacket]:
    """Parse an RTP header. Returns None for clearly-invalid datagrams."""
    if len(data) < RTP_HEADER_BYTES:
        return None
    if (data[0] >> 6) != 0b10:  # version 2
        return None
    payload_type = data[1] & 0x7F
    csrc_count = data[0] & 0x0F
    header_length = RTP_HEADER_BYTES + 4 * csrc_count
    extension = (data[0] >> 4) & 0x01
    if extension:
        if len(data) < header_length + 4:
            return None
        (extension_length,) = struct.unpack_from(">H", data, header_length + 2)
        header_length += 4 + extension_length * 4
    if len(data) < header_length:
        return None
    (sequence,) = struct.unpack_from(">H", data, 2)
    (timestamp,) = struct.unpack_from(">I", data, 4)
    (ssrc,) = struct.unpack_from(">I", data, 8)
    return RtpPacket(
        sequence=sequence,
        timestamp=timestamp,
        ssrc=ssrc,
        payload_type=payload_type,
        header_length=header_length,
    )


def is_audio_payload_type(payload_type: int) -> bool:
    """Discord voice audio lives in dynamic PT range 96-127; RTCP starts at 192."""
    return AUDIO_PT_MIN <= payload_type < AUDIO_PT_MAX


def legacy_transport_decrypt(
    data: bytes, *, mode: str, secret_key: bytes
) -> Optional[bytes]:
    """Inverse of ``VoiceClient._encrypt_*`` using the negotiated transport mode."""
    import nacl.secret

    pkt = parse_rtp(data)
    if pkt is None:
        return None
    header_aad = data[: pkt.header_length][:RTP_HEADER_BYTES]
    # Keep this in sync with the four modes in VoiceClient._encrypt_*.
    if mode == "xsalsa20_poly1305":
        nonce = bytearray(24)
        nonce[:12] = header_aad
        try:
            return nacl.secret.SecretBox(secret_key).decrypt(
                data[pkt.header_length :], bytes(nonce)
            )
        except Exception as exc:
            logger.debug("[RTP_TRANSPORT_DECRYPT_FAIL] %s", exc)
            return None
    if mode == "xsalsa20_poly1305_suffix":
        payload = data[pkt.header_length :]
        if len(payload) < 24:
            return None
        try:
            return nacl.secret.SecretBox(secret_key).decrypt(
                payload[:-24], payload[-24:]
            )
        except Exception as exc:
            logger.debug("[RTP_TRANSPORT_DECRYPT_FAIL] %s", exc)
            return None
    if mode == "xsalsa20_poly1305_lite":
        payload = data[pkt.header_length :]
        if len(payload) < 4:
            return None
        nonce = bytearray(24)
        nonce[:4] = payload[-4:]
        try:
            return nacl.secret.SecretBox(secret_key).decrypt(
                payload[:-4], bytes(nonce)
            )
        except Exception as exc:
            logger.debug("[RTP_TRANSPORT_DECRYPT_FAIL] %s", exc)
            return None
    if mode == "aead_xchacha20_poly1305_rtpsize":
        payload = data[pkt.header_length :]
        if len(payload) < 4:
            return None
        nonce = bytearray(24)
        nonce[:4] = payload[-4:]
        try:
            return nacl.secret.Aead(secret_key).decrypt(
                payload[:-4], header_aad, bytes(nonce)
            )
        except Exception as exc:
            logger.debug("[RTP_TRANSPORT_DECRYPT_FAIL] %s", exc)
            return None
    return None


class PacketDecryptor:
    """Turns a full inbound RTP datagram into a plain Opus frame.

    Returns ``(user_id, opus_payload)``; ``user_id`` is best-effort (``None`` in
    legacy/non-E2EE mode). Any undecryptable packet returns ``None``.
    """

    def __init__(self, voice_client, owner_user_id: int) -> None:
        # ``voice_client`` is duck-typed (a real discord.VoiceClient or a test
        # fake exposing mode / secret_key / _connection).
        self._voice_client = voice_client
        self._owner_user_id = owner_user_id
        self._ssrc_user_map: dict[int, Optional[int]] = {}

    def decrypt(self, data: bytes) -> Optional[tuple[Optional[int], bytes]]:
        pkt = parse_rtp(data)
        if pkt is None or not is_audio_payload_type(pkt.payload_type):
            return None

        state = self._voice_client._connection
        mode = getattr(self._voice_client, "mode", None)
        secret_key_raw = getattr(self._voice_client, "secret_key", None)
        if not mode or secret_key_raw is None:
            return None
        secret_key = bytes(secret_key_raw)

        inner = legacy_transport_decrypt(data, mode=str(mode), secret_key=secret_key)
        if inner is None:
            return None

        user_id = self._ssrc_user_map.get(pkt.ssrc, None)
        if self._voice_client._connection.can_encrypt:
            found = self._davey_unwrap(pkt.ssrc, inner)
            if found is None:
                return None
            candidate_user_id, opus = found
            if user_id is None:
                self._ssrc_user_map[pkt.ssrc] = candidate_user_id
            return candidate_user_id, opus

        self._ssrc_user_map[pkt.ssrc] = None
        return None, inner

    def _davey_unwrap(self, ssrc: int, inner: bytes) -> Optional[tuple[Optional[int], bytes]]:
        session = self._voice_client._connection.dave_session
        if session is None:
            return None
        candidates = [self._owner_user_id]
        try:
            for user_id in session.get_user_ids() or []:
                if user_id not in candidates:
                    candidates.append(user_id)
        except Exception:
            logger.debug("[RTP_DAVE_USERS] failed to enumerate session users")
        for user_id in candidates:
            try:
                from davey import MediaType

                media = session.decrypt(user_id, MediaType.audio, inner)
            except Exception:
                continue
            if media:
                return user_id, media
        return None


__all__ = ["PacketDecryptor", "RtpPacket", "is_audio_payload_type", "parse_rtp"]