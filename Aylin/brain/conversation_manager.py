"""Central conversation orchestrator."""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from typing import Any, Optional

import discord

from brain.context_builder import ContextBuilder
from brain.conversation_state import build_conversation_state
from brain.initiative import InitiativeDecision, InitiativeEngine, InitiativeSignals
from brain.llm_client import LLMResponse
from brain.response_generator import ResponseGenerator
from brain.conversation_logger import ConversationLogger, create_conversation_logger
from config.settings import Settings
from database.repositories.initiative_repo import InitiativeRepository
from database.repositories.user_repo import UserRepository
from emotions.dimensions import MoodDimensions
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager
from personality.engine import PersonalityEngine
from scheduler.proactive_quality import (
    has_human_activity_claim,
    is_duplicate_topic,
    leaks_memory_language,
)

logger = logging.getLogger("aylin.conversation")


@dataclass
class ConversationResponse:
    """Structured response from conversation manager."""

    text: str
    emotion: str
    memories_used: int = 0
    is_proactive: bool = False
    initiative_action: Optional[str] = None


class ConversationManager:
    """Orchestrates personality, emotion, memory, and LLM for each exchange."""

    PROACTIVE_PROMPTS = {
        "morning": (
            "Subah ka waqt hai. Agar genuinely kuch natural ho jo kehna chahiye "
            "(pyari si morning note, ya koi pehli baat jo raat se utthi ho), toh "
            "bolo. Agar kuch meaningful nahi hai, kuch mat bolo."
        ),
        "evening": (
            "Shaam ho gayi. Agar koi natural reason hai baat shuru karne ka — "
            "din ka koi scene, koi pehle ki baat — toh bolo. Warna chup rehna "
            "bhi theek hai, kuch mat bolo."
        ),
        "idle": (
            "Kaafi arse se baat nahi hui — lekin bas waqt guzarna akela reason "
            "nahi hai. Agar koi asli baat hai jo naturally kehni ya poochni ho, "
            "toh bolo. Agar kuch meaningful nahi hai, kuch mat bolo."
        ),
        "task_check": (
            "Tumne pehle Taha se ek chhota kaam karne ko kaha tha (context mein "
            "hai). Agar poochhna natural lage toh ek line mein casually pooch "
            "lo — na interrogation, na reminder-app tone. Agar lagta hai ke ab "
            "poochhna ajeeb lagega, kuch mat bolo."
        ),
        "callback": (
            "Taha ne pehle kuch aisa kaha tha jo adhura reh gaya (context mein "
            "hai). Agar time theek hai aur use uthana naturally lage toh ek line "
            "mein casually pooch lo. Agar ab poochhna natural nahi lagta, kuch "
            "mat bolo."
        ),
        "revisit": (
            "Pehle koi relevant baat hui thi ya koi yaad aati hai (context mein "
            "hai). Use naturally as a reason to start speaking — jaise abhi yaad "
            "aayi ho. Sirf tab bolo jab woh yaad genuinely relevant/meaningful "
            "ho; unrelated purani baat mat uthao. Kuch meaningful nahi toh kuch "
            "mat bolo."
        ),
        "thought": (
            "Ek chhoti si baat hai jo Taha se kehni meaningful lagi. Spontaneous "
            "ho sakti hai, lekin sirf tab jab woh baat asli/natural lagi (ek "
            "observation, ek halki curiosity, ek halka sa mazaak). Agar koi "
            "genuine thought nahi hai, kuch mat bolo."
        ),
    }

    def __init__(
        self,
        settings: Settings,
        user_repo: UserRepository,
        memory_manager: MemoryManager,
        emotion_engine: EmotionEngine,
        personality_engine: PersonalityEngine,
        response_generator: ResponseGenerator,
        context_builder: ContextBuilder,
        initiative_engine: Optional[InitiativeEngine] = None,
        initiative_repo: Optional[InitiativeRepository] = None,
    ) -> None:
        self._settings = settings
        self._users = user_repo
        self._memory = memory_manager
        self._emotions = emotion_engine
        self._personality = personality_engine
        # Hold last debug info for testing/verification
        self._last_debug_info: dict[str, Any] = {}
        self._generator = response_generator
        self._context = context_builder
        self._initiative_engine = initiative_engine or InitiativeEngine()
        self._initiative = initiative_repo
        self._bot: Optional[discord.Client] = None
        
        # Optional conversation logger for dataset creation
        self._conversation_logger = create_conversation_logger(
            log_dir=settings.dataset_log_dir,
            enabled=settings.dataset_logging_enabled,
        )

    async def on_bot_ready(self, bot: discord.Client) -> None:
        self._bot = bot
        logger.info("Conversation manager ready")

    async def handle_message(
        self,
        user_id: int,
        username: str,
        display_name: str,
        content: str,
        channel_id: int,
        attachments: Optional[list[dict[str, str]]] = None,
        source: str = "text",
    ) -> Optional[ConversationResponse]:
        """Process incoming user message and generate reply.

        Args:
            source: Input origin. Only ``"voice"`` differs from a Discord text
                message; everything downstream is the exact same pipeline.
        """
        if not content.strip() and not attachments:
            return None

        profile = await self._users.get_or_create(user_id, username, display_name)
        await self._users.record_interaction(user_id)

        user_text = content.strip() or "[User sent an image]"
        
        # Log user input
        logger.info(
            "[USER INPUT] user_id=%d username=%s content=%s attachments=%d",
            user_id,
            username,
            user_text[:100] + "..." if len(user_text) > 100 else user_text,
            len(attachments) if attachments else 0,
        )
        
        emotion_state = await self._emotions.process_message(user_id, user_text)

        # Has Taha just completed something Aylin asked for? (heuristic)
        open_task = None
        if self._initiative is not None:
            try:
                await self._initiative.resolve_open_task_if_mentioned(user_id, user_text)
                open_task = await self._initiative.get_open_task(user_id)
            except Exception:
                logger.exception("Pending task lookup failed")

        personality_ctx = self._personality.build_context(
            emotion=emotion_state.primary,
            relationship_level=profile.relationship_level,
            user_message=user_text,
            dimensions=emotion_state.dimensions,
        )

        short_term = await self._memory.get_recent_messages(user_id)
        memories = await self._memory.get_context_memories(user_id, user_text)
        summary = await self._memory.get_conversation_summary(user_id)

        # Descriptive snapshot of the thread (topic/tone/energy) — no
        # instructions, no hidden reasoning, derived fresh each turn.
        conv_state = build_conversation_state(short_term, current_user_message=user_text)

        # Initiative layer: an optional, ignorable lean for this turn (internal)
        decision = await self._decide_initiative(
            user_id=user_id,
            user_text=user_text,
            short_term=short_term,
            emotion_state=emotion_state,
            relationship=profile.relationship_level,
            memory_count=len(memories),
            open_task=open_task,
        )

        built = self._context.build_chat_context(
            system_prompt=self._personality.system_prompt,
            personality_context=personality_ctx,
            user_profile=profile,
            emotion_state=emotion_state,
            short_term_messages=short_term,
            relevant_memories=memories,
            user_message=user_text,
            conversation_summary=summary,
            attachments=attachments,
            initiative=decision,
            pending_task=open_task.task_text if open_task else None,
            conversation_state=conv_state,
        )
        
        # Log constructed messages
        logger.debug(
            "[CONSTRUCTED MESSAGES] message_count=%d system_prompt_length=%d",
            len(built.messages),
            len(built.messages[0].content) if built.messages else 0,
        )
        for i, msg in enumerate(built.messages[:3]):  # Log first 3 messages to avoid too much output
            logger.debug(
                "[MESSAGE %d] role=%s content_preview=%s",
                i,
                msg.role,
                (msg.content[:200] + "...") if isinstance(msg.content, str) and len(msg.content) > 200 else msg.content,
            )

        try:
            if attachments and not content.strip():
                llm_response = await self._generator.generate_vision_reply(
                    text="Taha ne image bheji hai. Describe naturally and respond as Aylin.",
                    image_urls=[a["url"] for a in attachments],
                    system_prompt=self._personality.system_prompt,
                )
            else:
                llm_response = await self._generator.generate_reply(built)

            # Capture debug info before checking content
            try:
                # Store relevant debug information for verification
                self._last_debug_info = {
                    "user_message": user_text,
                    "model": llm_response.model,
                    "provider": getattr(llm_response, "provider", None),
                    "api_success": True,
                    "raw_response": llm_response.raw,
                    "extracted_content": llm_response.content,
                    "final_response_source": "LLM",
                    "built_messages": [
                        {"role": msg.role, "content_preview": (msg.content[:200] + "...") if isinstance(msg.content, str) and len(msg.content) > 200 else msg.content}
                        for msg in built.messages
                    ],
                }
            except Exception as exc:
                # In case any attribute missing, ensure fallback info still set
                self._last_debug_info = {
                    "user_message": user_text,
                    "api_success": False,
                    "error": str(exc),
                    "final_response_source": "FALLBACK",
                }
                raise

            if not llm_response.content.strip():
                # A reasoning model can spend every token on hidden reasoning
                # and return nothing. One retry before falling back to a
                # canned apology — an empty reply must never reach Taha.
                logger.warning("[EMPTY REPLY] retrying generation once")
                llm_response = await self._generator.generate_reply(built)

            if not llm_response.content.strip():
                # Treat empty LLM response as fallback scenario
                fallback_text = self._fallback_response(user_text)
                llm_response = LLMResponse(
                    content=fallback_text,
                    model=llm_response.model,
                    prompt_tokens=llm_response.prompt_tokens,
                    completion_tokens=llm_response.completion_tokens,
                    raw=llm_response.raw,
                )
                # Update debug info to indicate fallback used
                self._last_debug_info.update({
                    "final_response_source": "FALLBACK",
                })

        except Exception as exc:
            logger.exception(
                "[AI GENERATION FAILED] user_id=%s user_message=%s error=%s error_type=%s",
                user_id,
                user_text,
                str(exc),
                type(exc).__name__,
            )
            # Record fallback debug info
            self._last_debug_info = {
                "user_message": user_text,
                "api_success": False,
                "provider": None,
                "final_response_source": "FALLBACK",
                "fallback_response": self._fallback_response(user_text),
            }
            return ConversationResponse(
                text=self._fallback_response(user_text),
                emotion=emotion_state.to_mood_label(),
                memories_used=len(memories),
            )

        await self._memory.record_exchange(
            user_id=user_id,
            user_message=user_text,
            assistant_reply=llm_response.content,
            channel_id=channel_id,
            emotion=emotion_state.to_mood_label(),
            source=source,
        )

        # Optional conversation logging for dataset creation
        if self._conversation_logger.is_enabled:
            self._conversation_logger.log_exchange(
                conversation_id=f"{user_id}_{channel_id}",
                user_message=user_text,
                assistant_response=llm_response.content,
                context_metadata={
                    "memory_count": len(memories),
                    "history_count": len(short_term),
                    "is_proactive": False,
                },
                emotion_metadata={
                    "primary": str(emotion_state.primary),
                    "intensity": emotion_state.intensity,
                    "secondary": str(emotion_state.secondary) if emotion_state.secondary else None,
                },
                memory_metadata={
                    "memories_used": len(memories),
                    "memory_ids": [m.id for m in memories if m.id],
                },
            )

        await self._users.update_mood(user_id, emotion_state.to_mood_label())
        await self._users.update_relationship(user_id, 0.002)

        # Record which conversational move Aylin took, so the next turn can
        # avoid repeating it (initiative anti-repeat).
        if decision is not None and self._initiative is not None:
            try:
                await self._initiative.log_action(user_id, decision.action.value)
                await self._initiative.prune_actions(user_id)
            except Exception:
                logger.exception("Failed to record initiative action")

        # Log final parsed response
        logger.info(
            "[FINAL RESPONSE] user_id=%d response_length=%d initiative=%s response_preview=%s",
            user_id,
            len(llm_response.content),
            decision.action.value if decision else "none",
            llm_response.content[:150] + "..." if len(llm_response.content) > 150 else llm_response.content,
        )

        # Update debug info with final successful response
        self._last_debug_info.update({
            "final_response_source": "LLM",
            "provider": getattr(llm_response, "provider", None),
            "extracted_content": llm_response.content,
            "initiative_action": decision.action.value if decision else None,
            "allow_question": decision.allow_question if decision else None,
        })
        return ConversationResponse(
            text=llm_response.content,
            emotion=emotion_state.to_mood_label(),
            memories_used=len(memories),
            initiative_action=decision.action.value if decision else None,
        )

    async def _decide_initiative(
        self,
        user_id: int,
        user_text: str,
        short_term: list,
        emotion_state: Any,
        relationship: float,
        memory_count: int,
        open_task: Any = None,
    ) -> Optional[InitiativeDecision]:
        """Optional lean for this turn, or None. Never raises, never shown to user."""
        if not self._settings.initiative_enabled:
            return None
        try:
            recent_actions: list[str] = []
            if self._initiative is not None:
                recent_actions = await self._initiative.recent_actions(user_id)

            signals = InitiativeSignals(
                user_message=user_text,
                recent_user_messages=[
                    m.content for m in short_term if m.role == "user"
                ],
                recent_assistant_messages=[
                    m.content for m in short_term if m.role == "assistant"
                ],
                recent_actions=recent_actions,
                dimensions=emotion_state.dimensions or MoodDimensions(),
                primary_emotion=str(
                    getattr(emotion_state.primary, "value", emotion_state.primary)
                ),
                relationship_level=relationship,
                memory_count=memory_count,
                open_task_text=open_task.task_text if open_task else None,
                open_task_age_minutes=open_task.age_minutes if open_task else 0.0,
            )
            decision = self._initiative_engine.decide(signals)
            if decision is None:
                logger.info("[INITIATIVE] no lean — normal turn")
            else:
                logger.info(
                    "[INITIATIVE] action=%s allow_question=%s",
                    decision.action.value,
                    decision.allow_question,
                )
            return decision
        except Exception:
            logger.exception("Initiative decision failed — replying normally")
            return None

    @staticmethod
    def _fallback_response(user_message: str) -> str:
        """Generic apology."""
        return "I'm sorry, I'm not sure how to respond to that right now."

    def get_debug_info(self) -> dict:
        """Return the last captured debug information for testing."""
        return self._last_debug_info

    async def generate_proactive_message(
        self,
        user_id: int,
        routine_type: str,
    ) -> Optional[ConversationResponse]:
        """Generate proactive initiation message."""
        if routine_type not in self.PROACTIVE_PROMPTS:
            return None

        profile = await self._users.get(user_id)
        if not profile:
            return None

        if await self._memory.routine_sent_today(user_id, routine_type):
            logger.debug("Routine %s already sent today", routine_type)
            return None

        # Keep the current emotional state — proactive moments must not reset
        # Aylin's mood continuity.
        emotion_state = await self._emotions.get_state(user_id)

        short_term = await self._memory.get_recent_messages(user_id)
        prompt = self.PROACTIVE_PROMPTS[routine_type]
        pending_task_text: Optional[str] = None
        if self._initiative is not None:
            try:
                open_task = await self._initiative.get_open_task(user_id)
                if open_task is not None:
                    pending_task_text = open_task.task_text
            except Exception:
                logger.exception("Pending task lookup failed (proactive)")

        # Retrieve memories relevant to the actual conversation, not to the
        # routine label — random old memories must never be injected.
        last_user_message = next(
            (m.content for m in reversed(short_term) if m.role == "user"), ""
        )
        memory_query = (
            pending_task_text
            if routine_type == "task_check" and pending_task_text
            else (last_user_message or prompt)
        )
        memories = await self._memory.get_context_memories(user_id, memory_query)
        summary = await self._memory.get_conversation_summary(user_id)

        # Use last 6 messages for proactive LLM context, but derive the
        # conversation state from the full window so an unfinished thread that
        # happened a few exchanges back is still visible.
        recent_short_term = short_term[-6:] if len(short_term) > 6 else short_term
        conv_state = build_conversation_state(short_term)

        # Quality gate: do not re-raise a subject Aylin already raised recently.
        # (Compared against the trigger, before any LLM call, so nothing is sent
        # or recorded either way.)
        recent_proactive = await self._memory.recent_proactive_messages(
            user_id, limit=5
        )
        trigger = self._proactive_trigger_text(
            routine_type, conv_state, pending_task_text, last_user_message
        )
        if is_duplicate_topic(trigger, recent_proactive):
            logger.info(
                "Proactive %s skipped: topic already raised recently", routine_type
            )
            return None

        personality_ctx = self._personality.build_context(
            emotion=emotion_state.primary,
            relationship_level=profile.relationship_level,
            user_message=prompt,
            is_proactive=True,
            dimensions=emotion_state.dimensions,
        )

        built = self._context.build_chat_context(
            system_prompt=self._personality.system_prompt,
            personality_context=personality_ctx,
            user_profile=profile,
            emotion_state=emotion_state,
            short_term_messages=recent_short_term,
            relevant_memories=memories[:4],
            user_message=prompt,
            conversation_summary=summary,
            is_proactive=True,
            pending_task=pending_task_text,
            conversation_state=conv_state,
        )

        llm_response = await self._generator.generate_proactive_message(built)

        # Quality gate v2: respect silence and never justify speaking with a
        # fabricated physical activity.
        if not llm_response.content.strip():
            logger.info("Proactive %s skipped: model chose silence", routine_type)
            return None
        if has_human_activity_claim(llm_response.content):
            logger.info(
                "Proactive %s skipped: message claimed a physical activity",
                routine_type,
            )
            return None
        if leaks_memory_language(llm_response.content):
            logger.info(
                "Proactive %s skipped: message exposed memory language",
                routine_type,
            )
            return None

        await self._memory.record_exchange(
            user_id=user_id,
            user_message=f"[proactive:{routine_type}]",
            assistant_reply=llm_response.content,
            emotion=emotion_state.to_mood_label(),
            is_proactive=True,
        )
        await self._memory.log_routine(user_id, routine_type, llm_response.content)
        await self._users.record_proactive(user_id)

        return ConversationResponse(
            text=llm_response.content,
            emotion=emotion_state.to_mood_label(),
            is_proactive=True,
        )

    @staticmethod
    def _proactive_trigger_text(
        routine_type: str,
        conv_state: Any,
        pending_task_text: Optional[str],
        last_user_message: str,
    ) -> str:
        """What would this proactive message be *about*, for duplicate checks."""
        if routine_type == "callback":
            return conv_state.unfinished_thread or last_user_message
        if routine_type == "task_check":
            return pending_task_text or last_user_message
        return last_user_message or (conv_state.topic if conv_state else "")

    async def send_proactive_to_channel(
        self,
        channel: discord.abc.Messageable,
        user_id: int,
        routine_type: str,
        typing_simulator: Any,
    ) -> bool:
        """Generate and send proactive message to Discord channel."""
        response = await self.generate_proactive_message(user_id, routine_type)
        if not response:
            return False

        from utils.text_processing import chunk_message, strip_markdown_for_discord

        text = strip_markdown_for_discord(response.text)
        await typing_simulator.simulate_typing(channel, text)
        for chunk in chunk_message(text):
            await channel.send(chunk)
        return True
