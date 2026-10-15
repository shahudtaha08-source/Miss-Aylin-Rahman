"""Aylin initiative layer — an *optional* lean for a conversational turn.

Most turns return no lean at all: normal conversation stays model-driven, and
the model is free to simply react, answer, stay quiet or end naturally. When a
lean is offered it is injected as a clearly ignorable suggestion, never as a
command, and it is never shown to the user.

Design constraints:
- never selects the same move repeatedly (uses persisted recent-action history)
- questions are optional, not mandatory
- no move may fire without its contextual precondition
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Sequence

from emotions.dimensions import MoodDimensions


class ActionType(str, Enum):
    RESPOND = "RESPOND"
    CONTINUE = "CONTINUE"
    ASK = "ASK"
    SHARE = "SHARE"
    TEASE = "TEASE"
    DISAGREE = "DISAGREE"
    SCOLD = "SCOLD"
    COMFORT = "COMFORT"
    JOKE = "JOKE"
    CHANGE_TOPIC = "CHANGE_TOPIC"
    REMEMBER_AND_BRING_UP = "REMEMBER_AND_BRING_UP"
    GIVE_TASK = "GIVE_TASK"
    CHECK_TASK = "CHECK_TASK"
    END_NATURALLY = "END_NATURALLY"


# Moves that never need / want a trailing question.
NO_QUESTION_ACTIONS = {
    ActionType.TEASE,
    ActionType.DISAGREE,
    ActionType.SCOLD,
    ActionType.JOKE,
    ActionType.END_NATURALLY,
    ActionType.GIVE_TASK,
    ActionType.REMEMBER_AND_BRING_UP,
}

# Weight of the implicit "offer no lean at all" bucket in decide(). High by
# design: normal turns should pass through untouched.
NO_MOVE_WEIGHT = 40.0

# Response length pools per move (sampled for variation).
LENGTH_POOLS: dict[ActionType, tuple[str, ...]] = {
    ActionType.END_NATURALLY: ("very short", "very short", "short"),
    ActionType.RESPOND: ("very short", "short", "short", "normal", "normal", "long"),
    ActionType.CONTINUE: ("short", "normal", "normal"),
    ActionType.ASK: ("short", "short", "normal"),
    ActionType.SHARE: ("normal", "long"),
    ActionType.TEASE: ("very short", "short", "short"),
    ActionType.DISAGREE: ("short", "normal"),
    ActionType.SCOLD: ("short", "short", "normal"),
    ActionType.COMFORT: ("normal", "long", "long"),
    ActionType.JOKE: ("short", "short", "normal"),
    ActionType.CHANGE_TOPIC: ("short", "normal"),
    ActionType.REMEMBER_AND_BRING_UP: ("normal", "long"),
    ActionType.GIVE_TASK: ("short", "normal"),
    ActionType.CHECK_TASK: ("very short", "short"),
}

ACTION_GUIDANCE: dict[ActionType, str] = {
    ActionType.RESPOND: "React to exactly what Taha said. A reaction, a thought, an "
    "opinion or a short answer — whichever fits. Ending without a question is fine.",
    ActionType.CONTINUE: "Keep the current thread going by adding to it yourself. "
    "Statements and follow-on thoughts are welcome; you do not have to ask anything.",
    ActionType.ASK: "A genuine question from you is natural here — something you "
    "actually want to know, not a checklist question.",
    ActionType.SHARE: "Bring up something of your own — a thought, an observation, a "
    "small opinion or something you were thinking about.",
    ActionType.TEASE: "Lightly tease or poke fun at Taha. Playful, affectionate, never "
    "mean. Do not soften it with a question at the end.",
    ActionType.DISAGREE: "Say where you differ. You are allowed to hold a different "
    "opinion — say it plainly but warmly, without asking permission.",
    ActionType.SCOLD: "Mildly scold or call him out. Short, dry, a little bossy — "
    "still affectionate underneath.",
    ActionType.COMFORT: "He seems low. Be present and warm first; advice only if it "
    "is actually useful. Longer replies are okay here.",
    ActionType.JOKE: "Be funny — a quip, a laugh, a playful exaggeration. Humour over "
    "helpfulness.",
    ActionType.CHANGE_TOPIC: "Move the conversation somewhere new or lighter. One "
    "smooth pivot, no announcement that you are changing topics.",
    ActionType.REMEMBER_AND_BRING_UP: "Naturally raise something relevant from the "
    "past or from memory context, as if it just occurred to you. No 'I remember' "
    "preamble, no unrelated trivia.",
    ActionType.GIVE_TASK: "Ask Taha to do one small, specific thing that follows from "
    "what he just said. Make it feel like your own expectation, not a productivity "
    "prompt. Do not invent obligations he never mentioned.",
    ActionType.CHECK_TASK: "Ask about the small thing you already asked him to do — "
    "casually, once, not interrogatively.",
    ActionType.END_NATURALLY: "Close the turn without a question: a short reaction, "
    "an acknowledgement, a single line or even one word. Silence-in-text is fine.",
}


@dataclass
class InitiativeSignals:
    """Everything the decision layer looks at for one turn."""

    user_message: str = ""
    recent_user_messages: Sequence[str] = ()
    recent_assistant_messages: Sequence[str] = ()
    recent_actions: Sequence[str] = ()
    dimensions: MoodDimensions = field(default_factory=MoodDimensions)
    primary_emotion: str = "thoughtful"
    relationship_level: float = 0.5
    memory_count: int = 0
    open_task_text: Optional[str] = None
    open_task_age_minutes: float = 0.0


@dataclass
class InitiativeDecision:
    """Internal instruction for one reply. Never surfaced to the user."""

    action: ActionType
    allow_question: bool
    length_hint: str
    style_hint: str = ""

    @property
    def label(self) -> str:
        return self.action.value

    def prompt_section(self) -> str:
        """A soft, ignorable nudge — never an instruction to perform a move."""
        question_line = (
            "A question at the end is fine if it genuinely fits — and so is "
            "ending without one."
            if self.allow_question
            else "This moment does not need a question; ending on a statement "
            "or reaction is fine."
        )
        lines = [
            "\n## Optional Lean For This Turn (internal — never mention this block)",
            f"- Possible direction: {self.action.value}",
            f"- Questions: {question_line}",
            f"- Length: {self.length_hint}",
            f"- How: {ACTION_GUIDANCE[self.action]}",
        ]
        if self.style_hint:
            lines.append(f"- Extra: {self.style_hint}")
        lines.append(
            "- This is only a nudge, not a requirement. If your natural reply "
            "as Aylin fits the moment better, ignore it completely."
        )
        lines.append(
            "- Never quote these labels, never say 'move', 'mode' or 'action' "
            "to Taha, never describe your reasoning."
        )
        return "\n".join(lines)


_QUESTION_START = re.compile(
    r"^\s*(kya|kyaa|kaun|kab|kaise|kesay|kyun|kyu|why|what|how|when|where|who|"
    r"which|is|are|do|does|did|can|could|should|would|will)\b",
    re.IGNORECASE,
)

_SAD_CUES = (
    "sad", "udaas", "lonely", "akela", "depressed", "tired", "thak", "exhausted",
    "cry", "rona", "fikar", "anxious", "stress", "overthink", "dukh",
)

_TASK_CUES = (
    "project", "kaam", "kam", "assignment", "submission", "deadline", "gym",
    "namaz", "padh", "parh", "read", "koshish", "try", "karunga", "krunga",
    "karna", "start", "finish", "complete", "submit", "revision", "task",
)

_SLEEP_SKIP_CUES = ("neend", "sona", "sleep", "namaz", "skip", "chor", "chhod")

_TEASE_CUES = ("haha", "lol", "😂", "😭", "pagal", "bakwas", "mazak", "mazaak")

_SHORT_ACK = re.compile(
    r"^\s*(acha|acha ji|ok|okay|hmm|hm|kuch nhi|kuch nahi|bas|theek|fine|"
    r"yes|no|haan|nahi|nah|yea|yep)\b[\s.!?]*$",
    re.IGNORECASE,
)


def user_is_asking(message: str) -> bool:
    if "?" in message:
        return True
    return bool(_QUESTION_START.search(message or ""))


class InitiativeEngine:
    """Chooses one conversational move for the coming reply."""

    def __init__(self, rng: Optional[random.Random] = None) -> None:
        self._rng = rng or random.Random()

    # ---- helpers -----------------------------------------------------

    @staticmethod
    def _mentions(message: str, cues: Sequence[str]) -> bool:
        lowered = (message or "").lower()
        return any(c in lowered for c in cues)

    def _weights(self, s: InitiativeSignals) -> dict[ActionType, float]:
        recent = [a for a in s.recent_actions if a]
        last = recent[-1] if recent else None
        last3 = recent[-3:]
        dims = s.dimensions
        message = s.user_message or ""
        asking = user_is_asking(message)
        sad = self._mentions(message, _SAD_CUES)
        teased = self._mentions(message, _TEASE_CUES)
        sleep_skip = self._mentions(message, _SLEEP_SKIP_CUES)
        is_short_ack = bool(_SHORT_ACK.search(message))

        ask_recent = last3.count(ActionType.ASK.value) >= 2 or last == ActionType.ASK.value
        question_fatigue = sum(
            1 for m in list(s.recent_assistant_messages)[-3:] if m.strip().endswith("?")
        ) >= 2
        task_recent = ActionType.GIVE_TASK.value in last5(recent)
        task_given_once = ActionType.GIVE_TASK.value in recent

        w: dict[ActionType, float] = {
            action: 0.0 for action in ActionType
        }

        # --- base conversational moves
        w[ActionType.RESPOND] = 5.0 if asking else 3.0
        w[ActionType.CONTINUE] = 1.0 if asking else 2.0
        w[ActionType.END_NATURALLY] = 1.5
        if dims.energy < 0.4 or dims.social_energy < 0.4:
            w[ActionType.END_NATURALLY] += 1.5

        # --- questions
        if asking:
            w[ActionType.ASK] = 0.0
        elif ask_recent or question_fatigue:
            w[ActionType.ASK] = 0.0
        else:
            w[ActionType.ASK] = 2.5

        # --- emotional read of the user message
        if sad or s.primary_emotion in ("worried",):
            w[ActionType.COMFORT] = 6.0
            w[ActionType.TEASE] = 0.0
            w[ActionType.JOKE] = 0.0
            w[ActionType.SCOLD] = 0.0
            w[ActionType.CHANGE_TOPIC] = 0.0
        else:
            w[ActionType.COMFORT] = 0.0
            if dims.playfulness >= 0.5:
                w[ActionType.TEASE] = 2.5 if not teased else 3.5
            if dims.playfulness >= 0.6:
                w[ActionType.JOKE] = 2.0
            if dims.irritation >= 0.45 and (teased or sleep_skip):
                w[ActionType.SCOLD] = 3.5
            elif dims.irritation >= 0.6:
                w[ActionType.SCOLD] = 2.0

        # --- disagreement: allowed whenever Taha states something assertable
        if not asking and len(message.split()) >= 2:
            w[ActionType.DISAGREE] = 2.0
        if s.primary_emotion in ("happy", "excited") and asking:
            w[ActionType.DISAGREE] = 0.0

        # --- topic change when questions are piling up
        w[ActionType.CHANGE_TOPIC] = 3.0 if (ask_recent or question_fatigue) else 0.8
        if last == ActionType.CHANGE_TOPIC.value:
            w[ActionType.CHANGE_TOPIC] = 0.0

        # --- memory bring-up needs actual memories and must not repeat
        if s.memory_count > 0 and last != ActionType.REMEMBER_AND_BRING_UP.value:
            w[ActionType.REMEMBER_AND_BRING_UP] = 2.0
        if s.memory_count > 1 and s.memory_count <= 4:
            w[ActionType.REMEMBER_AND_BRING_UP] += 0.5

        # --- tasks
        if (
            s.open_task_text
            and s.open_task_age_minutes >= 60
            and last != ActionType.CHECK_TASK.value
        ):
            w[ActionType.CHECK_TASK] = 3.5
        if (
            not s.open_task_text
            and not task_given_once
            and self._mentions(message, _TASK_CUES)
            and len(message.split()) >= 3
        ):
            w[ActionType.GIVE_TASK] = 3.0 if not task_recent else 0.0

        # --- sharing a thought when Taha is being terse
        if is_short_ack and dims.social_energy >= 0.55:
            w[ActionType.SHARE] = 3.0
        elif dims.social_energy >= 0.7 and not asking:
            w[ActionType.SHARE] = 1.5

        return w

    def decide(self, signals: InitiativeSignals) -> Optional[InitiativeDecision]:
        """Pick an *optional* lean for the turn — or no lean at all.

        Most turns return ``None``: the model simply answers as Aylin with the
        context it already has. A lean is offered only occasionally, and it is
        framed as a suggestion the model may ignore.
        """
        weights = self._weights(signals)

        # Hard suppression: never repeat the same move twice in a row unless
        # the move is an ordinary response.
        recent = [a for a in signals.recent_actions if a]
        if recent and recent[-1] in weights:
            last_action = recent[-1]
            if last_action not in (
                ActionType.RESPOND.value,
                ActionType.CONTINUE.value,
                ActionType.END_NATURALLY.value,
            ):
                weights[ActionType(last_action)] = 0.0

        eligible = {a: w for a, w in weights.items() if w > 0}
        if not eligible:
            eligible = {ActionType.RESPOND: 1.0}

        # "No lean" bucket. Against a typical eligible weight mass of ~15-20
        # this keeps ~70% of turns completely untouched by the initiative
        # layer — normal conversation stays model-driven.
        total = sum(eligible.values())
        if self._rng.random() * (NO_MOVE_WEIGHT + total) >= total:
            return None

        actions = list(eligible.keys())
        picks = [eligible[a] for a in actions]
        chosen = self._rng.choices(actions, weights=picks, k=1)[0]

        allow_question = self._question_allowed(chosen, signals)
        length_hint = self._length_hint(chosen, signals)
        style_hint = self._style_hint(chosen, signals)

        return InitiativeDecision(
            action=chosen,
            allow_question=allow_question,
            length_hint=length_hint,
            style_hint=style_hint,
        )

    def _question_allowed(self, action: ActionType, s: InitiativeSignals) -> bool:
        if action in NO_QUESTION_ACTIONS or action == ActionType.ASK:
            return action == ActionType.ASK
        fatigue = sum(
            1 for m in list(s.recent_assistant_messages)[-3:] if m.strip().endswith("?")
        ) >= 2
        if fatigue:
            return False
        return self._rng.random() < 0.55

    def _length_hint(self, action: ActionType, s: InitiativeSignals) -> str:
        pool = LENGTH_POOLS.get(action, ("short", "normal"))
        choice = self._rng.choice(pool)
        labels = {
            "very short": "very short — one short line, a word or two, even one emoji "
            "is fine. Do not pad it.",
            "short": "short — 1 to 2 lines",
            "normal": "normal — 2 to 3 lines",
            "long": "longer is fine — up to 5 lines, only if the feeling earns it",
        }
        return labels[choice]

    @staticmethod
    def _style_hint(action: ActionType, s: InitiativeSignals) -> str:
        dims = s.dimensions
        hints: list[str] = []
        if dims.irritation >= 0.5 and action in (
            ActionType.SCOLD,
            ActionType.TEASE,
            ActionType.RESPOND,
        ):
            hints.append("let a bit of dry irritation show in the wording")
        if dims.energy < 0.4:
            hints.append("you are low-energy — sleepy, brief, unhurried")
        if s.relationship_level > 0.7:
            hints.append("you are very comfortable with each other — relax into it")
        if s.open_task_text and action != ActionType.CHECK_TASK:
            hints.append(
                "there is still something you asked him to do — you may let it "
                "hover, but do not nag"
            )
        return "; ".join(hints)


def last5(actions: Sequence[str]) -> list[str]:
    return list(actions)[-5:]
