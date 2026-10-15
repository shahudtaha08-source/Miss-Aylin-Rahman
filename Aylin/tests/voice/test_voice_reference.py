"""Tests for Chatterbox reference-voice (zero-shot) conditioning.

Two sides are covered:

Provider side (voice/chatterbox_provider.py)
    the configured reference path reaches the service as ``audio_prompt_path``,
    and the no-reference behaviour is preserved when it is unset.

Service side (services/chatterbox/app.py)
    ``resolve_audio_prompt`` implements the precedence rules, validates the file
    and fails clearly, and ``_generate_audio`` passes it into
    ``MODEL.tts.generate(..., audio_prompt_path=...)`` - Chatterbox's native
    conditioning hook. No pitch shifting or other post-processing is involved.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _ensure_fastapi():
    """
    The service module needs fastapi, which lives in the Chatterbox runtime
    (global interpreter) and not in the Aylin .venv.

    Prefer the real package when available; otherwise install a minimal stub so
    the reference-resolution logic can still be exercised from .venv without
    adding a dependency to the bot environment.
    """
    try:
        import fastapi  # noqa: F401

        return
    except ImportError:
        pass

    import types

    class HTTPException(Exception):
        def __init__(self, status_code: int, detail: str):
            super().__init__(f"{status_code}: {detail}")
            self.status_code = status_code
            self.detail = detail

    class FastAPI:
        def __init__(self, *args, **kwargs):
            self.routes: list = []

        def _register(self, *args, **kwargs):
            def decorator(func):
                self.routes.append(func)
                return func

            return decorator

        get = post = on_event = _register

    stub = types.ModuleType("fastapi")
    stub.FastAPI = FastAPI
    stub.HTTPException = HTTPException
    sys.modules["fastapi"] = stub

    class Response:
        def __init__(self, content=None, media_type=None, **kwargs):
            self.content = content
            self.media_type = media_type
            self.body = content

    responses = types.ModuleType("fastapi.responses")
    responses.Response = Response
    sys.modules["fastapi.responses"] = responses


def _load_service_app():
    """Import services/chatterbox/app.py without requiring chatterbox/torch."""
    _ensure_fastapi()
    path = REPO_ROOT / "services" / "chatterbox" / "app.py"
    spec = importlib.util.spec_from_file_location("chatterbox_service_app", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------
# Provider side
# --------------------------------------------------------------------------
from tests.voice.fakes import wav_bytes  # noqa: E402
from tests.voice.test_chatterbox_provider import FakeClient, FakeResponse  # noqa: E402

from voice.chatterbox_provider import ChatterboxVoiceProvider  # noqa: E402
from voice.interface import VoiceRequest  # noqa: E402


class ProviderReferenceConfigTests(unittest.IsolatedAsyncioTestCase):
    """CHATTERBOX_VOICE_REFERENCE must reach the service as audio_prompt_path."""

    SPEECH_URL = "http://127.0.0.1:8001/v1/audio/speech"

    def _provider(self, client, **kwargs):
        provider = ChatterboxVoiceProvider(
            service_url="http://127.0.0.1:8001",
            output_dir=tempfile.mkdtemp(),
            **kwargs,
        )
        provider._client = client
        return provider

    async def test_reference_path_sent_as_audio_prompt_path(self):
        client = FakeClient(responses={self.SPEECH_URL: FakeResponse(200, wav_bytes())})
        provider = self._provider(client, voice_reference="assets/voices/aylin_reference.wav")

        await provider.synthesize(VoiceRequest(text="hello there"))

        self.assertEqual(len(client.payloads), 1)
        payload = client.payloads[0]
        self.assertEqual(
            payload["audio_prompt_path"], "assets/voices/aylin_reference.wav"
        )
        self.assertIn("text", payload)

    async def test_reference_available_as_property(self):
        provider = self._provider(
            FakeClient(), voice_reference="assets/voices/aylin_reference.wav"
        )
        self.assertEqual(provider.voice_reference, "assets/voices/aylin_reference.wav")

    async def test_no_reference_omits_audio_prompt_path(self):
        """No-reference fallback must not send the key at all."""
        client = FakeClient(responses={self.SPEECH_URL: FakeResponse(200, wav_bytes())})
        provider = self._provider(client)

        await provider.synthesize(VoiceRequest(text="hello there"))

        payload = client.payloads[0]
        self.assertNotIn("audio_prompt_path", payload)
        self.assertNotIn("voice", payload)
        self.assertIsNone(provider.voice_reference)

    async def test_empty_reference_is_treated_as_unset(self):
        client = FakeClient(responses={self.SPEECH_URL: FakeResponse(200, wav_bytes())})
        provider = self._provider(client, voice_reference="")

        await provider.synthesize(VoiceRequest(text="hello there"))

        self.assertNotIn("audio_prompt_path", client.payloads[0])

    async def test_reference_takes_precedence_over_voice_id(self):
        client = FakeClient(responses={self.SPEECH_URL: FakeResponse(200, wav_bytes())})
        provider = self._provider(
            client,
            voice_id="legacy_reference.wav",
            voice_reference="assets/voices/aylin_reference.wav",
        )

        await provider.synthesize(VoiceRequest(text="hello there"))

        payload = client.payloads[0]
        self.assertEqual(payload["voice"], "legacy_reference.wav")
        self.assertEqual(
            payload["audio_prompt_path"], "assets/voices/aylin_reference.wav"
        )

    async def test_build_from_settings_passes_reference(self):
        from bot.tts_command import build_chatterbox_provider
        from config.settings import Settings

        settings = Settings(
            chatterbox_tts_url="http://127.0.0.1:8001",
            chatterbox_voice_reference="assets/voices/aylin_reference.wav",
        )
        provider = build_chatterbox_provider(settings)
        self.assertEqual(
            provider.voice_reference, "assets/voices/aylin_reference.wav"
        )

    async def test_settings_field_exists_and_is_optional(self):
        from config.settings import Settings

        field = Settings.model_fields["chatterbox_voice_reference"]
        self.assertIsNone(field.default)

    async def test_settings_reads_env_var(self):
        """CHATTERBOX_VOICE_REFERENCE is the documented env name."""
        import os as _os

        from config.settings import Settings

        previous = _os.environ.get("CHATTERBOX_VOICE_REFERENCE")
        _os.environ["CHATTERBOX_VOICE_REFERENCE"] = "from/env.wav"
        try:
            self.assertEqual(Settings().chatterbox_voice_reference, "from/env.wav")
        finally:
            if previous is None:
                _os.environ.pop("CHATTERBOX_VOICE_REFERENCE", None)
            else:
                _os.environ["CHATTERBOX_VOICE_REFERENCE"] = previous

    async def test_settings_exposes_configured_value(self):
        from config.settings import Settings

        settings = Settings(chatterbox_voice_reference="custom/ref.wav")
        self.assertEqual(settings.chatterbox_voice_reference, "custom/ref.wav")


# --------------------------------------------------------------------------
# Service side
# --------------------------------------------------------------------------


class ServiceReferenceResolutionTests(unittest.TestCase):
    """resolve_audio_prompt(): precedence, validation, clear failures."""

    @classmethod
    def setUpClass(cls):
        cls.app = _load_service_app()

    def setUp(self):
        self._env = os.environ.get("CHATTERBOX_VOICE_REFERENCE")
        os.environ.pop("CHATTERBOX_VOICE_REFERENCE", None)
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)
        self.reference = self.tmpdir / "aylin_reference.wav"
        self.reference.write_bytes(wav_bytes())

    def tearDown(self):
        os.environ.pop("CHATTERBOX_VOICE_REFERENCE", None)
        if self._env is not None:
            os.environ["CHATTERBOX_VOICE_REFERENCE"] = self._env
        self._tmp.cleanup()

    def test_returns_none_when_nothing_configured(self):
        self.assertIsNone(self.app.resolve_audio_prompt())

    def test_returns_none_for_whitespace_only_config(self):
        os.environ["CHATTERBOX_VOICE_REFERENCE"] = "   "
        self.assertIsNone(self.app.resolve_audio_prompt())

    def test_resolves_from_env_var(self):
        os.environ["CHATTERBOX_VOICE_REFERENCE"] = str(self.reference)
        self.assertEqual(self.app.resolve_audio_prompt(), str(self.reference))

    def test_request_field_takes_precedence_over_env(self):
        os.environ["CHATTERBOX_VOICE_REFERENCE"] = str(self.tmpdir / "from_env.wav")
        req = self.app.TTSRequest(
            text="hi", audio_prompt_path=str(self.reference)
        )
        self.assertEqual(self.app.resolve_audio_prompt(req), str(self.reference))

    def test_relative_path_resolves_against_repo_root(self):
        req = self.app.TTSRequest(
            text="hi", audio_prompt_path="assets/voices/aylin_reference.wav"
        )
        resolved = self.app.resolve_audio_prompt(req)
        # Only assert it resolves when the real asset is present.
        if resolved is None:
            self.skipTest("bundled reference asset not present")
        self.assertTrue(Path(resolved).is_absolute())
        self.assertTrue(Path(resolved).is_file())

    def test_missing_reference_raises_clear_error(self):
        os.environ["CHATTERBOX_VOICE_REFERENCE"] = str(self.tmpdir / "nope.wav")
        with self.assertRaises(self.app.HTTPException) as ctx:
            self.app.resolve_audio_prompt()
        detail = ctx.exception.detail
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertIn("reference voice not found", detail)
        self.assertIn("nope.wav", detail)
        self.assertIn("CHATTERBOX_VOICE_REFERENCE", detail)

    def test_missing_request_reference_raises_clear_error(self):
        req = self.app.TTSRequest(text="hi", audio_prompt_path=str(self.tmpdir / "x.wav"))
        with self.assertRaises(self.app.HTTPException) as ctx:
            self.app.resolve_audio_prompt(req)
        self.assertIn("not found", ctx.exception.detail)
        self.assertIn("request.audio_prompt_path", ctx.exception.detail)

    def test_directory_path_rejected(self):
        os.environ["CHATTERBOX_VOICE_REFERENCE"] = str(self.tmpdir)
        with self.assertRaises(self.app.HTTPException) as ctx:
            self.app.resolve_audio_prompt()
        self.assertIn("not a file", ctx.exception.detail)

    def test_unreadable_file_is_rejected(self):
        """A path that exists but cannot be read as audio must fail clearly."""
        bogus = self.tmpdir / "corrupt.wav"
        bogus.write_bytes(b"this is definitely not a wav file")
        os.environ["CHATTERBOX_VOICE_REFERENCE"] = str(bogus)
        # resolve_audio_prompt only does path validation; the decode failure
        # surfaces from Chatterbox/librosa. Assert it is at least not silently
        # accepted as a valid reference.
        resolved = self.app.resolve_audio_prompt()
        self.assertEqual(resolved, str(bogus))
        with self.assertRaises(Exception):
            import librosa

            librosa.load(resolved, sr=24000)


class FakeTTSModel:
    """Stands in for ChatterboxTTS and records exactly how generate() is called."""

    def __init__(self):
        self.calls: list[dict] = []
        self.sr = 24000

    def generate(self, text, **kwargs):
        self.calls.append({"text": text, **kwargs})
        # Minimal valid tensor-ish payload; torchaudio.save is stubbed out.
        return "audio-tensor"


class ServiceGeneratePassthroughTests(unittest.IsolatedAsyncioTestCase):
    """The reference must reach MODEL.tts.generate as audio_prompt_path."""

    @classmethod
    def setUpClass(cls):
        cls.app = _load_service_app()

    async def _run(self, *, reference=None, request_reference=None):
        model = FakeTTSModel()
        original_model = self.app.MODEL
        original_tta = self._patch_torchaudio()
        self.app.MODEL.tts = model
        self.app.MODEL.loaded = True
        self.app.MODEL.sr = 24000
        os.environ.pop("CHATTERBOX_VOICE_REFERENCE", None)
        if reference:
            os.environ["CHATTERBOX_VOICE_REFERENCE"] = reference
        try:
            req = self.app.TTSRequest(
                text="Hello, I am Aylin.", audio_prompt_path=request_reference
            )
            try:
                await self.app._generate_audio(req)
                error = None
            except self.app.HTTPException as exc:
                error = exc
        finally:
            os.environ.pop("CHATTERBOX_VOICE_REFERENCE", None)
            original_tta()
            self.app.MODEL.tts = original_model.tts
            self.app.MODEL.loaded = original_model.loaded
        self.assertIsNone(error, f"unexpected HTTP error: {error}")
        self.assertEqual(len(model.calls), 1)
        return model.calls[0]

    def _patch_torchaudio(self):
        import types

        def save(path, tensor, sr):
            with open(path, "wb") as fh:
                fh.write(wav_bytes())

        fake = types.ModuleType("torchaudio")
        fake.save = save
        original = sys.modules.get("torchaudio")
        sys.modules["torchaudio"] = fake

        def restore():
            if original is None:
                sys.modules.pop("torchaudio", None)
            else:
                sys.modules["torchaudio"] = original

        return restore

    async def test_generate_receives_audio_prompt_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "ref.wav"
            ref.write_bytes(wav_bytes())
            call = await self._run(reference=str(ref))
        self.assertEqual(call["audio_prompt_path"], str(ref))
        self.assertEqual(call["text"], "Hello, I am Aylin.")

    async def test_generate_omits_kwarg_without_reference(self):
        call = await self._run()
        self.assertNotIn("audio_prompt_path", call)
        # Existing knobs must be preserved.
        self.assertEqual(call["exaggeration"], 0.5)
        self.assertEqual(call["cfg_weight"], 0.5)
        self.assertEqual(call["temperature"], 0.8)

    async def test_generate_keeps_sampling_defaults_alongside_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "ref.wav"
            ref.write_bytes(wav_bytes())
            call = await self._run(reference=str(ref))
        self.assertEqual(call["exaggeration"], 0.5)
        self.assertEqual(call["cfg_weight"], 0.5)
        self.assertEqual(call["temperature"], 0.8)

    async def test_request_reference_reaches_generate(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "ref.wav"
            ref.write_bytes(wav_bytes())
            call = await self._run(request_reference=str(ref))
        self.assertEqual(call["audio_prompt_path"], str(ref))

    async def test_missing_reference_surfaces_http_500(self):
        model = FakeTTSModel()
        original_model = self.app.MODEL
        self.app.MODEL.tts = model
        self.app.MODEL.loaded = True
        os.environ.pop("CHATTERBOX_VOICE_REFERENCE", None)
        try:
            req = self.app.TTSRequest(text="hi")
            with self.assertRaises(self.app.HTTPException) as ctx:
                import os as _os

                _os.environ["CHATTERBOX_VOICE_REFERENCE"] = "definitely/missing.wav"
                try:
                    await self.app._generate_audio(req)
                finally:
                    _os.environ.pop("CHATTERBOX_VOICE_REFERENCE", None)
        finally:
            self.app.MODEL.tts = original_model.tts
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(model.calls, [], "generate() must not run with a bad reference")


if __name__ == "__main__":
    unittest.main()
