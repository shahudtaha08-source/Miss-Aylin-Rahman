"""ElevenLabs TTS provider implementation."""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path
from typing import Optional

import httpx

from voice.interface import VoiceProvider, VoiceRequest, VoiceResponse

logger = logging.getLogger("aylin.voice.elevenlabs")


class ElevenLabsVoiceProvider(VoiceProvider):
    """ElevenLabs text-to-speech provider."""

    ELEVENLABS_API_URL = "https://api.elevenlabs.io/v1/text-to-speech"
    DEFAULT_MODEL = "eleven_multilingual_v2"
    DEFAULT_OUTPUT_FORMAT = "mp3_44100_128"

    def __init__(
        self,
        api_key: str,
        voice_id: str,
        model: str = DEFAULT_MODEL,
        output_format: str = DEFAULT_OUTPUT_FORMAT,
        timeout: float = 30.0,
    ) -> None:
        """
        Initialize ElevenLabs TTS provider.

        Args:
            api_key: ElevenLabs API key
            voice_id: ElevenLabs voice ID to use
            model: ElevenLabs model to use
            output_format: Audio output format
            timeout: Request timeout in seconds
        """
        self._api_key = api_key
        self._voice_id = voice_id
        self._model = model
        self._output_format = output_format
        self._timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout),
                headers={
                    "xi-api-key": self._api_key,
                    "Content-Type": "application/json",
                    "Accept": "audio/mpeg",
                },
            )
        return self._client

    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        """
        Convert text to speech using ElevenLabs API.

        Args:
            request: Voice request with text and optional parameters

        Returns:
            VoiceResponse with audio file path and duration

        Raises:
            ValueError: If text is empty
            httpx.HTTPError: If API request fails
        """
        if not request.text or not request.text.strip():
            raise ValueError("Cannot synthesize empty text")

        logger.info(
            "[TTS_REQUEST_STARTED] text_length=%d voice_id=%s",
            len(request.text),
            self._voice_id,
        )

        try:
            client = await self._get_client()

            # Use request voice_id if provided, otherwise use default
            voice_id = request.voice_id or self._voice_id

            # Prepare API request
            payload = {
                "text": request.text,
                "model_id": self._model,
                "voice_settings": {
                    "stability": 0.5,
                    "similarity_boost": 0.75,
                    "style": 0.0,
                    "use_speaker_boost": True,
                },
            }

            logger.debug(
                "[TTS_API_REQUEST] voice_id=%s model=%s text_preview=%s",
                voice_id,
                self._model,
                request.text[:100] + "..." if len(request.text) > 100 else request.text,
            )

            # Make API request
            response = await client.post(
                f"{self.ELEVENLABS_API_URL}/{voice_id}",
                json=payload,
                params={"output_format": self._output_format},
            )

            response.raise_for_status()

            # Save audio to temporary file
            with tempfile.NamedTemporaryFile(
                suffix=".mp3",
                delete=False,
            ) as temp_file:
                temp_path = Path(temp_file.name)
                temp_path.write_bytes(response.content)

            # Get duration from response headers if available
            duration = 0.0
            if "x-elevenlabs-audio-duration" in response.headers:
                try:
                    duration = float(response.headers["x-elevenlabs-audio-duration"])
                except (ValueError, TypeError):
                    pass

            logger.info(
                "[TTS_REQUEST_SUCCESS] voice_id=%s duration=%.2fs output_size=%d",
                voice_id,
                duration,
                len(response.content),
            )

            return VoiceResponse(
                audio_path=temp_path,
                duration_seconds=duration,
                provider="elevenlabs",
            )

        except httpx.HTTPStatusError as exc:
            logger.error(
                "[TTS_REQUEST_FAILED] status_code=%d response=%s",
                exc.response.status_code,
                exc.response.text,
            )
            raise
        except httpx.RequestError as exc:
            logger.error("[TTS_REQUEST_FAILED] network_error=%s", str(exc))
            raise
        except Exception as exc:
            logger.error("[TTS_REQUEST_FAILED] error=%s type=%s", str(exc), type(exc).__name__)
            raise

    async def is_available(self) -> bool:
        """Check if ElevenLabs provider is configured and reachable."""
        if not self._api_key:
            logger.warning("[TTS_UNAVAILABLE] No API key configured")
            return False

        if not self._voice_id:
            logger.warning("[TTS_UNAVAILABLE] No voice ID configured")
            return False

        # Just check configuration - actual API test will happen during synthesis
        logger.info("[TTS_AVAILABLE] Provider is configured (API test will happen during synthesis)")
        return True

    async def close(self) -> None:
        """Release HTTP client resources."""
        if self._client:
            await self._client.aclose()
            self._client = None
            logger.info("[TTS_CLOSED] ElevenLabs provider closed")
