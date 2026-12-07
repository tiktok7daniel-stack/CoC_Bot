"""A battle is only made when both models can play it, and one battle a model cannot read ends alone.

The user's training stopped with FirstLight's "global card catalog is missing public opponent cards: [26000107]": the
learner (general) was put against a rival deck holding Minion Giant, a card its catalogue does not hold.
"""
import random
import sys
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import firstlight_sim as F, league as L, sim_train  # noqa: E402
from royale.simulation import CRFORGE_PYTHON  # noqa: E402

UPSTREAM = Path("C:/AI/FirstLight-CR-Next/upstream/firstlight")


def reader(cannot):
    """A model that plays any deck and reads every card but those in `cannot`."""
    def check_sight(deck):
        bad = [c for c in deck if c in cannot]
        if bad:
            raise ValueError(f"cannot read these enemy cards: {', '.join(bad)}")
    return check_sight


class LeagueSightTest(unittest.TestCase):
    def test_a_deck_the_learner_cannot_read_is_never_dealt(self):
        learner = SimpleNamespace(name="general", check_sight=reader({"minion_giant"}))
        rival = SimpleNamespace(name="royalefish", check_sight=reader(set()))
        league = L.League([rival], {"mg": ["minion_giant", "x"], "ok": ["knight"]}, None, learner, ["hog"])
        self.assertIn("mg", league.unreadable)
        rng = random.Random(0)
        self.assertEqual({league.deck(rng, rival)[0] for _ in range(30)}, {"ok"})
        self.assertIn("minion_giant", league.skipped["royalefish"]["mg"])

    def test_a_rival_that_cannot_read_the_learners_deck_gets_nothing(self):
        learner = SimpleNamespace(name="royalefish", check_sight=reader(set()))
        rival = SimpleNamespace(name="general", check_sight=reader({"minion_giant"}))
        other = SimpleNamespace(name="everlight")
        league = L.League([rival, other], {"a": ["a"]}, None, learner, ["minion_giant", "hog"])
        self.assertEqual(league.fits["general"], [])
        self.assertEqual(league.fits["everlight"], ["a"])
        self.assertIs(league.rival(random.Random(0)), other)

    def test_a_pair_that_failed_once_is_not_dealt_again(self):
        rival = SimpleNamespace(name="r")
        league = L.League([rival], {"a": ["a"], "b": ["b"]})
        league.drop("r", "a", "it stopped")
        self.assertEqual(league.fits["r"], ["b"])
        self.assertEqual(league.skipped["r"]["a"], "it stopped")


class TrainerDecksTest(unittest.TestCase):
    def playable(self, learner, rivals, opponents, both=False):
        me = SimpleNamespace(policy=learner, rivals=rivals, start=learner, deck=["hog"], skipped={},
                             plays_both=lambda: both)
        return sim_train.Trainer.playable(me, opponents), me.skipped

    def test_decks_nobody_can_read_are_left_out_with_why(self):
        learner = SimpleNamespace(name="general", check_sight=reader({"minion_giant"}))
        kept, skipped = self.playable(learner, [SimpleNamespace(name="r")], {"mg": ["minion_giant"], "k": ["knight"]})
        self.assertEqual(list(kept), ["k"])
        self.assertIn("minion_giant", skipped["mg"])

    def test_with_no_deck_left_it_says_why_before_any_battle(self):
        learner = SimpleNamespace(name="general", check_sight=reader({"minion_giant"}))
        with self.assertRaisesRegex(ValueError, "minion_giant"):
            self.playable(learner, [], {"mg": ["minion_giant"]})


class WorkerFaultTest(unittest.TestCase):
    """FirstLight's worker: a battle it cannot read is ended alone, and the others are answered."""

    def seats(self):
        seats = F.Seats.__new__(F.Seats)
        seats.battles, seats.records, seats.parts = {}, {}, __import__("collections").Counter()
        return seats

    def test_one_unreadable_battle_ends_alone(self):
        tensorized = []

        class Bad:
            unknown = {}

            def observe(self, state):
                raise ValueError("global card catalog is missing public opponent cards: [26000107]")

        class Good:
            unknown = {}

            def observe(self, state):
                return "seen"
        session = SimpleNamespace(tensorizer=SimpleNamespace(tensorize=lambda o, validate: tensorized.append(o)))
        seats = self.seats()
        seats.battles = {1: (Bad(), session), 2: (Good(), session)}
        seats.records = {1: ["kept"], 2: []}
        plays, _ms, _unknown, faults = seats.act([{"id": 1, "state": {"tick": 0}}, {"id": 2, "state": {"tick": 0}}],
                                                 True)
        self.assertEqual(list(faults), [0])
        self.assertIn("26000107", faults[0])
        self.assertEqual(tensorized, ["seen"])
        self.assertNotIn(1, seats.battles)
        self.assertNotIn(1, seats.records)
        self.assertEqual(plays, [[], []])

    def test_the_app_side_marks_only_that_battle(self):
        model = F.FirstLight.__new__(F.FirstLight)
        model.name, model.inference_ms, model.notes, model.parts, model.plans = "general", [], {}, __import__("collections").Counter(), __import__("collections").Counter()
        fights = [SimpleNamespace(fault=None, seat_state=lambda seat: {"hand": []}) for _ in range(2)]
        seats = [SimpleNamespace(fight=f, seat=0, id=n, held=deque(maxlen=2)) for n, f in enumerate(fights)]
        answer = {"ok": True, "plays": [[], []], "ms": 3.0, "unknown": {}, "faults": {"0": "ValueError: card 26000107"}}
        with patch.object(F.FirstLight, "ask", return_value=answer):
            out = model.act([(s, None) for s in seats])
        self.assertEqual(out, [None, None])
        self.assertIn("26000107", fights[0].fault)
        self.assertIsNone(fights[1].fault)


@unittest.skipUnless(UPSTREAM.is_dir() and Path(str(CRFORGE_PYTHON)).is_file(), "FirstLight is not on this PC")
class RealCatalogueTest(unittest.TestCase):
    """The general model's own catalogue, asked of FirstLight (or its cached answer)."""

    def test_general_cannot_read_minion_giant_but_reads_hog(self):
        model = F.FirstLight("general", CRFORGE_PYTHON, UPSTREAM, UPSTREAM / "x.pt", "0" * 64)
        model.check_sight(["hog_rider", "musketeer", "ice_golem", "ice_spirit", "cannon", "fireball", "the_log",
                           "skeletons"])
        with self.assertRaisesRegex(ValueError, "minion_giant"):
            model.check_sight(["minion_giant", "hog_rider"])
        self.assertTrue(F.cards_cached(str(UPSTREAM)))


if __name__ == "__main__":
    unittest.main()
