"""Lightweight description of *what is happening* in the conversation right now.

Purely descriptive — derived on the fly from recent messages, never persisted,
never treated as chain-of-thought or hidden reasoning. It gives the model a
compact shared-situation picture (topic, tone, energy, continuity) so a reply
can continue naturally instead of opening a fresh scripted interaction.

It must never contain instructions: no "should", no "must", no suggested move.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Sequence

from database.models import ConversationMessage

_STOPWORDS = {
    # english
    "the", "and", "for", "you", "your", "are", "was", "were", "this", "that",
    "with", "have", "has", "had", "not", "but", "can", "will", "just", "what",
    "when", "where", "how", "why", "who", "out", "get", "got", "its", "it's",
    "about", "from", "into", "they", "them", "then", "than", "there", "here",
    "been", "being", "very", "really", "some", "any", "all", "one", "two",
    "okay", "ok", "yes", "no", "yeah", "yep", "nope", "much", "more", "most",
    "like", "want", "wanna", "going", "gonna", "come", "back", "still", "even",
    "also", "only", "because", "while", "after", "before", "today", "tomorrow",
    # roman urdu
    "hai", "ho", "hai?", "kya", "kyun", "kaise", "kaisa", "kaisi", "mera",
    "meri", "mere", "tum", "tumhara", "tumhari", "tumhare", "main", "mein",
    "mujhe", "mujh", "acha", "achha", "theek", "thik", "nahi", "nahin", "abhi",
    "phir", "bhi", "se", "ke", "ki", "ka", "ko", "par", "aur", "ya", "toh",
    "to", "bata", "batao", "karo", "kar", "raha", "rahi", "rahe", "hoon",
    "hun", "hain", "tha", "thi", "the", "yeh", "woh", "ye", "wo", "acha?",
}

_ACK_WORDS = {
    "acha", "achha", "ok", "okay", "theek", "thik", "hmm", "hmm.", "accha",
    "acha ji", "good", "nice", "cool", "yep", "yeah", "haan", "ji", "gonna",
    "goodnight", "gn", "sojao", "so raha", "so rahi", "bye", "alvida", "chal",
}

_SAD_CUES = (
    "sad", "udaas", "dukhi", "lonely", "akela", "depress", "takleef",
    "pareshan", "tired", "thak", "exhaust", "cry", "ro ", "rona", "hurt",
)
_LAUGH_CUES = ("haha", "lol", "lmao", "😂", "🤣", "hahaha", "xddd", "hahah")
_INTENSE_CUES = ("!!!", "kabhi nahi", "bilkul nahi", "pagal", "chup", "hat")

_TOKEN_RE = re.compile(r"[a-zA-Z']+")
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\U0000FE0F"
    "]+",
    flags=re.UNICODE,
)


@dataclass(frozen=True)
class ConversationState:
    """Compact, descriptive snapshot of the current thread."""

    topic: str = "general chat"
    previous_topic: Optional[str] = None
    tone: str = "casual"
    user_energy: str = "steady"
    continuity: str = "new thread"
    winding_down: bool = False
    joking: bool = False
    topic_shift: bool = False
    last_context: str = ""
    turn_count: int = 0
    unfinished_thread: Optional[str] = None
    has_unfinished: bool = False

    def prompt_section(self) -> str:
        lines = [
            "\n## What Is Happening Right Now (context only)",
            f"- Topic: {self.topic}",
        ]
        if self.previous_topic and self.topic_shift:
            lines.append(f"- Earlier topic: {self.previous_topic} (he moved on from it)")
        lines.append(f"- Thread: {self.continuity}")
        lines.append(f"- Tone of his last messages: {self.tone}")
        lines.append(f"- His energy lately: {self.user_energy}")
        if self.winding_down:
            lines.append("- He seems to be winding the conversation down")
        if self.has_unfinished:
            # Described, never quoted. The raw user wording must not be
            # re-embedded into the system prompt: it gave the model a copyable
            # block it echoed back as its own claim. The live message is
            # already present as the final user turn.
            lines.append(
                "- He hinted earlier there is something he wants to tell you, "
                "but has not said it yet"
            )
        lines.append(
            "- This describes the situation only — how you answer is still "
            "entirely up to you. Do not feel obligated to act on unfinished items."
        )
        return "\n".join(lines)


def _tokens(text: str) -> list[str]:
    text = _EMOJI_RE.sub(" ", text.lower())
    return [t.lower() for t in _TOKEN_RE.findall(text)]


def _topic_terms(messages: Sequence[str], limit: int = 4) -> list[str]:
    """Most frequent content words in the given messages."""
    counts: dict[str, int] = {}
    for text in messages:
        for tok in _tokens(text):
            if len(tok) < 3 or tok in _STOPWORDS:
                continue
            counts[tok] = counts.get(tok, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [term for term, _ in ranked[:limit]]


def _describe_tone(last_user: str) -> tuple[str, bool, bool]:
    lowered = last_user.lower()
    joking = any(c in lowered for c in _LAUGH_CUES)
    low = any(c in lowered for c in _SAD_CUES)
    intense = any(c in lowered for c in _INTENSE_CUES) or (
        last_user.count("!") >= 3
    )
    questioning = "?" in last_user
    if low:
        tone = "low / opening up"
    elif joking:
        tone = "joking around"
    elif intense:
        tone = "worked up"
    elif questioning:
        tone = "asking, waiting on you"
    elif len(last_user.strip()) <= 15:
        tone = "brief"
    else:
        tone = "casual"
    return tone, joking, low


def _describe_energy(user_messages: Sequence[str]) -> str:
    if not user_messages:
        return "steady"
    recent = list(user_messages[-4:])
    avg_len = sum(len(m) for m in recent) / len(recent)
    last = recent[-1].strip()
    if len(last) <= 12 and len(last.split()) <= 2:
        return "brief one-liners right now"
    if avg_len >= 80 and len(recent) >= 3:
        return "engaged, writing properly"
    if avg_len <= 30:
        return "casual and light"
    return "steady"


def _looks_like_winding_down(user_messages: Sequence[str]) -> bool:
    if len(user_messages) < 2:
        return False
    tail = [m.strip().lower().rstrip("!?.,") for m in user_messages[-3:]]
    if all(m in _ACK_WORDS or len(m.split()) <= 2 for m in tail):
        return True
    return tail[-1] in _ACK_WORDS and len(tail[-1].split()) <= 3


_UNFINISHED_PATTERNS = [
    "batani hai",
    "batata hoon",
    "tumse batana hai",
    "later batata hoon",
    "baad mein bataunga",
    "baad mein batata hoon",
    "ek cheez hai",
    "ek interesting cheez",
    "ruko pehle",
    "abhi nahi bata sakta",
    "sunaunga tumhe",
    "sunana hai",
    "batana tha",
]

def _detect_unfinished_thread(history: Sequence[ConversationMessage]) -> tuple[Optional[str], bool]:
    """Look for conversational hints of unfinished topics without treating as tasks."""
    # Look backwards in recent history (last ~8 messages) for hints
    for msg in reversed(history[-8:]):
        if msg.role == "user":
            text = msg.content.lower()
            for pat in _UNFINISHED_PATTERNS:
                if pat in text:
                    clean = re.sub(r"\s+", " ", msg.content).strip()
                    return (clean[:120] + "..." if len(clean) > 120 else clean, True)
        # Also consider assistant follow-ups? Less common
    return None, False


def build_conversation_state(
    recent_messages: Sequence[ConversationMessage],
    current_user_message: Optional[str] = None,
) -> ConversationState:
    """Derive a descriptive snapshot. No storage, no instructions, no CoT."""
    history = [
        m for m in recent_messages
        if m.role in ("user", "assistant") and m.content
    ]
    user_msgs = [m.content for m in history if m.role == "user"]
    older_user = user_msgs[:-2] if len(user_msgs) > 2 else []
    newer_user = user_msgs[-2:]

    current = (current_user_message or "").strip()
    if current:
        # keep the window at three, with the live message last
        newer_user = [*(user_msgs[-2:] if len(user_msgs) >= 2 else user_msgs), current][-3:]

    last_user = newer_user[-1] if newer_user else ""
    tone, joking, _low = _describe_tone(last_user) if last_user else ("casual", False, False)

    now_terms = _topic_terms(newer_user)
    old_terms = _topic_terms(older_user)
    topic = ", ".join(now_terms[:3]) if now_terms else (
        ", ".join(old_terms[:3]) if old_terms else "general chat"
    )
    previous_topic = ", ".join(old_terms[:3]) if old_terms else None
    topic_shift = bool(
        now_terms and old_terms and now_terms[0] not in old_terms
    )

    all_user_for_energy = user_msgs if not current else [*user_msgs, current]
    energy = _describe_energy(all_user_for_energy)
    winding = _looks_like_winding_down(all_user_for_energy)

    continuity = "new thread"
    if len(history) >= 8:
        continuity = "long-running, mid-conversation"
    elif len(history) >= 4:
        continuity = "flowing, a few exchanges in"
    elif len(history) >= 1:
        continuity = "just getting going"

    last_context = ""
    if last_user:
        clean = re.sub(r"\s+", " ", last_user).strip()
        last_context = clean if len(clean) <= 120 else clean[:117] + "..."

    unfinished_thread, has_unfinished = _detect_unfinished_thread(history)

    return ConversationState(
        topic=topic,
        previous_topic=previous_topic,
        tone=tone,
        user_energy=energy,
        continuity=continuity,
        winding_down=winding,
        joking=joking,
        topic_shift=topic_shift,
        last_context=last_context,
        turn_count=len(history),
        unfinished_thread=unfinished_thread,
        has_unfinished=has_unfinished,
    )
