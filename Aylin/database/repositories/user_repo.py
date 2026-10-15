"""User profile repository."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from database.connection import DatabaseConnection
from database.models import UserProfile


class UserRepository:
    """CRUD operations for user profiles."""

    def __init__(self, db: DatabaseConnection) -> None:
        self._db = db

    async def get_or_create(
        self,
        user_id: int,
        username: str,
        display_name: str,
    ) -> UserProfile:
        existing = await self.get(user_id)
        if existing:
            if existing.username != username or existing.display_name != display_name:
                await self._db.execute(
                    """
                    UPDATE users SET username = ?, display_name = ?, updated_at = datetime('now')
                    WHERE user_id = ?
                    """,
                    (username, display_name, user_id),
                )
                existing.username = username
                existing.display_name = display_name
            return existing

        await self._db.execute(
            """
            INSERT INTO users (user_id, username, display_name)
            VALUES (?, ?, ?)
            """,
            (user_id, username, display_name),
        )
        profile = await self.get(user_id)
        assert profile is not None
        return profile

    async def get(self, user_id: int) -> Optional[UserProfile]:
        row = await self._db.fetchone(
            "SELECT * FROM users WHERE user_id = ?",
            (user_id,),
        )
        if not row:
            return None
        return self._row_to_model(row)

    async def update_mood(self, user_id: int, mood: str) -> None:
        await self._db.execute(
            """
            UPDATE users SET current_mood = ?, updated_at = datetime('now')
            WHERE user_id = ?
            """,
            (mood, user_id),
        )
        await self._db.execute(
            "INSERT INTO mood_history (user_id, mood) VALUES (?, ?)",
            (user_id, mood),
        )

    async def record_interaction(self, user_id: int) -> None:
        await self._db.execute(
            """
            UPDATE users SET
                last_interaction_at = datetime('now'),
                total_messages = total_messages + 1,
                updated_at = datetime('now')
            WHERE user_id = ?
            """,
            (user_id,),
        )

    async def record_proactive(self, user_id: int) -> None:
        await self._db.execute(
            """
            UPDATE users SET last_proactive_at = datetime('now'), updated_at = datetime('now')
            WHERE user_id = ?
            """,
            (user_id,),
        )

    async def update_relationship(self, user_id: int, delta: float) -> None:
        await self._db.execute(
            """
            UPDATE users SET
                relationship_level = MIN(1.0, MAX(0.0, relationship_level + ?)),
                updated_at = datetime('now')
            WHERE user_id = ?
            """,
            (delta, user_id),
        )

    async def update_preferences(self, user_id: int, preferences: dict[str, Any]) -> None:
        await self._db.execute(
            """
            UPDATE users SET preferences = ?, updated_at = datetime('now')
            WHERE user_id = ?
            """,
            (json.dumps(preferences), user_id),
        )

    def _row_to_model(self, row) -> UserProfile:
        return UserProfile(
            user_id=row["user_id"],
            username=row["username"],
            display_name=row["display_name"],
            current_mood=row["current_mood"],
            relationship_level=row["relationship_level"],
            last_interaction_at=self._parse_dt(row["last_interaction_at"]),
            last_proactive_at=self._parse_dt(row["last_proactive_at"]),
            total_messages=row["total_messages"],
            preferences=json.loads(row["preferences"] or "{}"),
            created_at=self._parse_dt(row["created_at"]),
            updated_at=self._parse_dt(row["updated_at"]),
        )

    @staticmethod
    def _parse_dt(value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        return datetime.fromisoformat(value)
