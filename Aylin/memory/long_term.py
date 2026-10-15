"""Long-term memory persistence layer."""

from __future__ import annotations

from typing import Optional

from database.models import LongTermMemory
from database.repositories.memory_repo import MemoryRepository


class LongTermMemoryStore:
    """CRUD wrapper for long-term memories."""

    def __init__(self, memory_repo: MemoryRepository) -> None:
        self._repo = memory_repo

    async def store(
        self,
        user_id: int,
        content: str,
        category: str,
        importance: float,
        source_message_id: Optional[int] = None,
    ) -> LongTermMemory:
        await self._repo.deactivate_similar(user_id, content)
        return await self._repo.add_memory(
            user_id=user_id,
            content=content,
            category=category,
            importance=importance,
            source_message_id=source_message_id,
        )

    async def get_all_active(self, user_id: int, limit: int = 100) -> list[LongTermMemory]:
        return await self._repo.get_active_memories(user_id, limit)

    async def record_access(self, memory_id: int) -> None:
        await self._repo.record_access(memory_id)
