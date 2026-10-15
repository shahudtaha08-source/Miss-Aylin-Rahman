"""Async SQLite connection manager with schema initialization."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import aiosqlite

logger = logging.getLogger("aylin.database")

SCHEMA_PATH = Path(__file__).parent / "migrations" / "init_schema.sql"


class DatabaseConnection:
    """Manages async SQLite connection lifecycle."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._connection: Optional[aiosqlite.Connection] = None

    @property
    def path(self) -> Path:
        return self._db_path

    async def connect(self) -> aiosqlite.Connection:
        """Open connection and ensure schema exists."""
        if self._connection is None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = await aiosqlite.connect(self._db_path)
            self._connection.row_factory = aiosqlite.Row
            await self._connection.execute("PRAGMA journal_mode=WAL;")
            await self._connection.execute("PRAGMA foreign_keys=ON;")
            await self._initialize_schema()
            logger.info("Database connected: %s", self._db_path)
        return self._connection

    async def _initialize_schema(self) -> None:
        assert self._connection is not None
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        await self._connection.executescript(schema)
        await self._connection.commit()

    async def close(self) -> None:
        if self._connection:
            await self._connection.close()
            self._connection = None
            logger.info("Database connection closed")

    async def execute(self, query: str, params: tuple = ()) -> aiosqlite.Cursor:
        conn = await self.connect()
        cursor = await conn.execute(query, params)
        await conn.commit()
        return cursor

    async def fetchone(self, query: str, params: tuple = ()) -> Optional[aiosqlite.Row]:
        conn = await self.connect()
        cursor = await conn.execute(query, params)
        return await cursor.fetchone()

    async def fetchall(self, query: str, params: tuple = ()) -> list[aiosqlite.Row]:
        conn = await self.connect()
        cursor = await conn.execute(query, params)
        return await cursor.fetchall()


_db_instance: Optional[DatabaseConnection] = None


def get_database(db_path: Path) -> DatabaseConnection:
    """Get or create database singleton."""
    global _db_instance
    if _db_instance is None:
        _db_instance = DatabaseConnection(db_path)
    return _db_instance
