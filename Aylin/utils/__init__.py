"""Shared utility functions."""

from utils.logging import setup_logging
from utils.text_processing import (
    chunk_message,
    estimate_reading_time_ms,
    normalize_whitespace,
    strip_markdown_for_discord,
)
from utils.time_utils import get_local_now, is_quiet_hours

__all__ = [
    "setup_logging",
    "chunk_message",
    "estimate_reading_time_ms",
    "normalize_whitespace",
    "strip_markdown_for_discord",
    "get_local_now",
    "is_quiet_hours",
]
