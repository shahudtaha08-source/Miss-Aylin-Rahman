"""Short-term conversation memory (recent messages)."""

from __future__ import annotations

from database.models import ConversationMessage
from database.repositories.conversation_repo import ConversationRepository


class ShortTermMemory:
    """Manages recent conversation context window."""

    def __init__(
        self,
        conversation_repo: ConversationRepository,
        message_limit: int = 20,
    ) -> None:
        self._repo = conversation_repo
        self._limit = message_limit

    async def get_messages(self, user_id: int) -> list[ConversationMessage]:
        return await self._repo.get_recent_messages(user_id, self._limit)

    async def add_user_message(
        self,
        user_id: int,
        content: str,
        channel_id: int | None = None,
        metadata: dict | None = None,
    ) -> ConversationMessage:
        return await self._repo.add_message(
            user_id=user_id,
            role="user",
            content=content,
            channel_id=channel_id,
            metadata=metadata,
        )

    async def add_assistant_message(
        self,
        user_id: int,
        content: str,
        channel_id: int | None = None,
        emotion: str | None = None,
    ) -> ConversationMessage:
        return await self._repo.add_message(
            user_id=user_id,
            role="assistant",
            content=content,
            channel_id=channel_id,
            emotion=emotion,
        )
