"""royale.perception.battle_memory: provenance and age of facts, the unit belief, the action contract."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.perception import battle_memory as bm  # noqa: E402


class FactTest(unittest.TestCase):
    def test_stale_fact_is_kept_but_not_used(self):
        memory = bm.BattleMemory()
        memory.put("elixir", bm.Fact(6, "elixir_digit", at=10.0, confidence=0.9, max_age_s=1.0))
        self.assertEqual(memory.get("elixir", 10.5)[0], 6)
        value, fact = memory.get("elixir", 12.0)
        self.assertIsNone(value)
        self.assertEqual(fact.describe(12.0)["age_s"], 2.0)
        self.assertFalse(fact.describe(12.0)["valid"])

    def test_older_fact_never_replaces_newer(self):
        memory = bm.BattleMemory()
        memory.put("elixir", bm.Fact(7, "digit", at=11.0))
        memory.put("elixir", bm.Fact(3, "estimate", at=10.0, kind=bm.ESTIMATED))
        self.assertEqual(memory.get("elixir", 11.0)[0], 7)

    def test_opponent_tile_is_never_called_a_drop(self):
        memory = bm.BattleMemory()
        memory.opponent_played("giant", 80.5, (8, 31))
        memory.opponent_played("giant", 80.9, (8, 31))            # the same play reported twice
        self.assertEqual(len(memory.opponent), 1)
        self.assertEqual(memory.opponent[0].tile_kind, "drop_or_first_seen")


class BeliefTest(unittest.TestCase):
    def test_constant_velocity_is_followed_and_marked_estimated(self):
        memory = bm.BattleMemory()
        for i in range(10):
            memory.see_unit(4, "hog-rider", True, i * 0.25, (3.5, 20.0 - i * 0.5))   # 2 tiles a second down
        fact = memory.units[4].where(2.25 + 0.5)
        self.assertEqual(fact.kind, bm.ESTIMATED)
        self.assertAlmostEqual(fact.value[1], 15.5 - 1.0, delta=0.3)
        self.assertEqual(memory.units[4].where(2.25).kind, bm.OBSERVED)

    def test_new_name_on_a_track_starts_a_new_belief(self):
        memory = bm.BattleMemory()
        memory.see_unit(1, "knight", False, 0.0, (3, 10))
        memory.see_unit(1, "knight", False, 0.5, (3, 11))
        memory.see_unit(1, "archer", False, 1.0, (9, 9))
        self.assertEqual(memory.units[1].where(1.0).value, (9.0, 9.0))
        memory.forget_units(5.0)
        self.assertEqual(memory.units, {})


class ActionTest(unittest.TestCase):
    def test_contract(self):
        action = bm.Action("cannon", (8, 9), 30.0)
        action.move(bm.VALID, 30.0).move(bm.EXECUTED, 30.1).move(bm.CONFIRMED, 31.0, "hand changed")
        self.assertTrue(action.done)
        self.assertEqual([h[1] for h in action.history], [bm.VALID, bm.EXECUTED, bm.CONFIRMED])

    def test_no_confirmation_without_execution(self):
        action = bm.Action("cannon", (8, 9), 30.0)
        with self.assertRaises(ValueError):
            action.move(bm.CONFIRMED, 30.5)
        action.move(bm.CANCELLED, 30.5, "threat gone")
        with self.assertRaises(ValueError):
            action.move(bm.VALID, 31.0)


if __name__ == "__main__":
    unittest.main()
