"""Conversation history repository."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from database.connection import DatabaseConnection
from database.models import ConversationMessage


class ConversationRepository:
    """CRUD for conversation messages."""

    def __init__(self, db: DatabaseConnection) -> None:
        self._db = db

    async def add_message(
        self,
        user_id: int,
        role: str,
        content: str,
        channel_id: Optional[int] = None,
        emotion: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> ConversationMessage:
        cursor = await self._db.execute(
            """
            INSERT INTO conversations (user_id, role, content, channel_id, emotion, metadata)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                role,
                content,
                channel_id,
                emotion,
                json.dumps(metadata or {}),
            ),
        )
        msg_id = cursor.lastrowid
        row = await self._db.fetchone(
            "SELECT * FROM conversations WHERE id = ?",
            (msg_id,),
        )
        assert row is not None
        return self._row_to_model(row)

    async def get_recent_messages(
        self,
        user_id: int,
        limit: int = 20,
    ) -> list[ConversationMessage]:
        rows = await self._db.fetchall(
            """
            SELECT * FROM conversations
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        messages = [self._row_to_model(row) for row in rows]
        messages.reverse()
        return messages

    async def get_messages_since(
        self,
        user_id: int,
        since: datetime,
    ) -> list[ConversationMessage]:
        rows = await self._db.fetchall(
            """
            SELECT * FROM conversations
            WHERE user_id = ? AND created_at >= ?
            ORDER BY created_at ASC
            """,
            (user_id, since.isoformat()),
        )
        return [self._row_to_model(row) for row in rows]

    async def count_messages(self, user_id: int) -> int:
        row = await self._db.fetchone(
            "SELECT COUNT(*) as cnt FROM conversations WHERE user_id = ?",
            (user_id,),
        )
        return row["cnt"] if row else 0

    async def save_summary(
        self,
        user_id: int,
        summary: str,
        message_count: int,
        period_start: datetime,
        period_end: datetime,
    ) -> None:
        await self._db.execute(
            """
            INSERT INTO conversation_summaries
            (user_id, summary, message_count, period_start, period_end)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                user_id,
                summary,
                message_count,
                period_start.isoformat(),
                period_end.isoformat(),
            ),
        )

    async def get_latest_summary(self, user_id: int) -> Optional[str]:
        row = await self._db.fetchone(
            """
            SELECT summary FROM conversation_summaries
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (user_id,),
        )
        return row["summary"] if row else None

    def _row_to_model(self, row) -> ConversationMessage:
        return ConversationMessage(
            id=row["id"],
            user_id=row["user_id"],
            role=row["role"],
            content=row["content"],
            channel_id=row["channel_id"],
            emotion=row["emotion"],
            metadata=json.loads(row["metadata"] or "{}"),
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
        )
