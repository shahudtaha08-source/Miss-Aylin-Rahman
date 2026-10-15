"""
Application settings loaded from environment variables.

Uses pydantic-settings for validation and type coercion.
Single source of truth for all runtime configuration.
"""

from __future__ import annotations

from datetime import time
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Validated application configuration."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Discord
    discord_token: str = Field(..., description="Discord bot token")
    discord_owner_id: int = Field(..., description="Primary user (Taha) Discord ID")
    discord_guild_id: Optional[int] = Field(None, description="Optional guild for slash commands")
    discord_dm_channel_id: Optional[int] = Field(
        None, description="DM channel ID for proactive messages"
    )

    # OpenRouter
    openrouter_api_key: str = Field(..., description="OpenRouter API key")
    openrouter_base_url: str = Field(
        "https://openrouter.ai/api/v1",
        description="OpenRouter API base URL",
    )
    openrouter_model: str = Field(
        "qwen/qwen3.7-flash",
        description="Emergency fallback chat model (used only when Ollama fails)",
    )
    openrouter_vision_model: str = Field(
        "qwen/qwen3.7-flash",
        description="Model for image understanding (future-ready)",
    )
    openrouter_max_tokens: int = Field(2048, ge=64, le=8192)
    openrouter_temperature: float = Field(0.85, ge=0.0, le=2.0)

    # Ollama (local PRIMARY provider; OpenRouter is the emergency fallback)
    ollama_base_url: str = Field(
        "http://127.0.0.1:11434",
        description="Ollama local HTTP API base URL",
    )
    ollama_model: str = Field(
        "qwen3:4b-instruct",
        description="Local Ollama primary model name; empty disables the primary",
    )
    ollama_num_ctx: int = Field(
        16384,
        ge=2048,
        le=131072,
        description="Context window given to Ollama (default 4096 is too small for Aylin's prompt)",
    )
    ollama_keep_alive: str = Field(
        "30m",
        description=(
            "How long Ollama keeps the model resident between requests; "
            "prevents cold model reloads on the next turn"
        ),
    )
    ollama_timeout: float = Field(
        240.0, gt=0.0, description="Ollama chat request timeout in seconds"
    )
    ollama_health_timeout: float = Field(
        5.0, gt=0.0, description="Ollama health probe timeout in seconds"
    )

    # Database
    database_path: Path = Field(
        default_factory=lambda: PROJECT_ROOT / "data" / "aylin.db",
        description="SQLite database file path",
    )

    # Memory
    short_term_message_limit: int = Field(20, ge=5, le=100)
    long_term_memory_top_k: int = Field(8, ge=1, le=50)
    memory_importance_threshold: float = Field(0.55, ge=0.0, le=1.0)
    memory_extraction_enabled: bool = True

    # Emotion
    emotion_decay_rate: float = Field(0.15, ge=0.01, le=1.0)
    base_mood: str = Field("thoughtful")

    # Conversation
    typing_delay_min_ms: int = Field(800, ge=0)
    typing_delay_max_ms: int = Field(3500, ge=0)
    typing_delay_per_char_ms: float = Field(25.0, ge=0.0)
    max_reply_length: int = Field(900, ge=100, le=4000)  # Safety cap only; replies vary from 1 word to long emotional messages
    humanize_replies: bool = True
    # Debug mode to use mock LLM responses without external calls
    debug_mode: bool = Field(False, description="Enable mock LLM responses for testing")

    # Scheduler
    proactive_messages_enabled: bool = True
    morning_greeting_hour: int = Field(8, ge=0, le=23)
    evening_checkin_hour: int = Field(21, ge=0, le=23)
    idle_proactive_minutes: int = Field(180, ge=30)
    scheduler_timezone: str = Field("Asia/Karachi")

    # Proactive conversation gates (anti-spam). Effective enablement requires
    # BOTH proactive_messages_enabled and proactive_enabled to be true.
    proactive_enabled: bool = Field(
        True, description="Master switch for Aylin-initiated conversation"
    )
    proactive_min_cooldown_minutes: int = Field(
        90, ge=5, description="Minimum minutes between two proactive messages"
    )
    proactive_max_per_day: int = Field(
        3, ge=0, le=20, description="Hard cap on proactive messages per day"
    )
    proactive_quiet_hours_start: str = Field(
        "23:30", description="Quiet hours start (HH:MM, local scheduler time)"
    )
    proactive_quiet_hours_end: str = Field(
        "08:00", description="Quiet hours end (HH:MM, local scheduler time)"
    )
    proactive_min_idle_minutes: int = Field(
        25,
        ge=1,
        description="Do not initiate within this many minutes of Taha's last message",
    )
    proactive_task_check_minutes: int = Field(
        90, ge=5, description="Minimum minutes before an open task may be checked"
    )
    proactive_callback_min_minutes: int = Field(
        90, ge=5, description="Minimum idle minutes before an unfinished thread may be returned to"
    )
    initiative_enabled: bool = Field(
        True, description="Enable the Aylin initiative decision layer"
    )

    # Voice (future-ready)
    voice_enabled: bool = False
    voice_provider: str = Field("none", description="none | elevenlabs | openai | chatterbox")
    
    # ElevenLabs TTS
    elevenlabs_api_key: Optional[str] = Field(None, description="ElevenLabs API key for TTS")
    elevenlabs_voice_id: str = Field(
        "21m00Tcm4TlvDq8ikWAM",  # Rachel (natural female voice)
        description="ElevenLabs voice ID for TTS"
    )
    elevenlabs_model: str = Field("eleven_multilingual_v2", description="ElevenLabs TTS model")
    elevenlabs_output_format: str = Field("mp3_44100_128", description="Audio output format")

    # Chatterbox TTS (preferred for natural voice, supports voice cloning)
    chatterbox_api_key: Optional[str] = Field(None, description="Chatterbox API key (if using remote service)")
    chatterbox_tts_url: Optional[str] = Field(
        None,
        description="Chatterbox TTS service URL, e.g. http://127.0.0.1:8001 "
        "(must match CHATTERBOX_PORT used to start services/chatterbox)",
    )
    chatterbox_voice_id: Optional[str] = Field(None, description="Chatterbox voice ID or reference voice path")
    chatterbox_voice_reference: Optional[str] = Field(
        None,
        description="Path to a reference WAV used for Chatterbox native zero-shot voice "
        "conditioning (sent as audio_prompt_path). Leave unset to use the model "
        "default voice. e.g. assets/voices/aylin_reference.wav",
    )
    chatterbox_exaggeration: float = Field(0.5, ge=0.0, le=2.0, description="Emotion exaggeration (0.5 is neutral)")
    chatterbox_cfg_weight: float = Field(0.5, ge=0.0, le=1.0, description="CFG/Pace control")
    chatterbox_temperature: float = Field(0.8, ge=0.05, le=5.0, description="Sampling temperature")
    chatterbox_timeout: float = Field(
        90.0, gt=0.0, description="Chatterbox synthesis timeout in seconds"
    )
    chatterbox_health_timeout: float = Field(
        5.0, gt=0.0, description="Chatterbox /health probe timeout in seconds"
    )

    # Voice receive + STT (Phase 4A "ears")
    voice_receive_enabled: bool = Field(
        True, description="Master switch for the !voice listening session"
    )
    stt_model: str = Field(
        "Systran/faster-whisper-tiny",
        description="Whisper model id/handle for faster-whisper",
    )
    stt_compute_type: str = Field("int8", description="faster-whisper compute type (int8 is lightest)")
    stt_device: str = Field("cpu", description="faster-whisper device (cpu only on this setup)")
    stt_language: Optional[str] = Field(
        None, description="Force a language (e.g. 'en'); None = auto-detect"
    )
    stt_initial_prompt: str = Field(
        "",
        description="Optional code-mixed Hinglish/Roman-Urdu biasing hint for Whisper",
    )
    stt_beam_size: int = Field(5, ge=1, le=10)
    stt_min_speech_seconds: float = Field(
        0.35, ge=0.05, le=5.0, description="Ignore utterances shorter than this"
    )
    stt_silence_seconds: float = Field(
        0.9, ge=0.1, le=5.0, description="Silence that finalizes an utterance"
    )
    stt_max_utterance_seconds: float = Field(
        12.0, ge=1.0, le=60.0, description="Hard cap on one utterance"
    )
    stt_energy_threshold: float = Field(
        900.0, ge=1.0, le=30000.0, description="RMS (int16) above which a chunk counts as speech"
    )
    voice_session_watch_seconds: float = Field(
        5.0, ge=1.0, le=60.0, description="Voice session health-check interval"
    )

    # Voice conversation lifecycle timeouts (Phase 4B). Generous bounds that
    # only kick in so a slow/failed component can never wedge the session.
    voice_stt_timeout_seconds: float = Field(
        60.0, gt=0.0, description="Max seconds a single STT call may take"
    )
    voice_llm_timeout_seconds: float = Field(
        120.0, gt=0.0, description="Max seconds the conversation brain may take per voice turn"
    )
    voice_tts_timeout_seconds: float = Field(
        120.0, gt=0.0, description="Max seconds Chatterbox TTS synthesis may take"
    )
    voice_turn_timeout_seconds: float = Field(
        300.0, gt=0.0, description="Max seconds for one full voice turn (brain->TTS->playback)"
    )
    voice_stop_wait_seconds: float = Field(
        30.0, gt=0.0, description="Max seconds to wait for in-flight work when stopping"
    )

    # Logging
    log_level: str = Field("INFO")
    log_file: Path = Field(default_factory=lambda: PROJECT_ROOT / "logs" / "aylin.log")

    # Dataset Logging (Optional - for future fine-tuning dataset creation)
    dataset_logging_enabled: bool = Field(False, description="Enable conversation quality logging for dataset creation")
    dataset_log_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "logs" / "dataset_logs")

    # Paths
    prompts_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "prompts")

    @field_validator("database_path", "log_file", "prompts_dir", mode="before")
    @classmethod
    def resolve_path(cls, value: str | Path) -> Path:
        path = Path(value)
        if not path.is_absolute():
            return PROJECT_ROOT / path
        return path

    @field_validator(
        "proactive_quiet_hours_start", "proactive_quiet_hours_end", mode="after"
    )
    @classmethod
    def validate_quiet_hours(cls, value: str) -> str:
        parts = value.split(":")
        if len(parts) != 2:
            raise ValueError(f"Quiet hours must be HH:MM, got {value!r}")
        hour, minute = int(parts[0]), int(parts[1])
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"Quiet hours out of range: {value!r}")
        return f"{hour:02d}:{minute:02d}"

    def quiet_hours_window(self) -> tuple[time, time]:
        """Parsed (start, end) quiet-hours window in scheduler-local time."""
        start_h, start_m = (int(p) for p in self.proactive_quiet_hours_start.split(":"))
        end_h, end_m = (int(p) for p in self.proactive_quiet_hours_end.split(":"))
        return time(start_h, start_m), time(end_h, end_m)

    @property
    def proactive_active(self) -> bool:
        """Both switches must be on for Aylin to initiate conversation."""
        return self.proactive_messages_enabled and self.proactive_enabled


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton."""
    return Settings()
