"""Headless battles: what a seat may see, and fair evaluation from both seats."""
import dataclasses
import random
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import engine, simulation as S  # noqa: E402

HAVE = engine.module() is not None


class NumbersTest(unittest.TestCase):
    def test_percentiles_and_interval(self):
        self.assertEqual(S.percentiles(range(1, 101)), {"p50": 50, "p95": 95, "p99": 99})
        self.assertEqual(S.percentiles([]), {})
        low, high = S.wilson(5, 10)
        self.assertTrue(0.2 < low < 0.3 and 0.7 < high < 0.8)

    def test_crforge_claims_battles_only_with_its_tables(self):
        with unittest.mock.patch.object(S, "crforge_tables", return_value=None):
            row = next(r for r in S.status() if r["key"] == "crforge")
        self.assertFalse(row["battles"])
        self.assertTrue(row["why"])


    def test_crforge_is_the_primary_engine_and_is_never_silently_replaced(self):
        self.assertEqual(S.PRIMARY, "crforge")
        with unittest.mock.patch.object(S, "crforge_tables", return_value=None), unittest.mock.patch.dict(S.CRForgeBattle._vectors, clear=True), self.assertRaises(S.EngineUnavailable):
            S.evaluate(S.Wait(), S.Wait(), [("hog", S.decks()["hog"], S.decks()["hog"])], [0], engine=S.PRIMARY)

    def test_a_fault_is_not_a_result(self):
        class Broken:
            def __init__(self, *_):
                raise S.SimulationFault("refusal")
        with unittest.mock.patch.dict(S.BATTLES, {"cpp": Broken}):
            r = S.evaluate(S.Wait(), S.Wait(), [("d", [], [])], range(2), engine="cpp")
        self.assertEqual((r["faults"], r["games"], r["win_rate"]), (4, 0, None))


@unittest.skipUnless(HAVE, "no C++ engine for this Python")
class CppBattleTest(unittest.TestCase):
    def setUp(self):
        self.deck = S.decks()["hog"]

    def fight(self, seed=3):
        return S.CppBattle((self.deck, self.deck), seed)

    def test_a_seat_never_sees_the_opponents_hand_or_real_elixir(self):
        a, b = self.fight(), self.fight()
        hand = list(b.env.get_hand_for_team(1))
        others = [c for c in b.E._deck_ids(b.m, self.deck) if c not in hand]
        self.assertTrue(b.env.set_hand_for_team(1, others[:4]))
        b.env.set_elixir_for_team(1, 9.0)
        for field in dataclasses.fields(S.SeatView):
            if field.name not in ("legal", "tiles"):
                self.assertEqual(getattr(a.view(0), field.name), getattr(b.view(0), field.name), field.name)

    def test_the_estimate_follows_visible_plays(self):
        fight, rng, policy, worst = self.fight(), random.Random(1), S.RandomLegal(), 0.0
        while not fight.done:
            fight.step([policy(fight.view(s), rng) for s in (0, 1)])
            worst = max(worst, abs(fight.estimates[1].value - fight.env.get_elixir_for_team(1)))
        self.assertGreater(fight.plays[1], 10)
        self.assertLess(worst, 0.5)

    def test_the_same_tile_is_the_same_place_for_both_seats(self):
        for seat in (0, 1):
            fight = self.fight()
            fight.env.set_elixir_for_team(seat, 10.0)
            card = next(c for c in fight.view(seat).hand if c.card in ("hog_rider", "ice_golem", "musketeer", "cannon"))
            self.assertTrue(fight.view(seat).legal(card.slot, 4, 10))
            self.assertFalse(fight.view(seat).legal(card.slot, 4, 25))
            fight.step([S.Play(card.slot, 4, 10) if s == seat else None for s in (0, 1)], ticks=1)
            unit, = [u for u in fight.view(seat).units if u.mine]
            self.assertAlmostEqual(unit.x, 4.5, delta=1.0)
            self.assertAlmostEqual(unit.y, 10.5, delta=1.0)
            mirror, = fight.view(1 - seat).units
            self.assertFalse(mirror.mine)
            self.assertAlmostEqual(mirror.x, 18 - unit.x, places=5)
            self.assertAlmostEqual(mirror.y, 32 - unit.y, places=5)

    def test_the_same_seed_is_the_same_battle(self):
        ends = []
        for frame in (None, lambda fight: None):        # watching a battle does not change it
            f = S.play((S.RandomLegal(), S.RandomLegal()), (self.deck, self.deck), 11, engine="cpp", on_frame=frame)
            ends.append((f.tick, f.plays, f.winner(), f.view(0).our_towers))
        self.assertEqual(*ends)

    def test_both_seats_are_played_and_counted(self):
        r = S.evaluate(S.RandomLegal(), S.Wait(), [("hog", self.deck, self.deck)], range(2), engine="cpp")
        self.assertEqual((r["games"], r["wins"] + r["losses"] + r["draws"]), (4, 4))
        self.assertGreater(r["wins"], r["losses"])
        self.assertEqual(r["refused_plays"], 0)

    def test_a_card_just_drawn_is_not_playable_yet(self):
        fight = self.fight()
        fight.env.set_elixir_for_team(0, 10.0)
        slot = next(c.slot for c in fight.view(0).hand if c.cost <= 4)
        x, y = next((x, y) for x in range(18) for y in range(32) if fight.view(0).legal(slot, x, y))
        fight.step([S.Play(slot, x, y), None], ticks=19)
        fight.env.set_elixir_for_team(0, 10.0)
        self.assertNotIn(slot, [c.slot for c in fight.view(0).playable])
        fight.step([None, None], ticks=1)
        self.assertIn(slot, [c.slot for c in fight.view(0).playable])
        self.assertEqual(fight.plays, [1, 0])

    def test_stop_ends_the_run(self):
        r = S.evaluate(S.Wait(), S.Wait(), [("hog", self.deck, self.deck)], range(5), engine="cpp", stop=lambda: True)
        self.assertEqual((r["games"], r["stopped"]), (0, True))

    def test_a_deck_the_engine_cannot_play_exactly_is_refused(self):
        with self.assertRaises(ValueError):
            S.CppBattle((self.deck[:7] + ["no_such_card"], self.deck), 1)


if __name__ == "__main__":
    unittest.main()
