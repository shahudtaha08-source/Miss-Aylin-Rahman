"""Mood dimensions: incremental, bounded, persistent behaviour dials."""

from __future__ import annotations

import unittest

from emotions.dimensions import (
    BASELINE,
    DECAY_PER_TURN,
    MAX_STEP,
    MoodDimensions,
    describe_dimensions,
    evolve_dimensions,
)


class EvolutionTests(unittest.TestCase):
    def test_single_message_moves_each_dial_bounded(self) -> None:
        messages = [
            "haha pagal 😂 bakwas kar raha hai",
            "sorry meri galti thi yaar",
            "bhot udaas hoon aaj, akela feel kar raha hoon",
            "aaj bahut happy hoon, maza aa gaya!",
            "jaan tumhe miss kar raha hoon ❤️",
            "kyaa kar rahe ho aaj?",
        ]
        for message in messages:
            for key in BASELINE:
                start_dims = MoodDimensions(**BASELINE)
                moved = evolve_dimensions(start_dims, message)
                delta = abs(getattr(moved, key) - getattr(start_dims, key))
                bound = MAX_STEP + DECAY_PER_TURN[key] + 1e-9
                self.assertLessEqual(
                    delta, bound, f"{message!r} moved {key} by {delta}"
                )

    def test_values_stay_in_range(self) -> None:
        dims = MoodDimensions()
        for i in range(60):
            dims = evolve_dimensions(
                dims,
                "haha pagal sorry bhot sad happy pyaar",
                recent_user_messages=["haha", "bakwas"],
            )
        clamped = dims.clamped()
        for value in clamped.as_dict().values():
            self.assertGreaterEqual(value, 0.0)
            self.assertLessEqual(value, 1.0)

    def test_apology_lowers_irritation(self) -> None:
        start = MoodDimensions(**{**BASELINE, "irritation": 0.5})
        moved = evolve_dimensions(start, "sorry yaar meri galti thi")
        self.assertLess(moved.irritation, start.irritation)
        self.assertGreater(moved.warmth, start.warmth)

    def test_soft_message_lowers_energy_and_playfulness(self) -> None:
        start = MoodDimensions()
        moved = evolve_dimensions(start, "bhot udaas hoon aaj, neend nahi aa rahi")
        self.assertLess(moved.energy, start.energy)
        self.assertLess(moved.playfulness, start.playfulness)
        self.assertGreater(moved.warmth, start.warmth)

    def test_positive_message_lifts_mood(self) -> None:
        start = MoodDimensions(**{**BASELINE, "energy": 0.4})
        moved = evolve_dimensions(start, "aaj bahut happy hoon, maza aa gaya")
        self.assertGreater(moved.energy, start.energy)
        self.assertGreater(moved.playfulness, start.playfulness)

    def test_repeated_teasing_stings_more_than_one_off(self) -> None:
        base = MoodDimensions(**{**BASELINE, "irritation": 0.6})
        one_off = evolve_dimensions(base, "haha pagal 😂", recent_user_messages=[])
        repeated = evolve_dimensions(
            base,
            "haha pagal 😂",
            recent_user_messages=["haha pagal", "bakwas kar raha hai", "haha pagal 😂"],
        )
        self.assertGreater(repeated.irritation, one_off.irritation)

    def test_evolution_is_deterministic(self) -> None:
        start = MoodDimensions()
        first = evolve_dimensions(start, "sorry yaar bhot happy hoon ❤️")
        second = evolve_dimensions(start, "sorry yaar bhot happy hoon ❤️")
        self.assertEqual(first, second)

    def test_no_reset_from_quiet_message(self) -> None:
        """A neutral message must not snap the dials back to baseline."""
        start = MoodDimensions(**{**BASELINE, "warmth": 0.95, "energy": 0.35})
        moved = evolve_dimensions(start, "acha")
        self.assertGreater(moved.warmth, BASELINE["warmth"])
        self.assertLess(moved.energy, BASELINE["energy"])


class SerializationTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        dims = MoodDimensions(energy=0.4, playfulness=0.7, warmth=0.9)
        restored = MoodDimensions.from_dict(dims.as_dict())
        self.assertEqual(restored, dims)

    def test_from_dict_handles_empty_and_unknown(self) -> None:
        self.assertEqual(MoodDimensions.from_dict(None), MoodDimensions())
        restored = MoodDimensions.from_dict({"energy": 2.5, "mystery": 1.0})
        self.assertEqual(restored.energy, 1.0)


class DescribeTests(unittest.TestCase):
    def test_behavioural_guidance_not_confession(self) -> None:
        text = describe_dimensions(MoodDimensions(energy=0.2, irritation=0.6))
        self.assertTrue(text)
        for line in text.splitlines():
            self.assertTrue(line.startswith("- "), line)
        self.assertNotIn("Move:", text)
        self.assertNotIn("RESPOND", text)

    def test_steady_state_has_guidance(self) -> None:
        text = describe_dimensions(MoodDimensions())
        self.assertTrue(text.strip())
        self.assertIn("warm and affectionate", text)


if __name__ == "__main__":
    unittest.main()
