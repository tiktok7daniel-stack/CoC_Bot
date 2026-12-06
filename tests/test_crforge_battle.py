"""Real CRForge battles. Runs in CRForge's own Python, on a PC that has CRForge and its game tables."""
import dataclasses
import importlib.util
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import simulation as S, sim_session as W  # noqa: E402

READY = (importlib.util.find_spec("crforge_env") is not None
         and next(r for r in S.status() if r["key"] == "crforge")["battles"])


@unittest.skipUnless(READY, "needs CRForge's Python and its game tables")
class CRForgeBattleTest(unittest.TestCase):
    def setUp(self):
        self.decks = S.decks()
        self.hog, self.native = self.decks["hog"], self.decks["native"]

    def test_every_card_we_know_is_joined_by_its_id(self):
        from royale.brain import cards_db
        vector = S.CRForgeBattle._vector(1)
        cards = S.CRForgeBattle._cards
        self.assertEqual([c for c in cards_db() if cards.row.get(c) not in vector.vocabulary], [])
        for ours, theirs in (("hog_rider", "HogRider"), ("bandit", "Assassin"), ("the_log", "Log")):
            self.assertEqual(cards.row[ours], theirs)
        self.assertEqual((cards.unit["Skeleton"], cards.unit["Minion"]), ("skeletons", "minions"))

    def test_the_opening_is_the_games(self):
        view = S.CRForgeBattle((self.hog, self.native), 1).view(0)
        self.assertEqual(len(view.hand), 4)
        self.assertTrue({c.card for c in view.hand} <= set(self.hog))
        self.assertEqual((view.our_towers, view.their_towers, view.units), ((1.0,) * 3, (1.0,) * 3, ()))

    def test_a_seat_never_sees_the_opponents_deck_order_or_elixir(self):
        a, b = (S.CRForgeBattle._vector(1) and S.CRForgeBattle((self.hog, d), 5).view(0)
                for d in (self.hog, self.native))
        for field in dataclasses.fields(S.SeatView):
            if field.name not in ("legal", "tiles", "hand"):
                self.assertEqual(getattr(a, field.name), getattr(b, field.name), field.name)

    def test_a_card_lands_where_it_was_played_for_both_seats(self):
        for seat in (0, 1):
            fight = S.CRForgeBattle((self.native, self.native), 7)
            played = None
            while played is None:
                view = fight.view(seat)
                played = next((c for c in view.playable if c.card in ("knight", "mini_pekka", "musketeer", "giant")
                               and view.legal(c.slot, 4, 10)), None)
                if played is None:
                    fight.step((None, None), 5)
            fight.step([S.Play(played.slot, 4, 10) if s == seat else None for s in (0, 1)], 25)
            unit, = [u for u in fight.view(seat).units if u.mine]
            self.assertEqual(unit.card, played.card)
            self.assertAlmostEqual(unit.x, 4.5, delta=1)
            self.assertAlmostEqual(unit.y, 10.5, delta=1)
            mirror, = fight.view(1 - seat).units
            self.assertFalse(mirror.mine)
            self.assertAlmostEqual(mirror.x, 18 - unit.x, delta=0.01)
            self.assertAlmostEqual(mirror.y, 32 - unit.y, delta=0.01)

    def test_the_same_seed_is_the_same_battle_alone_or_among_others(self):
        def run(fights):
            rngs = [random.Random(n) for n in range(len(fights))]
            policy = S.RandomLegal()
            while not all(f.done for f in fights):
                acts = [(None, None) if f.done else [policy(f.view(s), g) for s in (0, 1)]
                        for f, g in zip(fights, rngs)]
                S.CRForgeBattle.step_many(fights, acts, S.CRForgeBattle.DECISION)
            return [(f.tick, f.plays, f.refused, f.winner(), f.view(0).our_towers) for f in fights]
        alone = run(S.CRForgeBattle.many([((self.hog, self.native), 11)]))
        among = run(S.CRForgeBattle.many([((self.hog, self.native), 11), ((self.native, self.hog), 12),
                                          ((self.hog, self.hog), 13)]))
        self.assertEqual(alone[0], among[0])
        self.assertEqual(among[0][2], [0, 0])

    def test_an_old_battle_is_never_read_after_its_place_is_taken(self):
        old = S.CRForgeBattle((self.hog, self.hog), 1)
        S.CRForgeBattle((self.hog, self.hog), 2)
        with self.assertRaises(RuntimeError):
            old.view(0)

    def test_a_watched_battle_is_replayed_the_same(self):
        with tempfile.TemporaryDirectory() as home:
            events = []
            args = ["watch", "--engine", "crforge", "--policy", "random", "--opponent", "random"]
            self.assertEqual(W.run(W.parse(args), W.Control(0), events.append, Path(home)), 0, events[-2:])
            frames = [e for e in events if e["event"] == "frame"]
            self.assertTrue(all(f["engine"] == "crforge" for f in frames))
            self.assertTrue(frames[-1]["done"])
            result = next(e for e in events if e["event"] == "result")
            again = []
            W.run(W.parse(["replay", "--file", result["replay"]]), W.Control(0), again.append, Path(home))
            self.assertIs(next(e for e in again if e["event"] == "result")["same_as_recorded"], True)

    def test_training_runs_on_crforge_and_says_so(self):
        with tempfile.TemporaryDirectory() as home:
            events = []
            args = ["train", "--engine", "crforge", "--run", "t", "--battles", "2", "--iterations", "1",
                    "--evaluate-seeds", "1", "--home", home]
            self.assertEqual(W.run(W.parse(args), W.Control(0), events.append, Path(home)), 0, events[-2:])
            step = next(e for e in events if e["event"] == "iteration")
            self.assertEqual((step["battles"], step["faults"]), (2, 0))
            manifest = (Path(step["checkpoint"]) / "manifest.json").read_text(encoding="utf-8")
            self.assertIn('"engine": "crforge"', manifest)
            self.assertIn("17.", manifest)


if __name__ == "__main__":
    unittest.main()
