"""Domain models for database entities."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


@dataclass
class UserProfile:
    """Discord user profile with companion state."""

    user_id: int
    username: str
    display_name: str
    current_mood: str = "thoughtful"
    relationship_level: float = 0.5
    last_interaction_at: Optional[datetime] = None
    last_proactive_at: Optional[datetime] = None
    total_messages: int = 0
    preferences: dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class ConversationMessage:
    """Single message in conversation history."""

    id: Optional[int]
    user_id: int
    role: str  # user | assistant | system
    content: str
    channel_id: Optional[int] = None
    emotion: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None


@dataclass
class LongTermMemory:
    """Persisted long-term memory entry."""

    id: Optional[int]
    user_id: int
    content: str
    category: str  # fact | preference | event | emotion | goal
    importance: float
    access_count: int = 0
    last_accessed_at: Optional[datetime] = None
    source_message_id: Optional[int] = None
    embedding_hint: Optional[str] = None
    is_active: bool = True
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class EmotionState:
    """Current emotional state snapshot."""

    user_id: int
    primary_emotion: str
    intensity: float
    secondary_emotion: Optional[str] = None
    secondary_intensity: float = 0.0
    triggers: list[str] = field(default_factory=list)
    updated_at: Optional[datetime] = None


@dataclass
class DailyRoutineLog:
    """Tracks daily routine messages to avoid duplicates."""

    id: Optional[int]
    user_id: int
    routine_type: str  # morning | evening | idle | custom
    sent_at: datetime
    message_content: str
