"""Conversation summarization for long-term context compression."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

from database.repositories.conversation_repo import ConversationRepository

if TYPE_CHECKING:
    from brain.response_generator import ResponseGenerator
    from personality.engine import PersonalityEngine

logger = logging.getLogger("aylin.memory.summarizer")

SUMMARY_THRESHOLD = 50


class MemorySummarizer:
    """Summarizes old conversations to compress context."""

    def __init__(
        self,
        conversation_repo: ConversationRepository,
        response_generator: ResponseGenerator,
        personality_engine: PersonalityEngine,
    ) -> None:
        self._repo = conversation_repo
        self._generator = response_generator
        self._personality = personality_engine

    async def maybe_summarize(self, user_id: int) -> str | None:
        """Summarize if message count exceeds threshold."""
        count = await self._repo.count_messages(user_id)
        if count < SUMMARY_THRESHOLD or count % SUMMARY_THRESHOLD != 0:
            return None

        messages = await self._repo.get_recent_messages(user_id, SUMMARY_THRESHOLD)
        if len(messages) < 10:
            return None

        summary = await self._generator.summarize_conversation(
            summary_prompt=self._personality.summary_prompt,
            messages=messages,
        )

        period_start = messages[0].created_at or datetime.utcnow()
        period_end = messages[-1].created_at or datetime.utcnow()

        await self._repo.save_summary(
            user_id=user_id,
            summary=summary,
            message_count=len(messages),
            period_start=period_start,
            period_end=period_end,
        )
        logger.info("Created conversation summary for user %s", user_id)
        return summary

    async def get_latest_summary(self, user_id: int) -> str | None:
        return await self._repo.get_latest_summary(user_id)
