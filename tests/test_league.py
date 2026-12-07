import random
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import league as L  # noqa: E402


class LeagueTest(unittest.TestCase):
    def setUp(self):
        def hog_only(cards):
            if cards != ["hog"]:
                raise ValueError("the Hog deck only")
        self.any, self.hog = SimpleNamespace(name="any"), SimpleNamespace(name="hog", check_deck=hog_only)
        self.league = L.League([self.any, self.hog], {"a": ["a"], "h": ["hog"]})

    def test_a_rival_gets_only_decks_it_can_play(self):
        rng = random.Random(0)
        self.assertEqual({self.league.deck(rng, self.hog)[0] for _ in range(20)}, {"h"})
        self.assertEqual({self.league.deck(rng, self.any)[0] for _ in range(50)}, {"a", "h"})

    def test_who_beats_it_comes_up_more_often_and_nobody_is_left_out(self):
        self.league.played({"any|a": {"wins": 0, "losses": 20, "draws": 0}, "hog|h": {"wins": 60, "losses": 0, "draws": 0}})
        rng = random.Random(1)
        names = [self.league.rival(rng).name for _ in range(400)]
        self.assertGreater(names.count("any"), 4 * names.count("hog"))
        self.assertGreater(names.count("hog"), 0)

    def test_what_is_held_back_never_takes_part(self):
        rows = [{"key": k, "why": ""} for k in ("everlight", "general", "il", "active-il")]
        with patch("royale.firstlight_sim.available", return_value=rows):
            for base in ("general", "il"):
                self.assertNotIn(f"{L.held_model(base)}|", L.rivals(base))
                self.assertNotEqual(L.held_model(base), base)
        with patch("royale.simulation.CRForgeBattle.deck"):
            train, held = L.decks()
        self.assertEqual(set(held), set(L.HELD_DECKS))
        self.assertFalse(set(train) & set(held))

    def test_the_record_goes_on_after_a_pause(self):
        self.league.played({"any|a": {"wins": 1, "losses": 2, "draws": 0}})
        again = L.League([self.any], {"a": ["a"]}, self.league.record)
        again.played({"any|a": {"wins": 1, "losses": 0, "draws": 0}})
        self.assertEqual(again.record, {"rivals": {"any": [2, 2, 0]}, "decks": {"a": [2, 2, 0]}})


if __name__ == "__main__":
    unittest.main()
