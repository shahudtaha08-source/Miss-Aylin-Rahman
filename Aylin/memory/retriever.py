"""Memory retrieval using keyword and semantic hints."""

from __future__ import annotations

import re
from typing import Set

from database.models import LongTermMemory
from database.repositories.memory_repo import MemoryRepository


class MemoryRetriever:
    """Retrieves relevant memories for a given query."""

    STOP_WORDS: Set[str] = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been",
        "have", "has", "had", "do", "does", "did", "will", "would",
        "could", "should", "may", "might", "must", "shall",
        "i", "you", "he", "she", "it", "we", "they", "me", "him", "her",
        "my", "your", "his", "its", "our", "their",
        "ka", "ki", "ke", "ko", "se", "mein", "hai", "hain", "tha", "thi",
        "kya", "aur", "ya", "toh", "bhi", "nahi", "na",
    }

    def __init__(self, memory_repo: MemoryRepository) -> None:
        self._repo = memory_repo

    async def retrieve(
        self,
        user_id: int,
        query: str,
        limit: int = 20,
    ) -> list[LongTermMemory]:
        terms = self._extract_terms(query)
        if not terms:
            return await self._repo.get_active_memories(user_id, limit)
        return await self._repo.search_memories(user_id, terms, limit)

    def _extract_terms(self, query: str) -> list[str]:
        words = re.findall(r"[a-zA-Z\u0600-\u06FF]{3,}", query.lower())
        terms = [w for w in words if w not in self.STOP_WORDS]
        return terms[:15]
