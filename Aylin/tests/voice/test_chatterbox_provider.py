"""Tests for ChatterboxVoiceProvider: health probing, endpoint fallback, errors."""

from __future__ import annotations

import unittest
import wave

import httpx

from tests.voice.fakes import wav_bytes  # noqa: E402

from voice.chatterbox_provider import ChatterboxVoiceProvider, _wav_duration_seconds
from voice.errors import TTSGenerationError, TTSServiceUnavailable
from voice.interface import VoiceRequest


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"", json_body=None):
        self.status_code = status_code
        self.content = content
        self._json = json_body
        self.text = content.decode("utf-8", "replace")
        self.request = httpx.Request("GET", "http://127.0.0.1:8001")

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"status {self.status_code}",
                request=self.request,
                response=httpx.Response(self.status_code),
            )


class FakeClient:
    def __init__(self, responses=None, error=None):
        self._responses = responses or {}
        self._error = error
        self.requests: list[tuple[str, str]] = []
        self.payloads: list[dict] = []

    async def get(self, url, timeout=None):
        self.requests.append(("GET", url))
        if self._error is not None:
            raise self._error
        return self._responses.get(url, FakeResponse(404))

    async def post(self, url, json=None):
        self.requests.append(("POST", url))
        if json is not None:
            self.payloads.append(json)
        if self._error is not None:
            raise self._error
        return self._responses.get(url, FakeResponse(404))

    def is_closed(self):
        return False


def make_provider(client, url="http://127.0.0.1:8001") -> ChatterboxVoiceProvider:
    provider = ChatterboxVoiceProvider(service_url=url)
    provider._client = client
    return provider


class HealthTests(unittest.IsolatedAsyncioTestCase):
    async def test_healthy_service_is_available(self):
        client = FakeClient(
            {"http://127.0.0.1:8001/health": FakeResponse(200, json_body={"status": "ok", "model_ready": True})}
        )
        self.assertTrue(await make_provider(client).is_available())

    async def test_model_not_ready_is_unavailable(self):
        client = FakeClient(
            {"http://127.0.0.1:8001/health": FakeResponse(200, json_body={"status": "starting", "model_ready": False})}
        )
        self.assertFalse(await make_provider(client).is_available())

    async def test_service_down_is_unavailable(self):
        client = FakeClient(error=httpx.ConnectError("connection refused"))
        self.assertFalse(await make_provider(client).is_available())

    async def test_server_error_is_unavailable(self):
        client = FakeClient(
            {"http://127.0.0.1:8001/health": FakeResponse(503, json_body={"status": "error"})}
        )
        self.assertFalse(await make_provider(client).is_available())


class SynthesizeTests(unittest.IsolatedAsyncioTestCase):
    async def test_successful_synthesis_returns_wav_and_duration(self):
        data = wav_bytes(seconds=2.0, rate=16000)
        client = FakeClient(
            {"http://127.0.0.1:8001/v1/audio/speech": FakeResponse(200, content=data)}
        )
        response = await make_provider(client).synthesize(VoiceRequest(text="hello"))
        self.assertEqual(response.provider, "chatterbox")
        self.assertAlmostEqual(response.duration_seconds, 2.0, places=3)
        self.assertTrue(response.audio_path.exists())
        response.audio_path.unlink()

    async def test_endpoint_fallback_skips_404s(self):
        data = wav_bytes(seconds=0.5, rate=16000)
        client = FakeClient(
            {"http://127.0.0.1:8001/tts": FakeResponse(200, content=data)}
        )
        response = await make_provider(client).synthesize(VoiceRequest(text="hello"))
        urls = [url for method, url in client.requests if method == "POST"]
        self.assertEqual(
            urls,
            [
                "http://127.0.0.1:8001/v1/audio/speech",
                "http://127.0.0.1:8001/tts",
            ],
        )
        response.audio_path.unlink()

    async def test_all_endpoints_missing_raises_generation_error(self):
        client = FakeClient({})
        with self.assertRaises(TTSGenerationError):
            await make_provider(client).synthesize(VoiceRequest(text="hello"))

    async def test_upstream_500_raises_generation_error(self):
        client = FakeClient(
            {
                "http://127.0.0.1:8001/v1/audio/speech": FakeResponse(
                    500, content=b"model exploded"
                )
            }
        )
        with self.assertRaises(TTSGenerationError) as ctx:
            await make_provider(client).synthesize(VoiceRequest(text="hello"))
        self.assertIn("500", str(ctx.exception))

    async def test_connection_error_raises_service_unavailable(self):
        client = FakeClient(error=httpx.ConnectError("connection refused"))
        with self.assertRaises(TTSServiceUnavailable):
            await make_provider(client).synthesize(VoiceRequest(text="hello"))

    async def test_timeout_raises_service_unavailable(self):
        client = FakeClient(error=httpx.ReadTimeout("timed out"))
        with self.assertRaises(TTSServiceUnavailable):
            await make_provider(client).synthesize(VoiceRequest(text="hello"))

    async def test_empty_body_raises_generation_error(self):
        client = FakeClient(
            {"http://127.0.0.1:8001/v1/audio/speech": FakeResponse(200, content=b"")}
        )
        with self.assertRaises(TTSGenerationError):
            await make_provider(client).synthesize(VoiceRequest(text="hello"))

    async def test_empty_text_rejected_before_any_call(self):
        client = FakeClient({})
        with self.assertRaises(ValueError):
            await make_provider(client).synthesize(VoiceRequest(text="   "))
        self.assertEqual(client.requests, [])


class DurationTests(unittest.TestCase):
    def test_pcm16_duration_is_parsed(self):
        import tempfile
        from pathlib import Path

        from tests.voice.fakes import write_wav

        with tempfile.TemporaryDirectory() as tmp:
            path = write_wav(Path(tmp) / "pcm16.wav", seconds=1.5, rate=24000)
            self.assertAlmostEqual(_wav_duration_seconds(path), 1.5, places=3)

    def test_ieee_float32_duration_is_parsed(self):
        """Chatterbox emits format-tag-3 WAV, which `wave` cannot open."""
        import tempfile
        from pathlib import Path

        from tests.voice.fakes import write_float32_wav

        with tempfile.TemporaryDirectory() as tmp:
            path = write_float32_wav(Path(tmp) / "float32.wav", seconds=2.25)
            with self.assertRaises(Exception):
                wave.open(str(path), "rb")  # stdlib refuses float32 WAV
            self.assertAlmostEqual(_wav_duration_seconds(path), 2.25, places=3)

    def test_unreadable_header_returns_zero(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.wav"
            bad.write_bytes(b"not a wav file")
            self.assertEqual(_wav_duration_seconds(bad), 0.0)


class Float32ResponseTests(unittest.IsolatedAsyncioTestCase):
    async def test_float32_response_reports_real_duration(self):
        """End-to-end: duration must be reported for Chatterbox's float WAV."""
        import tempfile
        from pathlib import Path

        from tests.voice.fakes import write_float32_wav

        with tempfile.TemporaryDirectory() as tmp:
            source = write_float32_wav(Path(tmp) / "float32.wav", seconds=1.75)
            client = FakeClient(
                {
                    "http://127.0.0.1:8001/v1/audio/speech": FakeResponse(
                        200, content=source.read_bytes()
                    )
                }
            )
            response = await make_provider(client).synthesize(VoiceRequest(text="hi"))
            self.assertAlmostEqual(response.duration_seconds, 1.75, places=3)
            response.audio_path.unlink()


if __name__ == "__main__":
    unittest.main()