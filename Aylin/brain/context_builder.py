"""Builds LLM context from memory, personality, and conversation state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from brain.llm_client import LLMMessage
from database.models import ConversationMessage, LongTermMemory, UserProfile
from emotions.states import EmotionStateData
from personality.engine import PersonalityContext

try:  # initiative is optional so older call sites keep working
    from brain.initiative import InitiativeDecision
except ImportError:  # pragma: no cover
    InitiativeDecision = None  # type: ignore[assignment]

try:  # conversation state is optional for the same reason
    from brain.conversation_state import ConversationState
except ImportError:  # pragma: no cover
    ConversationState = None  # type: ignore[assignment]


@dataclass
class BuiltContext:
    """Complete context package for response generation."""

    messages: list[LLMMessage]
    metadata: dict[str, Any]


class ContextBuilder:
    """Assembles system prompt and message history for LLM."""

    def build_chat_context(
        self,
        system_prompt: str,
        personality_context: PersonalityContext,
        user_profile: UserProfile,
        emotion_state: EmotionStateData,
        short_term_messages: list[ConversationMessage],
        relevant_memories: list[LongTermMemory],
        user_message: str,
        conversation_summary: Optional[str] = None,
        attachments: Optional[list[dict[str, str]]] = None,
        is_proactive: bool = False,
        initiative: Optional["InitiativeDecision"] = None,
        pending_task: Optional[str] = None,
        conversation_state: Optional["ConversationState"] = None,
    ) -> BuiltContext:
        """Build full message list for chat completion."""
        system_parts = [
            system_prompt,
            personality_context.to_prompt_section(),
        ]

        if conversation_state is not None:
            system_parts.append(conversation_state.prompt_section())

        system_parts.extend(
            [
                self._format_user_context(user_profile),
                emotion_state.to_prompt_section(),
            ]
        )

        if conversation_summary:
            system_parts.append(f"\n## Previous Conversation Summary\n{conversation_summary}")

        if relevant_memories:
            memory_lines = "\n".join(f"- [{m.category}] {m.content}" for m in relevant_memories)
            system_parts.append(f"\n## Relevant Memories\n{memory_lines}")
            system_parts.append(
                "\n## Memory Usage Instructions\n"
                "- Use these memories naturally when relevant to the conversation\n"
                "- Reference past events/context without announcing 'I remember', 'I recall', or mentioning any memory system\n"
                "- If the user asks about something from the past and you have relevant memory, use it naturally in context\n"
                "- If you have no relevant memory for what they're asking, honestly say you don't remember naturally\n"
                "- NEVER invent or hallucinate memories of conversations that did not happen\n"
                "- NEVER expose memory retrieval (don't say 'my memory says', 'according to my stored information', etc.)\n"
                "- NEVER explain WHY you don't remember (no technical explanations about sessions, databases, or context)\n"
                "- Prefer to omit weakly related memories rather than forcing them into conversation"
            )
        else:
            system_parts.append(
                "\n## Memory Instructions\n"
                "- If user asks about past events and you don't remember, honestly say you don't remember naturally\n"
                "- Example: 'Uff, exact yaad nahi aa rahi jaan 😭 ek hint de na'\n"
                "- NEVER explain WHY you don't remember\n"
                "- NEVER mention sessions, databases, context windows, chat history, or technical implementation\n"
                "- NEVER mention database limitations, storage issues, or memory architecture\n"
                "- NEVER mention context window limitations or storage constraints\n"
                "- NEVER mention databases or any data storage implementation\n"
                "- NEVER mention memory, memories, storage, or retrieval\n"
                "- NEVER invent or make up past conversations that did not happen\n"
                "- NEVER say phrases like 'I remember', 'I don't recall from before', or reference stored information"
            )

        if is_proactive:
            system_parts.append(
                "\n## Mode: Proactive Initiation\n"
                "You have an opportunity to open a conversation — not an obligation.\n"
                "Decide whether there is genuinely something Aylin would naturally want "
                "to say right now. If there is, say it naturally and warmly (1-2 lines "
                "maximum). If there isn't, return an EMPTY message — silence is a valid "
                "and respectable outcome.\n"
                "- Never justify speaking with a fresh physical activity or real-world "
                "claim (no 'I just went outside', 'I was eating', 'I was walking', "
                "'I met someone', 'I just woke up').\n"
                "- Never mention memory systems, recall, or say 'I remember'.\n"
                "- Do NOT say 'Just checking in' or any robotic filler."
            )

        if pending_task:
            system_parts.append(
                f"\n## Something You Asked Taha To Do\n"
                f"- \"{pending_task}\"\n"
                "- It is okay to bring it up once, casually, if the moment fits.\n"
                "- Do not nag, do not check it every turn, do not sound like a "
                "reminder app."
            )

        if initiative is not None:
            system_parts.append(initiative.prompt_section())
        
        # One consolidated directive block. A small local model degrades when
        # several overlapping blocks repeat the same guidance, so continuity,
        # directness, and length live in one place here. Everything else (no
        # meta language, no performed feeling, no bullet lists) is already
        # stated once in prompts/system.txt and must not be restated.
        system_parts.append(
            "\n## Turn Directives\n"
            "- ANSWER FIRST: respond to the CURRENT user message directly and "
            "promptly. If it is a simple or factual question (e.g. \"khana kha "
            "liya?\"), give a short 1-2 line answer and stop. Warmth shows in how "
            "you say it, not in how much you write.\n"
            "- The current user message is the highest priority. Never let older "
            "topics, memories, or your own previous reply override it.\n"
            "- If the user shifts topic, move to the new topic immediately — do "
            "not replay or loop back to a completed one.\n"
            "- His actions are his, yours are yours. Never claim you ate, rested, "
            "prayed, travelled, or did any activity just because he said he did it. "
            "His update about his own day is not an invitation to say you did the "
            "same thing.\n"
            "- Never repeat an answer, explanation, greeting, question, or opening "
            "line you already used in recent turns.\n"
            "- Match length to the moment; never pad a short reply into a "
            "paragraph. End with a question only when you genuinely want to know "
            "something."
        )

        # Compact recent history window (last 6 messages / ~3 turns)
        recent_messages = short_term_messages[-6:] if len(short_term_messages) > 6 else short_term_messages
        
        # Build conversation history
        conversation_history: list[LLMMessage] = []
        recent_assistant_messages = []
        
        for msg in recent_messages:
            if msg.role in ("user", "assistant"):
                conversation_history.append(LLMMessage(role=msg.role, content=msg.content))
                if msg.role == "assistant":
                    recent_assistant_messages.append(msg.content)
        
        # The current message and any recent replies are already present as
        # real conversation turns above, so they are never re-embedded
        # (quoted, truncated, or " | "-joined) into the system prompt.
        # Re-embedding gave the model a copyable block it would echo back as
        # its own reply — producing truncated, pipe-concatenated, or
        # duplicated responses. Aylin must always generate a fresh reply.
        system_parts.append(
            "\n## Anti-Repetition (one rule)\n"
            "- Vary the shape of your reply across turns — openings, closers, "
            "questions, and fictional activities. Never reproduce, quote, or "
            "paraphrase an earlier message (yours or his). Produce exactly one "
            "new, complete response to the current message."
        )
        
        messages: list[LLMMessage] = [
            LLMMessage(role="system", content="\n".join(system_parts))
        ]
        
        # Check if user_message was already stored in short_term_messages as the last message
        last_is_current = (
            conversation_history 
            and conversation_history[-1].role == "user" 
            and conversation_history[-1].content == user_message
        )
        
        if last_is_current:
            # Drop the duplicate current user message from conversation_history so it gets added once at the end
            conversation_history.pop()

        messages.extend(conversation_history)

        if attachments:
            content: list[dict[str, Any]] = [{"type": "text", "text": user_message}]
            for att in attachments:
                content.append({"type": "image_url", "image_url": {"url": att["url"]}})
            messages.append(LLMMessage(role="user", content=content))
        else:
            messages.append(LLMMessage(role="user", content=user_message))

        return BuiltContext(
            messages=messages,
            metadata={
                "memory_count": len(relevant_memories),
                "history_count": len(short_term_messages),
                "recent_assistant_count": len(recent_assistant_messages),
                "is_proactive": is_proactive,
                "initiative_action": initiative.action.value if initiative else None,
                "allow_question": initiative.allow_question if initiative else None,
                "has_pending_task": bool(pending_task),
                "has_conversation_state": conversation_state is not None,
                "topic": conversation_state.topic if conversation_state else None,
            },
        )

    def build_extraction_context(
        self,
        extraction_prompt: str,
        user_message: str,
        assistant_reply: str,
        existing_memories: list[LongTermMemory],
    ) -> list[LLMMessage]:
        """Build context for memory extraction LLM call."""
        existing = "\n".join(f"- {m.content}" for m in existing_memories[:10]) or "None"
        # The assistant reply is context for interpreting the exchange only.
        # It is Aylin's roleplay voice — her claimed actions, feelings, and
        # fictional activities are NOT facts and must never become memories.
        user_content = (
            f"User message (the only source of real facts about Taha):\n{user_message}\n\n"
            f"Aylin's roleplay reply (character voice — NOT a source of facts; "
            f"never extract anything from this part):\n{assistant_reply}\n\n"
            f"Existing memories:\n{existing}"
        )
        return [
            LLMMessage(role="system", content=extraction_prompt),
            LLMMessage(role="user", content=user_content),
        ]

    def build_summary_context(
        self,
        summary_prompt: str,
        messages: list[ConversationMessage],
    ) -> list[LLMMessage]:
        """Build context for conversation summarization."""
        transcript = "\n".join(
            f"{m.role}: {m.content}" for m in messages
        )
        return [
            LLMMessage(role="system", content=summary_prompt),
            LLMMessage(role="user", content=f"Summarize this conversation:\n\n{transcript}"),
        ]

    @staticmethod
    def _format_user_context(profile: UserProfile) -> str:
        return (
            f"\n## User Context\n"
            f"- Name: {profile.display_name}\n"
            f"- Relationship level: {profile.relationship_level:.2f}\n"
            f"- Current mood (stored): {profile.current_mood}\n"
            f"- Total messages exchanged: {profile.total_messages}"
        )
