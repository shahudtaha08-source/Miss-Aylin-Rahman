"""Extracts important memories from conversations using LLM."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Optional

from memory.long_term import LongTermMemoryStore

if TYPE_CHECKING:
    from brain.response_generator import ResponseGenerator
    from personality.engine import PersonalityEngine

logger = logging.getLogger("aylin.memory.extractor")


class MemoryExtractor:
    """Uses LLM to extract storable memories from exchanges."""

    VALID_CATEGORIES = {"fact", "preference", "event", "emotion", "goal"}

    # First-person / Aylin-subject markers. Long-term memories are supposed to
    # describe Taha in the third person; a memory that talks about "Aylin" or
    # in the first person is assistant-generated roleplay, not a real-world
    # fact, and must not be stored (it gets re-injected as "relevant memory"
    # and makes Aylin repeat her own canned lines).
    _ASSISTANT_ROLEPLAY_PREFIXES = (
        "aylin", "main", "maine", "meri", "mera", "mere",
        "mujhe", "mujh", "hum", "ham",
    )
    _AYLIN_TOKEN_RE = re.compile(r"\baylin\b", re.IGNORECASE)

    @classmethod
    def _looks_like_assistant_roleplay(cls, content: str) -> bool:
        """True when a candidate memory is about Aylin/first-person roleplay.

        Conservative by design: memories are required to be third-person facts
        about Taha, so a first-person or "Aylin"-subject statement is never a
        safe long-term memory.
        """
        lowered = content.strip().lower()
        return lowered.startswith(cls._ASSISTANT_ROLEPLAY_PREFIXES) or bool(
            cls._AYLIN_TOKEN_RE.search(lowered)
        )

    def __init__(
        self,
        long_term_store: LongTermMemoryStore,
        response_generator: ResponseGenerator,
        personality_engine: PersonalityEngine,
        importance_threshold: float = 0.55,
    ) -> None:
        self._store = long_term_store
        self._generator = response_generator
        self._personality = personality_engine
        self._threshold = importance_threshold

    async def extract_and_store(
        self,
        user_id: int,
        user_message: str,
        assistant_reply: str,
        source_message_id: Optional[int] = None,
    ) -> list[str]:
        """Extract memories from exchange and persist important ones."""
        existing = await self._store.get_all_active(user_id, limit=10)
        raw_memories = await self._generator.extract_memories(
            extraction_prompt=self._personality.extraction_prompt,
            user_message=user_message,
            assistant_reply=assistant_reply,
            existing_memories=existing,
        )

        stored: list[str] = []
        for item in raw_memories:
            content = item.get("content", "").strip()
            if not content or len(content) < 5:
                continue

            if self._looks_like_assistant_roleplay(content):
                logger.debug(
                    "Skipping assistant-roleplay memory: %s", content[:60]
                )
                continue

            importance = float(item.get("importance", 0.5))
            if importance < self._threshold:
                continue

            category = item.get("category", "fact")
            if category not in self.VALID_CATEGORIES:
                category = "fact"

            await self._store.store(
                user_id=user_id,
                content=content,
                category=category,
                importance=min(1.0, importance),
                source_message_id=source_message_id,
            )
            stored.append(content)
            logger.info("Stored memory [%s]: %s", category, content[:60])

        return stored
