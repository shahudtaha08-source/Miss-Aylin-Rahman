"""Initiative layer: how Aylin takes a conversational turn."""

from __future__ import annotations

import random
import unittest

from brain.initiative import (
    ACTION_GUIDANCE,
    NO_QUESTION_ACTIONS,
    ActionType,
    InitiativeEngine,
    InitiativeSignals,
    user_is_asking,
)


def make_engine(seed: int = 7) -> InitiativeEngine:
    return InitiativeEngine(rng=random.Random(seed))


class QuestionDetectionTests(unittest.TestCase):
    def test_detects_questions(self) -> None:
        self.assertTrue(user_is_asking("Kya tumne khana khaya?"))
        self.assertTrue(user_is_asking("why are you quiet"))
        self.assertTrue(user_is_asking("namaz ki?"))

    def test_detects_statements(self) -> None:
        self.assertFalse(user_is_asking("acha theek hai"))
        self.assertFalse(user_is_asking("main project pe kaam kar raha hoon"))
        self.assertFalse(user_is_asking(""))


class InitiativeDecisionTests(unittest.TestCase):
    @staticmethod
    def _decisions(engine: InitiativeEngine, signals, count: int) -> list:
        """Run `count` decisions with fresh engines, dropping no-lean turns."""
        return [
            d
            for d in (
                InitiativeEngine(rng=random.Random(seed)).decide(signals)
                for seed in range(count)
            )
            if d is not None
        ]

    def test_never_asks_when_user_is_asking(self) -> None:
        engine = make_engine()
        signals = InitiativeSignals(user_message="Kya tum kal free ho?")
        for decision in self._decisions(engine, signals, 40):
            self.assertNotEqual(decision.action, ActionType.ASK)
        # sanity: engine itself sees the message as a question
        self.assertEqual(engine._weights(signals)[ActionType.ASK], 0.0)

    def test_question_fatigue_suppresses_asking(self) -> None:
        signals = InitiativeSignals(
            user_message="acha theek hai",
            recent_assistant_messages=("Kal kya plan hai?", "Subah uth gaye the?"),
        )
        weights = make_engine()._weights(signals)
        self.assertEqual(weights[ActionType.ASK], 0.0)
        for decision in self._decisions(make_engine(), signals, 40):
            self.assertNotEqual(decision.action, ActionType.ASK)

    def test_lean_is_optional_most_turns_have_none(self) -> None:
        engine = make_engine(seed=5)
        none_count = 0
        total = 60
        for i in range(total):
            decision = engine.decide(
                InitiativeSignals(
                    user_message="acha theek hai bas aise hi",
                    memory_count=2,
                )
            )
            if decision is None:
                none_count += 1
        self.assertGreaterEqual(
            none_count, total // 2, f"only {none_count}/{total} turns were lean-free"
        )

    def test_questions_are_optional_not_mandatory(self) -> None:
        engine = make_engine()
        signals = InitiativeSignals(user_message="batao na")
        results = [engine.decide(signals) for _ in range(60)]
        # normal turns must pass through untouched at least sometimes
        self.assertTrue(any(d is None for d in results))
        flags = {d.allow_question for d in results if d is not None}
        self.assertIn(False, flags)
        self.assertIn(True, flags)

    def test_no_question_for_statement_only_moves(self) -> None:
        engine = make_engine()
        for seed in range(40):
            decision = InitiativeEngine(rng=random.Random(seed)).decide(
                InitiativeSignals(user_message="acha theek hai")
            )
            if decision is not None and decision.action in NO_QUESTION_ACTIONS:
                self.assertFalse(decision.allow_question, decision.action)

    def test_ask_always_allows_a_question(self) -> None:
        engine = make_engine()
        for _ in range(40):
            decision = engine.decide(
                InitiativeSignals(
                    user_message="acha theek hai",
                    recent_assistant_messages=(),
                )
            )
            if decision is not None and decision.action == ActionType.ASK:
                self.assertTrue(decision.allow_question)

    def test_no_immediate_repeat_of_distinctive_moves(self) -> None:
        for seed in range(30):
            engine = InitiativeEngine(rng=random.Random(seed))
            decision = engine.decide(
                InitiativeSignals(
                    user_message="acha theek hai",
                    recent_actions=["TEASE"],
                )
            )
            if decision is None:
                continue
            self.assertNotEqual(
                decision.action, ActionType.TEASE, f"seed={seed} repeated TEASE"
            )

    def test_varies_moves_over_a_conversation(self) -> None:
        engine = make_engine(seed=11)
        recent: list[str] = []
        chosen: set[ActionType] = set()
        lean_free = 0
        messages = [
            "Kya tumne aaj exercise ki?",
            "haha pagal 😂",
            "main project pe kaam kar raha hoon deadline hai",
            "acha",
            "I feel a bit sad today yaar",
            "bilkul nahi, main yeh nahi maanta",
        ]
        for i in range(80):
            decision = engine.decide(
                InitiativeSignals(
                    user_message=messages[i % len(messages)],
                    recent_actions=tuple(recent),
                    memory_count=3,
                )
            )
            if decision is None:
                lean_free += 1
                continue
            chosen.add(decision.action)
            recent.append(decision.action.value)
        self.assertGreaterEqual(len(chosen), 4, f"only saw {chosen}")
        self.assertGreater(lean_free, 0, "a whole conversation with no lean-free turn")

    def test_task_moves_respect_preconditions(self) -> None:
        engine = make_engine()

        # No open task → CHECK_TASK must be ineligible.
        weights = engine._weights(InitiativeSignals(user_message="deadline aa rahi hai"))
        self.assertEqual(weights[ActionType.CHECK_TASK], 0.0)

        # Open task but too fresh → still ineligible.
        weights = engine._weights(
            InitiativeSignals(user_message="acha", open_task_text="gym jana", open_task_age_minutes=10)
        )
        self.assertEqual(weights[ActionType.CHECK_TASK], 0.0)

        # Old enough and not checked last turn → eligible.
        weights = engine._weights(
            InitiativeSignals(
                user_message="acha", open_task_text="gym jana", open_task_age_minutes=120
            )
        )
        self.assertGreater(weights[ActionType.CHECK_TASK], 0.0)

        # GIVE_TASK never fires while a task is already open.
        weights = engine._weights(
            InitiativeSignals(
                user_message="project shuru karunga aaj",
                open_task_text="gym jana",
                open_task_age_minutes=5,
            )
        )
        self.assertEqual(weights[ActionType.GIVE_TASK], 0.0)

    def test_give_task_never_fires_without_task_cue(self) -> None:
        engine = make_engine()
        weights = engine._weights(InitiativeSignals(user_message="acha theek hai"))
        self.assertEqual(weights[ActionType.GIVE_TASK], 0.0)

    def test_comfort_when_user_is_low_and_no_teasing(self) -> None:
        engine = make_engine()
        weights = engine._weights(InitiativeSignals(user_message="bhot udaas hoon aaj"))
        self.assertGreater(weights[ActionType.COMFORT], 0.0)
        self.assertEqual(weights[ActionType.TEASE], 0.0)
        self.assertEqual(weights[ActionType.JOKE], 0.0)

    def test_memory_bring_up_needs_memories(self) -> None:
        engine = make_engine()
        signals = InitiativeSignals(user_message="acha theek hai")
        self.assertEqual(engine._weights(signals)[ActionType.REMEMBER_AND_BRING_UP], 0.0)
        signals.memory_count = 3
        self.assertGreater(engine._weights(signals)[ActionType.REMEMBER_AND_BRING_UP], 0.0)

    def test_length_and_guidance_defined_for_every_action(self) -> None:
        for action in ActionType:
            self.assertIn(action, ACTION_GUIDANCE)
            self.assertTrue(ACTION_GUIDANCE[action])

    def test_decision_is_reproducible_with_same_seed(self) -> None:
        signals = InitiativeSignals(user_message="bhot udaas hoon aaj", memory_count=2)
        first = InitiativeEngine(rng=random.Random(99)).decide(signals)
        second = InitiativeEngine(rng=random.Random(99)).decide(signals)
        self.assertEqual(first, second)

    def test_prompt_section_is_internal_and_ignorable(self) -> None:
        decision = None
        for seed in range(40):
            candidate = InitiativeEngine(rng=random.Random(seed)).decide(
                InitiativeSignals(user_message="acha")
            )
            if candidate is not None:
                decision = candidate
                break
        self.assertIsNotNone(decision, "no lean produced in 40 seeds")
        section = decision.prompt_section()
        self.assertIn("internal", section)
        self.assertIn("never mention", section)
        self.assertIn(decision.action.value, section)
        self.assertIn("Length:", section)
        # framed as a suggestion, never as an order
        self.assertIn("only a nudge", section)
        self.assertIn("ignore it completely", section)
        self.assertNotIn("Do NOT end with a question", section)
        self.assertNotIn("Move:", section)


class StrippingTests(unittest.TestCase):
    def test_label_leaks_are_removed(self) -> None:
        from brain.response_generator import ResponseGenerator

        leaked = "TEASE: acha bahut funny\nMove: RESPOND\nacha theek hai"
        cleaned = ResponseGenerator._strip_initiative_labels(leaked)
        self.assertNotIn("TEASE:", cleaned)
        self.assertNotIn("Move:", cleaned)
        self.assertIn("acha theek hai", cleaned)


if __name__ == "__main__":
    unittest.main()
