"""Generates Aylin's replies using LLM with personality and context."""

from __future__ import annotations

import logging
import random
import re
from typing import Optional

from brain.context_builder import BuiltContext, ContextBuilder
from brain.llm_client import LLMProvider, LLMResponse
from config.settings import Settings
from utils.text_processing import normalize_whitespace

logger = logging.getLogger("aylin.brain.response")

# Cap for ordinary conversational replies only. Long emotional messages still
# fit comfortably; this bounds worst-case decode latency on local CPU
# inference. Memory extraction and summarization keep their own limits.
CONVERSATIONAL_MAX_TOKENS = 512


class ResponseGenerator:
    """Orchestrates LLM calls for chat, extraction, and summarization."""

    def __init__(
        self,
        llm_client: LLMProvider,
        context_builder: ContextBuilder,
        settings: Settings,
    ) -> None:
        self._llm = llm_client
        self._context = context_builder
        self._settings = settings

    async def generate_vision_reply(
        self,
        text: str,
        image_urls: list[str],
        system_prompt: str,
    ) -> LLMResponse:
        """Generate reply for image attachments."""
        response = await self._llm.chat_with_vision(text, image_urls, system_prompt)
        response.content = self._post_process(response.content)
        return response

    async def generate_reply(self, built_context: BuiltContext) -> LLMResponse:
        """Generate Aylin's conversational reply."""
        user_input = built_context.messages[-1].content
        logger.info(
            "Generating reply for user input: %s",
            user_input if isinstance(user_input, str) else "<attachment>",
        )
        logger.debug(
            "Built context: messages=%d memory_count=%s",
            len(built_context.messages),
            built_context.metadata.get("memory_count"),
        )

        # Add randomness to temperature for varied responses
        base_temp = self._settings.openrouter_temperature
        random_temp = base_temp + random.uniform(-0.1, 0.1)  # Vary by ±0.1
        random_temp = max(0.5, min(1.5, random_temp))  # Clamp between 0.5 and 1.5
        
        # Vary top_p as well for more diversity
        random_top_p = random.uniform(0.85, 0.95)

        # Fresh seed per conversational call so Ollama never falls back to a
        # deterministic default rollout. Extraction/summarization paths do not
        # pass a seed and stay deterministic.
        random_seed = random.randint(0, 2**31 - 1)

        logger.debug(
            "Using randomized parameters: temperature=%.3f top_p=%.3f seed=%d",
            random_temp,
            random_top_p,
            random_seed,
        )

        response = await self._llm.chat_completion(
            built_context.messages,
            temperature=random_temp,
            top_p=random_top_p,
            max_tokens=CONVERSATIONAL_MAX_TOKENS,
            seed=random_seed,
        )
        
        # Log raw API response (provider is diagnostic metadata only)
        logger.info("Raw API response received: provider=%s model=%s content_length=%d",
                   getattr(response, "provider", "openrouter"), response.model, len(response.content))
        logger.debug("Raw API response data: %s", response.raw)
        
        response.content = self._post_process(response.content)
        response.content = self._drop_repeated_closing(
            response.content, self._recent_assistant_texts(built_context)
        )

        logger.info("Parsed response content: %s", response.content)

        return response

    async def generate_proactive_message(self, built_context: BuiltContext) -> LLMResponse:
        """Generate a proactive initiation message."""
        return await self.generate_reply(built_context)

    async def extract_memories(
        self,
        extraction_prompt: str,
        user_message: str,
        assistant_reply: str,
        existing_memories: list,
    ) -> list[dict]:
        """Extract important memories from exchange. Returns parsed JSON list."""
        messages = self._context.build_extraction_context(
            extraction_prompt,
            user_message,
            assistant_reply,
            existing_memories,
        )
        response = await self._llm.chat_completion(
            messages,
            temperature=0.3,
            max_tokens=512,
            response_format={"type": "json_object"},
        )
        return self._parse_memory_json(response.content)

    async def summarize_conversation(
        self,
        summary_prompt: str,
        messages: list,
    ) -> str:
        """Summarize a batch of messages for long-term context."""
        ctx_messages = self._context.build_summary_context(summary_prompt, messages)
        response = await self._llm.chat_completion(
            ctx_messages,
            temperature=0.4,
            max_tokens=400,
        )
        return normalize_whitespace(response.content)

    def _post_process(self, text: str) -> str:
        """Humanize and clean LLM output for natural, short responses."""
        text = normalize_whitespace(text)
        
        # Remove reasoning/thinking content that leaked into response
        text = self._remove_reasoning_leaks(text)
        
        # Remove robotic prefixes
        text = re.sub(r"^(Aylin|Assistant):\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^As an AI[^.]*\.\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^I'd be happy to[^.]*\.\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^Let me know if you need.*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^Please feel free to.*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^I understand.*", "", text, flags=re.IGNORECASE)

        # Habitual assistant openers — stripped ONLY at the start of a reply,
        # never as a keyword filter across the whole text, so a genuinely
        # human use of one of these phrases mid-conversation is left alone.
        assistant_openers = [
            r"^i'?m sorry to hear that[,.]?\s*",
            r"^that sounds (?:really )?(?:difficult|hard|tough|challenging)[,.]?\s*",
            r"^i understand how you feel\b[^.?!]*[.?!]\s*",
            r"^it'?s (?:completely )?(?:normal|natural|fine|okay|ok) to feel that way\b[^.?!]*[.?!]\s*",
            r"^would you like (?:me )?to\b[^.?!]*[.?!]\s*",
            r"^how can i (?:help|assist|support) you\b[^.?!]*[.?!]\s*",
            r"^i'?m here (?:for you|to listen|to help)\b[^.?!]*[.?!]\s*",
        ]
        for pattern in assistant_openers:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)

        # Remove assistant-like phrases
        assistant_phrases = [
            "I'm here to help",
            "How can I assist",
            "Is there anything else",
            "Let me know if you need any more help",
            "I hope this helps",
            "Feel free to ask",
            "I'd be happy to assist",
            "What would you like to discuss",
            "Would you like me to",
            "Let me know how I can help",
            "I understand how you feel",
        ]
        for phrase in assistant_phrases:
            text = re.sub(re.escape(phrase), "", text, flags=re.IGNORECASE)

        # Never expose internal state or bot-like meta language (requirement 14)
        text = self._strip_meta_language(text)

        # Never leak internal initiative labels into a user-facing reply
        text = self._strip_initiative_labels(text)

        if self._settings.humanize_replies:
            text = self._humanize(text)

        text = text.strip()

        # Safety cap only. Short replies stay short; longer emotional replies
        # are allowed up to MAX_REPLY_LENGTH (no fixed minimum, no 200-char cut).
        max_len = self._settings.max_reply_length
        if len(text) > max_len:
            sentences = re.split(r"(?<=[.!?।])\s+", text)
            trimmed = ""
            for sentence in sentences:
                if len(trimmed) + len(sentence) + 1 > max_len:
                    break
                trimmed = f"{trimmed} {sentence}".strip()
            text = trimmed or (text[:max_len].rsplit(" ", 1)[0] or text[:max_len])

        # Final cleanup
        text = text.strip()

        # Ensure it doesn't end with robotic closings
        text = re.sub(r'\s*(Let me know|Feel free|Hope this helps).*$', '', text, flags=re.IGNORECASE)

        return text.strip()

    @staticmethod
    def _recent_assistant_texts(built_context: BuiltContext) -> list[str]:
        """Text of prior assistant turns present in the built context."""
        return [
            m.content
            for m in built_context.messages
            if m.role == "assistant" and isinstance(m.content, str)
        ]

    @staticmethod
    def _normalized_sentence(sentence: str) -> str:
        """Lowercase, strip punctuation/emoji/whitespace for repeat comparison."""
        cleaned = re.sub(r"[^\w\s]", " ", sentence.lower(), flags=re.UNICODE)
        return re.sub(r"\s+", " ", cleaned).strip()

    @staticmethod
    def _split_clauses(text: str) -> list[str]:
        """Split on sentence-ending punctuation, keeping each clause intact."""
        parts: list[str] = []
        last = 0
        for match in re.finditer(r"[.!?।]+\s*", text):
            end = match.end()
            clause = text[last:end].strip()
            if clause:
                parts.append(clause)
            last = end
        tail = text[last:].strip()
        if tail:
            parts.append(tail)
        return parts

    @classmethod
    def _drop_repeated_closing(
        cls,
        text: str,
        recent_assistant_texts: list[str],
    ) -> str:
        """Drop a trailing clause that literally repeats a recent assistant
        closing (e.g. the observed "Haan jaan. hamesha." echo).

        Only exact normalized repeats are removed, and only when other content
        remains, so distinct natural replies and single-sentence replies are
        never trimmed.
        """
        stripped = text.strip()
        if not stripped or not recent_assistant_texts:
            return text
        clauses = cls._split_clauses(stripped)
        if len(clauses) < 2:
            return text
        closing = cls._normalized_sentence(clauses[-1])
        if not closing:
            return text
        prior_closings: set[str] = set()
        for reply in recent_assistant_texts:
            for seg in reversed(cls._split_clauses(reply)):
                prior = cls._normalized_sentence(seg)
                if prior:
                    prior_closings.add(prior)
                    break
        if closing not in prior_closings:
            return text
        joined = " ".join(clauses[:-1]).strip()
        return joined

    @staticmethod
    def _strip_meta_language(text: str) -> str:
        """Remove bot/AI self-references and internal-state phrasing."""
        patterns = [
            r"(?i)\bas an ai\b[^.?!]*[.?!]?\s*",
            r"(?i)\bas your (assistant|companion|ai)\b[^.?!]*[.?!]?\s*",
            r"(?i)\bi (am|'m) (designed|built|programmed|trained) to\b[^.?!]*[.?!]?\s*",
            r"(?i)\bmy emotional state\b[^.?!]*[.?!]?\s*",
            r"(?i)\bmy (current |internal )?(mood|state) is\b[^.?!]*[.?!]?\s*",
            r"(?i)\binternal state\b[^.?!]*[.?!]?\s*",
            r"(?i)\bmy (system |model |prompt )?\w* prompt\b[^.?!]*[.?!]?\s*",
            r"(?i)\bmemory retrieval\b[^.?!]*[.?!]?\s*",
            r"(?i)\bI (cannot|can't|am unable to) (because|as) \b[^.?!]*[.?!]?\s*",
            r"(?i)^sure,? (here|here's|here is)\b[^.?!]*[.?!]\s*",
        ]
        for pattern in patterns:
            text = re.sub(pattern, "", text)
        return text.strip()

    @staticmethod
    def _strip_initiative_labels(text: str) -> str:
        """Drop any line that leaks an internal move label."""
        labels = (
            "RESPOND", "CONTINUE", "ASK", "SHARE", "TEASE", "DISAGREE", "SCOLD",
            "COMFORT", "JOKE", "CHANGE_TOPIC", "REMEMBER_AND_BRING_UP",
            "GIVE_TASK", "CHECK_TASK", "END_NATURALLY",
        )
        label_alt = "|".join(labels)
        cleaned_lines = []
        for line in text.splitlines():
            if re.match(rf"^\s*(?:{label_alt})\s*[:\-–]", line):
                continue
            if re.match(r"^\s*(?:move|mode|conversational move)\s*[:\-–]", line, re.I):
                continue
            cleaned_lines.append(line)
        return "\n".join(cleaned_lines).strip()

    @staticmethod
    def _remove_reasoning_leaks(text: str) -> str:
        """Remove reasoning/thinking content that leaked into the response."""
        original_text = text
        
        # Remove <think>...</think> tags if present (common in Qwen/reasoning models)
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
        
        # Remove explicit reasoning block headers at the start of output
        reasoning_patterns = [
            r"^(Here's a thinking process|Let's analyze|Analysis|Reasoning|Thinking|Thought process|Internal reasoning):.*?(?=\n\n|\Z)",
        ]
        
        for pattern in reasoning_patterns:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE | re.DOTALL)
        
        text = text.strip()
        
        if not text and original_text.strip():
            logger.warning("[REASONING REMOVAL] Text empty after reasoning removal. Original: %s", original_text[:100])
            cleaned = re.sub(r"<think>.*?</think>", "", original_text, flags=re.DOTALL | re.IGNORECASE).strip()
            return cleaned if cleaned else original_text.strip()
            
        return text

    @staticmethod
    def _humanize(text: str) -> str:
        """Light touch-ups for more natural speech."""
        replacements = {
            "I am here to assist": "main yahan hoon",
            "How can I help you today": "kya chal raha hai",
            "I would be happy to": "mujhe",
            "I would like to": "main chahti hoon",
            "It would be": "ye ho",
            "There is": "hai",
            "There are": "hain",
        }
        for old, new in replacements.items():
            text = re.sub(re.escape(old), new, text, flags=re.IGNORECASE)
        return text

    @staticmethod
    def _parse_memory_json(content: str) -> list[dict]:
        import json

        try:
            data = json.loads(content)
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                return data.get("memories", data.get("items", []))
        except json.JSONDecodeError:
            logger.warning("Failed to parse memory extraction JSON")
        return []
