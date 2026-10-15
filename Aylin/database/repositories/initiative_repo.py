"""Repository for initiative-layer state: recent actions and pending tasks."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from database.connection import DatabaseConnection


class PendingTask:
    """A small task Aylin gave Taha (or a check-in she owes him)."""

    def __init__(self, id: int, user_id: int, task_text: str, status: str, created_at: datetime) -> None:
        self.id = id
        self.user_id = user_id
        self.task_text = task_text
        self.status = status
        self.created_at = created_at

    @property
    def age_minutes(self) -> float:
        delta = datetime.utcnow() - self.created_at
        return delta.total_seconds() / 60.0


class InitiativeRepository:
    """Persists recent conversational actions and lightweight pending tasks."""

    def __init__(self, db: DatabaseConnection) -> None:
        self._db = db

    # ----- initiative log -----

    async def log_action(self, user_id: int, action: str) -> None:
        await self._db.execute(
            "INSERT INTO initiative_log (user_id, action) VALUES (?, ?)",
            (user_id, action),
        )

    async def recent_actions(self, user_id: int, limit: int = 8) -> list[str]:
        """Most recent actions, oldest first."""
        rows = await self._db.fetchall(
            """
            SELECT action FROM initiative_log
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (user_id, limit),
        )
        return [row["action"] for row in reversed(rows)]

    async def action_count_since_minutes(
        self, user_id: int, action: str, minutes: int
    ) -> int:
        row = await self._db.fetchone(
            """
            SELECT COUNT(*) AS n FROM initiative_log
            WHERE user_id = ? AND action = ?
              AND created_at >= datetime('now', ?)
            """,
            (user_id, action, f"-{int(minutes)} minutes"),
        )
        return int(row["n"]) if row else 0

    async def prune_actions(self, user_id: int, keep: int = 50) -> None:
        await self._db.execute(
            """
            DELETE FROM initiative_log
            WHERE user_id = ?
              AND id NOT IN (
                  SELECT id FROM initiative_log
                  WHERE user_id = ?
                  ORDER BY id DESC
                  LIMIT ?
              )
            """,
            (user_id, user_id, keep),
        )

    # ----- pending tasks -----

    async def add_task(self, user_id: int, task_text: str) -> int:
        cursor = await self._db.execute(
            """
            INSERT INTO pending_tasks (user_id, task_text)
            VALUES (?, ?)
            """,
            (user_id, task_text),
        )
        return int(cursor.lastrowid)

    async def get_open_task(self, user_id: int) -> Optional[PendingTask]:
        row = await self._db.fetchone(
            """
            SELECT * FROM pending_tasks
            WHERE user_id = ? AND status = 'open'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (user_id,),
        )
        return self._row_to_task(row) if row else None

    async def mark_checked(self, task_id: int) -> None:
        await self._db.execute(
            "UPDATE pending_tasks SET status = 'checked' WHERE id = ?",
            (task_id,),
        )

    async def resolve_task(self, task_id: int, status: str = "done") -> None:
        await self._db.execute(
            """
            UPDATE pending_tasks
            SET status = ?, resolved_at = datetime('now')
            WHERE id = ?
            """,
            (status, task_id),
        )

    async def resolve_open_task_if_mentioned(self, user_id: int, text: str) -> bool:
        """Heuristic completion detection: user says the task is done."""
        lowered = text.lower()
        markers = (
            "done",
            "ho gaya",
            "hogaya",
            "ho gya",
            "khatam",
            "finish",
            "finished",
            "complete",
            "completed",
            "kar diya",
            "kr diya",
            "kiya",
            "kiye",
        )
        if not any(m in lowered for m in markers):
            return False
        task = await self.get_open_task(user_id)
        if not task:
            return False
        await self.resolve_task(task_id=task.id, status="done")
        return True

    def _row_to_task(self, row) -> PendingTask:
        return PendingTask(
            id=row["id"],
            user_id=row["user_id"],
            task_text=row["task_text"],
            status=row["status"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )
