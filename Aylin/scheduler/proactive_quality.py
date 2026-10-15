"""Quality validation for Aylin-initiated messages.

Proactive messages are short and optional. These pure helpers let the
*generation* stage implement meaningfulness (silence is always valid) without
weakening any decision-layer anti-spam gate:

- empty model output is respected — nothing is sent and nothing is recorded
- duplicate topics are not raised again too soon
- fabricated physical/real-world activity is never used as the reason to speak

Every function here is pure so it is cheap to unit-test.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF"
    "\U0000FE0F"
    "]+",
    flags=re.UNICODE,
)
_TOKEN_RE = re.compile(r"[a-zA-Z']+")

_STOPWORDS = {
    # english
    "the", "and", "for", "you", "your", "are", "was", "were", "this", "that",
    "with", "have", "has", "had", "not", "but", "can", "will", "just", "what",
    "when", "where", "how", "why", "who", "get", "got", "its", "about", "from",
    "into", "they", "them", "then", "than", "there", "here", "been", "being",
    "very", "really", "some", "any", "all", "okay", "ok", "yes", "no", "yeah",
    "much", "more", "most", "like", "want", "wanna", "going", "gonna", "come",
    "back", "still", "even", "also", "only", "because", "while", "today",
    # roman urdu
    "hai", "ho", "kya", "kyun", "kaise", "kaisa", "kaisi", "mera", "meri",
    "mere", "tum", "tumhara", "tumhari", "tumhare", "main", "mein", "mujhe",
    "mujh", "acha", "achha", "theek", "thik", "nahi", "nahin", "abhi", "phir",
    "bhi", "se", "ke", "ki", "ka", "ko", "par", "aur", "ya", "toh", "to",
    "bata", "batao", "karo", "kar", "raha", "rahi", "rahe", "hoon", "hun",
    "hain", "tha", "thi", "the", "yeh", "woh", "ye", "wo",
}

# Phrases that claim a *literal* physical/real-world activity as the reason
# Aylin is speaking. Matched (fuzzily, lowercased) only on the proactive path,
# where such claims are always out of character.
_FABRICATED_ACTIVITY_PATTERNS = (
    re.compile(r"\b(just\s+)?(went|going|gaye|gayi|gaya|gyi)\s+(out|outside|bahar)\b"),
    re.compile(
        r"\b(i|main|mein|maine)\s+(was|were)\s+"
        r"(walking|eating|sleeping|shopping|exercising|working out)\b"
    ),
    re.compile(r"\b(i|main|mein|maine)\s+just\s+(woke up|uthi|utha|soyi|soya)\b"),
    re.compile(
        r"\b(i|main|mein|maine)\s+(met|mili|mil gyi|mil gaya|mil gayi)\s+"
        r"(someone|kisi|ek dost|dost)\b"
    ),
    re.compile(r"\b(kisi\s+dost|kisi|dost|friend)\s+(se\s+)?mili\b"),
    re.compile(
        r"\b(khana|breakfast|lunch|dinner|nasta)\s+"
        r"(kha|khaaya|kha rahi|kha raha|banaya|banayi)\b"
    ),
    re.compile(
        r"\b(gym|market|bazaar|mall|restaurant)\s+(gayi|gaya|gaye|ja rahi|ja raha|gyi)\b"
    ),
    re.compile(r"\b(bahar)\b[^.!?]*\b(thi|tha|gayi|gaya)\b"),
    re.compile(r"\b(i|main|mein|maine)\s+just\s+(came back|came|aayi|aaya)\b"),
)


def topic_terms(text: str) -> set[str]:
    """Content tokens of a proactive candidate/message for duplicate matching."""
    lowered = _EMOJI_RE.sub(" ", (text or "").lower())
    return {
        tok
        for tok in _TOKEN_RE.findall(lowered)
        if len(tok) >= 3 and tok not in _STOPWORDS
    }


def topic_overlap(candidate: str, existing: str, threshold: float = 0.5) -> bool:
    """True when two short texts are substantially about the same subject."""
    a, b = topic_terms(candidate), topic_terms(existing)
    if not a or not b:
        return False
    shared = a & b
    if not shared:
        return False
    return len(shared) / min(len(a), len(b)) >= threshold


def is_duplicate_topic(
    candidate: str,
    recent_proactive_contents: Sequence[str],
    threshold: float = 0.5,
) -> bool:
    """True when the candidate repeats a subject raised by a recent proactive."""
    if not candidate or not candidate.strip():
        return False
    return any(
        topic_overlap(candidate, text, threshold)
        for text in recent_proactive_contents
        if text
    )


_MEMORY_LEAK_PATTERNS = (
    re.compile(r"\bi\s+(remember|remembered|recall|recalled)\b"),
    re.compile(r"\bmy\s+memory\b"),
    re.compile(r"\b(apni|meri)\s+memory\b"),
    re.compile(r"\bmemory\s+(database|system|storage|retrieval|files|context|log|store)\b"),
    re.compile(r"\bi\s+couldn'?t\s+(remember|recall)\b"),
)


def has_human_activity_claim(text: str) -> bool:
    """True when proactive output claims a literal physical/real-world activity."""
    lowered = (text or "").lower()
    return any(pattern.search(lowered) for pattern in _FABRICATED_ACTIVITY_PATTERNS)


def leaks_memory_language(text: str) -> bool:
    """True when proactive output exposes memory machinery or 'I remember'."""
    lowered = (text or "").lower()
    return any(pattern.search(lowered) for pattern in _MEMORY_LEAK_PATTERNS)