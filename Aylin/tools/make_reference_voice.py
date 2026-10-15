"""Generate the synthetic feminine Aylin reference voice for Chatterbox.

Source of the voice
-------------------
Engine : Kokoro-82M (82M params, StyleTTS2 architecture)
Voice  : af_heart - American female, internal quality grade A (highest)
License : Apache-2.0 for BOTH the model weights and the inference library
          https://huggingface.co/hexgrad/Kokoro-82M
          https://github.com/hexgrad/kokoro
G2P    : misaki[en] 0.9.4, also Apache-2.0

This is a fully synthetic voice. No real person's voice, celebrity voice, or
commercial/copyrighted voice recording is involved, and nothing is downloaded
from a paid or proprietary source.

Why a separate venv
-------------------
`kokoro` depends on unpinned `torch` and `transformers`. Installing it into the
global interpreter that runs the Chatterbox service risks upgrading those and
breaking live TTS, so this script is designed to run in the isolated
`.venv-reference` environment:

    .\\.venv-reference\\Scripts\\python.exe tools\\make_reference_voice.py

The output WAV is committed to the repo, so this venv is only needed if the
reference is ever regenerated.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "assets" / "voices" / "aylin_reference.wav"

# 24 kHz is what Chatterbox resamples references to internally
# (chatterbox.models.s3gen.s3gen.S3GEN_SR == 24000).
SAMPLE_RATE = 24000

# Chatterbox conditioning windows, from chatterbox/tts.py:
#   DEC_COND_LEN = 240000 samples @ 24 kHz -> first 10.0 s used for s3gen
#   ENC_COND_LEN =  96000 samples @ 16 kHz -> first  6.0 s used for speaker emb
# So the usable reference is the first 10.0 s, and the speaker-encoder
# embedding is driven by the first 6.0 s. Target comfortably inside both.
TARGET_MIN_SECONDS = 6.0
TARGET_MAX_SECONDS = 8.0

KOKORO_VOICE = "af_heart"
KOKORO_LANG = "a"  # 'a' = American English, must match the af_* voice


# Plain, neutral sentences built from very common English words so misaki's
# lexicon covers everything. Unusual or proper nouns can fall through to the
# espeak-ng fallback, which sounds noticeably worse in the final reference.
SENTENCE_SETS = {
    # ~7.15 s with af_heart. This is the set used for the committed reference at
    # assets/voices/aylin_reference.wav, so regenerate with:
    #   .\.venv-reference\Scripts\python.exe tools\make_reference_voice.py --force
    "reference": (
        "Hi, my name is Aylin. "
        "I am here to help with questions and daily tasks. "
        "I listen carefully, and I remember."
    ),
    # ~8.45 s with af_heart - too long for the preferred window
    "medium": (
        "Hi, my name is Aylin. "
        "I am here to help with questions and daily tasks. "
        "I listen carefully and I remember our conversations."
    ),
    # ~8.07 s with af_heart
    "default": (
        "Hi, my name is Aylin. "
        "I am a voice assistant that helps with questions, notes, and daily tasks. "
        "I am here when you need me."
    ),
    # ~4.88 s with af_heart - under the minimum useful window
    "short": (
        "Hi, my name is Aylin. "
        "I am here to help with questions and daily tasks."
    ),
}


def build(text: str, voice: str):
    import numpy as np
    from kokoro import KPipeline

    pipeline = KPipeline(lang_code=KOKORO_LANG)
    chunks = [audio for _graphemes, _phonemes, audio in pipeline(text, voice=voice)]
    if not chunks:
        raise RuntimeError(f"Kokoro produced no audio for voice {voice!r}")
    audio = np.concatenate(chunks)
    # Guard against clipping once concatenated.
    peak = float(abs(audio).max()) if audio.size else 0.0
    if peak > 1.0:
        audio = audio / peak
    return audio.astype("float32")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--voice", default=KOKORO_VOICE)
    parser.add_argument(
        "--set",
        default="reference",
        choices=sorted(SENTENCE_SETS),
        help="which prepared sentence set to speak",
    )
    parser.add_argument("--text", default=None, help="override the spoken text")
    parser.add_argument("--force", action="store_true", help="overwrite existing output")
    args = parser.parse_args()

    output: Path = args.output
    if output.exists() and not args.force:
        print(f"error: {output} already exists (use --force to overwrite)")
        return 1

    text = args.text or SENTENCE_SETS[args.set]
    print(f"engine : Kokoro-82M  voice={args.voice}  lang={KOKORO_LANG}")
    print(f"text   : {text}")
    print(f"output : {output}")
    print("generating (first run downloads weights from HuggingFace)...")

    try:
        import soundfile as sf
    except ImportError:
        print("error: soundfile is not installed in this interpreter", file=sys.stderr)
        return 1

    audio = build(text, args.voice)

    output.parent.mkdir(parents=True, exist_ok=True)
    # Mono by construction: kokoro yields single-channel float audio.
    sf.write(str(output), audio, SAMPLE_RATE, subtype="PCM_16")

    duration = len(audio) / SAMPLE_RATE
    info = sf.info(str(output))
    print("\n--- verification ---")
    print(f"path        : {output}")
    print(f"duration    : {duration:.2f}s")
    print(f"sample_rate : {info.samplerate} Hz")
    print(f"channels    : {info.channels}")
    print(f"subtype     : {info.subtype}")
    print(f"frames      : {info.frames}")

    ok = True
    if not (TARGET_MIN_SECONDS <= duration <= TARGET_MAX_SECONDS):
        print(
            f"WARNING: duration {duration:.2f}s outside target "
            f"{TARGET_MIN_SECONDS}-{TARGET_MAX_SECONDS}s",
            file=sys.stderr,
        )
        ok = False
    if info.samplerate != SAMPLE_RATE:
        print(f"WARNING: sample rate is {info.samplerate}, expected {SAMPLE_RATE}",
              file=sys.stderr)
        ok = False
    if info.channels != 1:
        print(f"WARNING: {info.channels} channels, expected mono", file=sys.stderr)
        ok = False

    # Read it back the same way Chatterbox will, to prove it is usable.
    import librosa

    loaded, loaded_sr = librosa.load(str(output), sr=SAMPLE_RATE)
    print(f"librosa load: {loaded.shape[0]} samples @ {loaded_sr} Hz "
          f"({loaded.shape[0] / loaded_sr:.2f}s)")
    if loaded.shape[0] == 0:
        print("WARNING: librosa decoded zero samples", file=sys.stderr)
        ok = False

    print(f"\n{'OK' if ok else 'GENERATED WITH WARNINGS'}")
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
