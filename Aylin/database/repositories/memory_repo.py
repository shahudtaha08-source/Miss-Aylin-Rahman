"""Long-term memory repository."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from database.connection import DatabaseConnection
from database.models import LongTermMemory


class MemoryRepository:
    """CRUD for long-term memories."""

    def __init__(self, db: DatabaseConnection) -> None:
        self._db = db

    async def add_memory(
        self,
        user_id: int,
        content: str,
        category: str,
        importance: float,
        source_message_id: Optional[int] = None,
        embedding_hint: Optional[str] = None,
    ) -> LongTermMemory:
        cursor = await self._db.execute(
            """
            INSERT INTO long_term_memories
            (user_id, content, category, importance, source_message_id, embedding_hint)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, content, category, importance, source_message_id, embedding_hint),
        )
        memory_id = cursor.lastrowid
        row = await self._db.fetchone(
            "SELECT * FROM long_term_memories WHERE id = ?",
            (memory_id,),
        )
        assert row is not None
        return self._row_to_model(row)

    async def get_active_memories(self, user_id: int, limit: int = 100) -> list[LongTermMemory]:
        rows = await self._db.fetchall(
            """
            SELECT * FROM long_term_memories
            WHERE user_id = ? AND is_active = 1
            ORDER BY importance DESC, updated_at DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        return [self._row_to_model(row) for row in rows]

    async def search_memories(
        self,
        user_id: int,
        query_terms: list[str],
        limit: int = 20,
    ) -> list[LongTermMemory]:
        if not query_terms:
            return await self.get_active_memories(user_id, limit)

        conditions = " OR ".join(["content LIKE ?"] * len(query_terms))
        params: list = [user_id]
        params.extend(f"%{term}%" for term in query_terms)

        rows = await self._db.fetchall(
            f"""
            SELECT * FROM long_term_memories
            WHERE user_id = ? AND is_active = 1 AND ({conditions})
            ORDER BY importance DESC
            LIMIT ?
            """,
            tuple(params + [limit]),
        )
        return [self._row_to_model(row) for row in rows]

    async def record_access(self, memory_id: int) -> None:
        await self._db.execute(
            """
            UPDATE long_term_memories SET
                access_count = access_count + 1,
                last_accessed_at = datetime('now'),
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (memory_id,),
        )

    async def deactivate_similar(self, user_id: int, content: str) -> None:
        """Soft-deactivate memories that are near-duplicates."""
        await self._db.execute(
            """
            UPDATE long_term_memories SET is_active = 0, updated_at = datetime('now')
            WHERE user_id = ? AND is_active = 1 AND content = ?
            """,
            (user_id, content),
        )

    async def update_importance(self, memory_id: int, importance: float) -> None:
        await self._db.execute(
            """
            UPDATE long_term_memories SET importance = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (importance, memory_id),
        )

    async def log_routine(
        self,
        user_id: int,
        routine_type: str,
        message_content: str,
    ) -> None:
        await self._db.execute(
            """
            INSERT INTO daily_routine_logs (user_id, routine_type, message_content)
            VALUES (?, ?, ?)
            """,
            (user_id, routine_type, message_content),
        )

    async def routine_sent_today(self, user_id: int, routine_type: str) -> bool:
        row = await self._db.fetchone(
            """
            SELECT 1 FROM daily_routine_logs
            WHERE user_id = ? AND routine_type = ?
            AND date(sent_at, 'localtime') = date('now', 'localtime')
            LIMIT 1
            """,
            (user_id, routine_type),
        )
        return row is not None

    async def count_routines_today(self, user_id: int) -> int:
        row = await self._db.fetchone(
            """
            SELECT COUNT(*) AS c FROM daily_routine_logs
            WHERE user_id = ?
            AND date(sent_at, 'localtime') = date('now', 'localtime')
            """,
            (user_id,),
        )
        return int(row["c"]) if row and row["c"] is not None else 0

    async def recent_routines(self, user_id: int, limit: int = 5) -> list[str]:
        """Most recently sent proactive message contents (for duplicate checks)."""
        rows = await self._db.fetchall(
            """
            SELECT message_content FROM daily_routine_logs
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        return [row["message_content"] for row in rows]

    def _row_to_model(self, row) -> LongTermMemory:
        return LongTermMemory(
            id=row["id"],
            user_id=row["user_id"],
            content=row["content"],
            category=row["category"],
            importance=row["importance"],
            access_count=row["access_count"],
            last_accessed_at=(
                datetime.fromisoformat(row["last_accessed_at"])
                if row["last_accessed_at"]
                else None
            ),
            source_message_id=row["source_message_id"],
            embedding_hint=row["embedding_hint"],
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
            updated_at=datetime.fromisoformat(row["updated_at"]) if row["updated_at"] else None,
        )
