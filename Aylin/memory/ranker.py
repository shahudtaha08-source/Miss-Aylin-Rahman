"""Memory ranking by relevance, importance, and recency."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Optional

from database.models import LongTermMemory


class MemoryRanker:
    """Ranks memories for context injection."""

    def rank(
        self,
        memories: list[LongTermMemory],
        query_terms: list[str],
        top_k: int = 8,
    ) -> list[LongTermMemory]:
        if not memories:
            return []

        scored = [
            (self._score(memory, query_terms), memory)
            for memory in memories
        ]
        scored.sort(key=lambda x: x[0], reverse=True)
        return [m for _, m in scored[:top_k]]

    def _score(self, memory: LongTermMemory, query_terms: list[str]) -> float:
        importance = memory.importance * 0.45
        recency = self._recency_score(memory.updated_at or memory.created_at) * 0.25
        relevance = self._relevance_score(memory.content, query_terms) * 0.25
        access_boost = min(0.05, memory.access_count * 0.005)
        return importance + recency + relevance + access_boost

    @staticmethod
    def _recency_score(dt: Optional[datetime]) -> float:
        if not dt:
            return 0.3
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - dt).total_seconds() / 86400
        return math.exp(-age_days / 30)

    @staticmethod
    def _relevance_score(content: str, query_terms: list[str]) -> float:
        if not query_terms:
            return 0.5
        lowered = content.lower()
        matches = sum(1 for term in query_terms if term in lowered)
        return min(1.0, matches / max(1, len(query_terms)))
