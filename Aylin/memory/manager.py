"""Central memory orchestrator."""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from config.settings import Settings
from database.connection import DatabaseConnection
from database.models import ConversationMessage, LongTermMemory
from database.repositories.conversation_repo import ConversationRepository
from database.repositories.memory_repo import MemoryRepository
from memory.extractor import MemoryExtractor
from memory.long_term import LongTermMemoryStore
from memory.ranker import MemoryRanker
from memory.retriever import MemoryRetriever
from memory.short_term import ShortTermMemory
from memory.summarizer import MemorySummarizer

logger = logging.getLogger("aylin.memory")


class MemoryManager:
    """Unified interface for all memory operations."""

    def __init__(
        self,
        db: DatabaseConnection,
        settings: Settings,
        response_generator=None,
        personality_engine=None,
    ) -> None:
        conv_repo = ConversationRepository(db)
        mem_repo = MemoryRepository(db)

        self.short_term = ShortTermMemory(conv_repo, settings.short_term_message_limit)
        self.long_term = LongTermMemoryStore(mem_repo)
        self.retriever = MemoryRetriever(mem_repo)
        self.ranker = MemoryRanker()
        self._db = db
        self._mem_repo = mem_repo
        self._conv_repo = conv_repo
        self._settings = settings

        self._extractor: Optional[MemoryExtractor] = None
        self._summarizer: Optional[MemorySummarizer] = None
        self._background_tasks: set[asyncio.Task] = set()

        if response_generator and personality_engine:
            self._extractor = MemoryExtractor(
                self.long_term,
                response_generator,
                personality_engine,
                settings.memory_importance_threshold,
            )
            self._summarizer = MemorySummarizer(
                conv_repo,
                response_generator,
                personality_engine,
            )

    def wire_generators(self, response_generator, personality_engine) -> None:
        """Late-bind LLM dependencies to avoid circular imports."""
        self._extractor = MemoryExtractor(
            self.long_term,
            response_generator,
            personality_engine,
            self._settings.memory_importance_threshold,
        )
        self._summarizer = MemorySummarizer(
            self._conv_repo,
            response_generator,
            personality_engine,
        )

    async def get_context_memories(
        self,
        user_id: int,
        query: str,
    ) -> list[LongTermMemory]:
        """Retrieve and rank relevant memories for current query."""
        candidates = await self.retriever.retrieve(
            user_id,
            query,
            limit=self._settings.long_term_memory_top_k * 3,
        )
        terms = self.retriever._extract_terms(query)
        ranked = self.ranker.rank(
            candidates,
            terms,
            top_k=self._settings.long_term_memory_top_k,
        )
        for memory in ranked:
            if memory.id:
                await self.long_term.record_access(memory.id)
        return ranked

    async def record_exchange(
        self,
        user_id: int,
        user_message: str,
        assistant_reply: str,
        channel_id: int | None = None,
        emotion: str | None = None,
        source: str = "text",
        is_proactive: bool = False,
    ) -> None:
        """Store exchange in short-term and trigger extraction.

        ``source`` is recorded in the message metadata so voice and text input
        share one pipeline while remaining distinguishable ("voice" vs "text").

        ``is_proactive`` marks synthetic proactive exchanges that should not
        pollute conversation history or trigger memory extraction.
        """
        # Proactive messages use synthetic user_message markers like
        # "[proactive:morning]" which must not appear as genuine user turns
        # in conversation history. Store only the assistant reply.
        if is_proactive:
            await self.short_term.add_assistant_message(
                user_id, assistant_reply, channel_id, emotion
            )
            # Do not run memory extraction on synthetic proactive exchanges
            return

        user_msg = await self.short_term.add_user_message(
            user_id, user_message, channel_id, metadata={"source": source}
        )
        asst_msg = await self.short_term.add_assistant_message(
            user_id, assistant_reply, channel_id, emotion
        )

        # Extraction and summarization are LLM calls that can take tens of
        # seconds on local CPU inference. The short-term exchange above is
        # already persisted, so the user's reply must not wait on them — they
        # run as one ordered background task after the turn. Memory behavior is
        # unchanged; only the timing moves off the reply critical path.
        if self._extractor or self._summarizer:
            self._spawn_background(
                self._run_post_turn_memory(
                    user_id=user_id,
                    user_message=user_message,
                    assistant_reply=assistant_reply,
                    source_message_id=asst_msg.id,
                ),
                label="post-turn memory",
            )

    async def _run_post_turn_memory(
        self,
        user_id: int,
        user_message: str,
        assistant_reply: str,
        source_message_id: Optional[int],
    ) -> None:
        """Extract memories then summarize — sequential, off the reply path."""
        if (
            self._settings.memory_extraction_enabled
            and self._extractor
            and len(user_message) > 10
        ):
            try:
                await self._extractor.extract_and_store(
                    user_id,
                    user_message,
                    assistant_reply,
                    source_message_id=source_message_id,
                )
            except Exception:
                logger.exception("Memory extraction failed")

        if self._summarizer:
            try:
                await self._summarizer.maybe_summarize(user_id)
            except Exception:
                logger.exception("Summarization failed")

    def _spawn_background(self, coro, *, label: str) -> None:
        """Detach a coroutine from the caller, tracking it for shutdown."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            logger.warning("No running event loop; skipping %s", label)
            return
        task = loop.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._on_background_done)

    def _on_background_done(self, task: asyncio.Task) -> None:
        self._background_tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error("Background task failed: %s", exc, exc_info=exc)

    async def drain_background(self) -> None:
        """Await all in-flight background memory tasks (call on shutdown)."""
        if not self._background_tasks:
            return
        pending = list(self._background_tasks)
        logger.info("Draining %d background memory task(s)", len(pending))
        await asyncio.gather(*pending, return_exceptions=True)

    async def get_recent_messages(self, user_id: int) -> list[ConversationMessage]:
        return await self.short_term.get_messages(user_id)

    async def get_conversation_summary(self, user_id: int) -> str | None:
        if self._summarizer:
            return await self._summarizer.get_latest_summary(user_id)
        return None

    async def routine_sent_today(self, user_id: int, routine_type: str) -> bool:
        return await self._mem_repo.routine_sent_today(user_id, routine_type)

    async def log_routine(self, user_id: int, routine_type: str, content: str) -> None:
        await self._mem_repo.log_routine(user_id, routine_type, content)

    async def recent_proactive_messages(self, user_id: int, limit: int = 5) -> list[str]:
        """Recently sent proactive message contents (for duplicate-topic checks)."""
        return await self._mem_repo.recent_routines(user_id, limit=limit)

    async def proactive_count_today(self, user_id: int) -> int:
        """How many proactive messages were already sent to this user today."""
        return await self._mem_repo.count_routines_today(user_id)

    async def has_relevant_memories(self, user_id: int, query: str) -> bool:
        """Cheap relevance probe — no access counting, no ranking side effects."""
        if not self.retriever._extract_terms(query or ""):
            return False
        matches = await self.retriever.retrieve(user_id, query, limit=3)
        return bool(matches)
