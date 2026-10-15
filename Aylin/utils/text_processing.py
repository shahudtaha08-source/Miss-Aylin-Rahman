"""Text processing utilities for human-like Discord replies."""

from __future__ import annotations

import re
from typing import List


def normalize_whitespace(text: str) -> str:
    """Collapse excessive whitespace while preserving paragraph breaks."""
    text = text.strip()
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def strip_markdown_for_discord(text: str) -> str:
    """Remove heavy markdown that Discord renders poorly in plain messages."""
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"`{1,3}([^`]+)`{1,3}", r"\1", text)
    return text


def chunk_message(text: str, max_length: int = 2000) -> List[str]:
    """Split long replies into Discord-safe chunks at sentence boundaries."""
    text = normalize_whitespace(text)
    if len(text) <= max_length:
        return [text]

    chunks: List[str] = []
    current = ""

    for paragraph in text.split("\n\n"):
        if len(paragraph) > max_length:
            sentences = re.split(r"(?<=[.!?])\s+", paragraph)
            for sentence in sentences:
                if len(current) + len(sentence) + 1 <= max_length:
                    current = f"{current} {sentence}".strip()
                else:
                    if current:
                        chunks.append(current)
                    current = sentence[:max_length]
            continue

        candidate = f"{current}\n\n{paragraph}".strip() if current else paragraph
        if len(candidate) <= max_length:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = paragraph

    if current:
        chunks.append(current)

    return chunks or [text[:max_length]]


def estimate_reading_time_ms(text: str, per_char_ms: float = 25.0) -> int:
    """Estimate typing delay based on reply length."""
    return int(len(text) * per_char_ms)


def detect_emotional_cues(text: str) -> dict[str, float]:
    """Lightweight keyword-based emotional cue detection for emotion engine."""
    lowered = text.lower()
    cues = {
        "happy": 0.0,
        "sad": 0.0,
        "worried": 0.0,
        "excited": 0.0,
        "romantic": 0.0,
        "playful": 0.0,
    }

    patterns = {
        "happy": ["khush", "happy", "great", "amazing", "maza", "achha", "good", "😂", "❤️"],
        "sad": ["sad", "udaas", "lonely", "akela", "depressed", "tired", "exhausted", "🥹"],
        "worried": ["worried", "anxious", "stress", "overthink", "fikar", "pareshan"],
        "excited": ["excited", "can't wait", "project", "launch", "build", "✨"],
        "romantic": ["ruhum", "miss", "love", "pyaar", "jaan"],
        "playful": ["lol", "haha", "tease", "joke", "😂"],
    }

    for emotion, keywords in patterns.items():
        score = sum(1 for kw in keywords if kw in lowered)
        cues[emotion] = min(1.0, score * 0.25)

    return cues
