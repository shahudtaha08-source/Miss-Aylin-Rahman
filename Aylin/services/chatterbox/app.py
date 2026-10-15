from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

logger = logging.getLogger('chatterbox.service')

# Repo root = services/chatterbox/app.py -> services/chatterbox -> services -> repo
REPO_ROOT = Path(__file__).resolve().parents[2]

app = FastAPI(title='Chatterbox TTS Service')


class TTSRequest(BaseModel):
    text: str
    voice: Optional[str] = None
    audio_prompt_path: Optional[str] = None
    exaggeration: Optional[float] = 0.5
    cfg_weight: Optional[float] = 0.5
    temperature: Optional[float] = 0.8

class ModelState:
    tts = None
    sr = None
    loaded = False
    load_error: Optional[str] = None
    load_time_seconds: Optional[float] = None


MODEL = ModelState()


def resolve_audio_prompt(req: Optional[TTSRequest] = None) -> Optional[str]:
    """
    Resolve the reference-voice clip used for Chatterbox voice conditioning.

    Precedence: request field ``audio_prompt_path`` > ``CHATTERBOX_VOICE_REFERENCE``
    env var > None (no reference, model default voice).

    Chatterbox's native zero-shot conditioning is driven by this path
    (``ChatterboxTTS.generate(..., audio_prompt_path=...)`` -> ``prepare_conditionals``).
    No pitch shifting or other post-processing is applied anywhere.

    Returns None when no reference is configured, which preserves the original
    no-reference behaviour. Raises HTTPException(500) with an explicit message
    when a reference IS configured but cannot be used, so misconfiguration is
    never silently ignored.
    """
    configured = (getattr(req, 'audio_prompt_path', None) if req is not None else None) \
        or os.getenv('CHATTERBOX_VOICE_REFERENCE') or ''

    configured = (configured or '').strip()
    if not configured:
        return None

    path = Path(configured).expanduser()
    if not path.is_absolute():
        # Relative paths resolve against the repository root, which is where the
        # bundled assets/voices/ reference lives regardless of the service cwd.
        path = (REPO_ROOT / path).resolve()

    if not path.exists():
        raise HTTPException(
            status_code=500,
            detail=(
                f'Chatterbox reference voice not found: {path}. '
                f'Configured via '
                f'"{"request.audio_prompt_path" if getattr(req, "audio_prompt_path", None) else "CHATTERBOX_VOICE_REFERENCE"}". '
                f'Generate it with tools/make_reference_voice.py or unset the '
                f'variable to use the model default voice.'
            ),
        )
    if not path.is_file():
        raise HTTPException(
            status_code=500,
            detail=f'Chatterbox reference voice path is not a file: {path}',
        )

    logger.info('[VOICE_REFERENCE] using reference=%s', path)
    return str(path)



async def load_model_async() -> None:
    if MODEL.loaded:
        return
    try:
        start = asyncio.get_running_loop().time()
    except Exception:
        start = __import__('time').time()

    try:
        from chatterbox import ChatterboxTTS
        import torch

        device = os.getenv('CHATTERBOX_DEVICE', 'cpu')
        logger.info('[MODEL_LOADING] device=%s', device)
        MODEL.tts = ChatterboxTTS.from_pretrained(device=device)
        MODEL.sr = MODEL.tts.sr
        MODEL.loaded = True
        try:
            end = asyncio.get_running_loop().time()
        except Exception:
            end = __import__('time').time()
        MODEL.load_time_seconds = end - start if end >= start else None
        logger.info('[MODEL_LOADED] sr=%d load_time=%.2fs', MODEL.sr, MODEL.load_time_seconds or 0.0)
    except Exception as e:
        MODEL.loaded = False
        MODEL.load_error = str(e)
        logger.error('[MODEL_LOAD_FAILED] %s', e, exc_info=True)
        raise


@app.on_event('startup')
async def startup_event() -> None:
    await load_model_async()


@app.get('/health')
async def health():
    if not MODEL.loaded:
        return {
            'status': 'starting' if not MODEL.load_error else 'error',
            'model_loaded': False,
            'model_ready': False,
            'model_load_error': MODEL.load_error,
            'model_load_time_seconds': MODEL.load_time_seconds,
            'voice_reference': os.getenv('CHATTERBOX_VOICE_REFERENCE') or None,
        }

    # Report the reference without failing the probe if it is misconfigured.
    try:
        reference = resolve_audio_prompt()
        reference_error = None
    except HTTPException as exc:
        reference = None
        reference_error = exc.detail

    return {
        'status': 'ok',
        'model_loaded': True,
        'model_ready': True,
        'model_load_time_seconds': MODEL.load_time_seconds,
        'voice_reference': reference or os.getenv('CHATTERBOX_VOICE_REFERENCE') or None,
        'voice_reference_error': reference_error,
    }


@app.post('/v1/audio/speech')
async def v1_speech(req: TTSRequest):
    return await _generate_audio(req)


@app.post('/tts')
async def tts(req: TTSRequest):
    return await _generate_audio(req)


@app.post('/api/tts')
async def api_tts(req: TTSRequest):
    return await _generate_audio(req)


async def _generate_audio(req: TTSRequest) -> Response:
    if not req.text or not req.text.strip():
        raise HTTPException(status_code=400, detail='Cannot synthesize empty text')

    if not MODEL.loaded or MODEL.tts is None:
        raise HTTPException(status_code=503, detail='Model not ready')

    # Raises HTTPException(500) with a clear message when configured but unusable.
    audio_prompt_path = resolve_audio_prompt(req)

    try:
        import torchaudio as ta

        generate_kwargs = dict(
            exaggeration=float(req.exaggeration or 0.5),
            cfg_weight=float(req.cfg_weight or 0.5),
            temperature=float(req.temperature or 0.8),
        )
        # Native Chatterbox zero-shot voice conditioning. Only pass the kwarg when
        # a reference exists so the no-reference call signature is unchanged.
        if audio_prompt_path:
            generate_kwargs['audio_prompt_path'] = audio_prompt_path
            logger.info('[SYNTH_CONDITIONING] voice=reference reference=%s', audio_prompt_path)
        else:
            logger.info('[SYNTH_CONDITIONING] voice=model-default (no reference configured)')

        wav = MODEL.tts.generate(req.text, **generate_kwargs)
        with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
            p = Path(f.name)
        ta.save(p, wav, MODEL.sr)
        data = p.read_bytes()
        try:
            p.unlink()
        except Exception:
            pass
        return Response(content=data, media_type='audio/wav')
    except HTTPException:
        raise
    except Exception as e:
        logger.error('[SYNTH_FAILED] %s', e, exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
