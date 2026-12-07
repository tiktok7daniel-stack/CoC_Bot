"""royale.abi: opponent model, card knowledge, strategy and score, candidates, contract, arbiter fallbacks, and (when
CRForge is on this PC) forks that never touch the battle and never deal the opponent's real unseen cards."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.abi import candidates, cards, evaluate                    # noqa: E402
from royale.abi.arbiter import PRESETS, Arbiter                        # noqa: E402
from royale.abi.counterfactual import ForkError                        # noqa: E402
from royale.abi.opponent import OpponentModel                          # noqa: E402
from royale.abi.state import BattleState, Unit, elixir_rate            # noqa: E402
from royale.perception import battle_memory as contract                # noqa: E402

HOG = ["hog_rider", "cannon", "musketeer", "skeletons", "ice_golem", "ice_spirit", "fireball", "the_log"]


def state(units=(), hand=None, elixir=7.0, t=30.0, towers=None, crowns=(0, 0), opponent=None):
    hand = hand or [(0, "cannon", 3, True), (1, "musketeer", 4, True), (2, "skeletons", 1, True),
                    (3, "fireball", 4, True)]
    towers = towers or {k: 1.0 for k in ("own_left", "own_right", "own_king", "enemy_left", "enemy_right",
                                         "enemy_king")}
    return BattleState("test", t, elixir, hand, [], list(units), towers, {}, crowns, False,
                       opponent or OpponentModel(), legal=None)


class OpponentTest(unittest.TestCase):
    def test_elixir_from_clock_and_plays(self):
        o = OpponentModel()
        self.assertEqual(o.elixir(0.0, elixir_rate)[0], 5.0)
        o.saw("giant", 10.0)
        value, spread = o.elixir(10.0, elixir_rate)
        self.assertAlmostEqual(value, min(10, 5 + 10 / 2.8) - 5, places=1)
        self.assertGreater(o.elixir(30.0, elixir_rate)[1], spread)        # less sure as time passes

    def test_cycle_rule(self):
        o = OpponentModel()
        for i, c in enumerate(["giant", "knight", "minions", "musketeer", "fireball"]):
            o.saw(c, 10.0 + 3 * i)
        hand = o.in_hand()
        self.assertEqual(hand["giant"], 1.0)                              # not among the last four: back in hand
        self.assertEqual(hand["fireball"], 0.0)
        self.assertNotIn("giant", [c for c, _ in o.unseen_guess()])

    def test_unseen_guess_is_never_surer_than_the_free_hand_places_allow(self):
        o = OpponentModel()
        for i, c in enumerate(["hog_rider", "musketeer"]):
            o.saw(c, 10.0 + 3 * i)
        hand = o.in_hand()
        guessed = {c: p for c, p in hand.items() if c not in ("hog_rider", "musketeer")}
        self.assertTrue(guessed)
        self.assertTrue(all(p <= 4 / 6 + 1e-9 for p in guessed.values()), guessed)   # 4 free places, 6 unseen

    def test_duplicate_report_is_one_play(self):
        o = OpponentModel()
        self.assertTrue(o.saw("hog-rider", 20.0))
        self.assertFalse(o.saw("hog_rider", 20.4))


class CardsTest(unittest.TestCase):
    def test_roles_and_reach(self):
        self.assertIn("defense_building", cards.card("cannon").roles)
        self.assertIn("win", cards.card("hog_rider").roles)
        self.assertTrue(cards.card("musketeer").can_hit("minions"))
        self.assertFalse(cards.card("cannon").can_hit("minions"))
        self.assertFalse(cards.card("hog_rider").can_hit("knight"))
        self.assertIn("control", cards.card("the_log").roles)

    def test_deck_profiles_differ(self):
        hog = cards.profile(HOG)
        self.assertEqual(hog.archetype, "cycle")
        self.assertIn("hog_rider", hog.win_conditions)
        golem = cards.profile(["golem", "night_witch", "baby_dragon", "mega_minion", "lumberjack", "tornado",
                               "lightning", "barbarian_barrel"])
        self.assertEqual(golem.archetype, "beatdown")
        self.assertNotEqual(hog.reserve, golem.reserve)

    def test_answers_only_cards_that_can_hit(self):
        self.assertNotIn("cannon", cards.answers("minions", ["cannon", "musketeer", "fireball"]))


class StrategyTest(unittest.TestCase):
    def test_modes(self):
        hog = Unit(1, "hog_rider", "enemy", 3.5, 10.0)
        golem = Unit(2, "golem", "enemy", 3.5, 11.0)
        self.assertEqual(evaluate.strategy(state([hog, golem]))[0], "urgent_defense")
        self.assertEqual(evaluate.strategy(state([Unit(1, "knight", "enemy", 3.5, 17.0)]))[0], "defend")
        self.assertEqual(evaluate.strategy(state(t=150, crowns=(1, 0)))[0], "protect_lead")
        towers = {k: 1.0 for k in ("own_left", "own_right", "own_king", "enemy_right", "enemy_king")}
        towers["enemy_left"] = 0.2
        self.assertEqual(evaluate.strategy(state(towers=towers))[0], "finish")
        self.assertEqual(evaluate.strategy(state(elixir=1.0))[0], "conserve")

    def test_score_counts_towers_both_ways_and_the_worst_fork(self):
        before = {"towers": {"own_left": 1.0, "enemy_left": 1.0}, "crowns": (0, 0), "elixir": 5, "units": []}
        hurt = dict(before, towers={"own_left": 0.7, "enemy_left": 1.0})
        hit = dict(before, towers={"own_left": 1.0, "enemy_left": 0.7})
        self.assertLess(evaluate.score(before, hurt)[0], 0)
        self.assertGreater(evaluate.score(before, hit)[0], 0)
        self.assertLess(evaluate.combine([1.0, -1.0], 0.5), evaluate.combine([1.0, -1.0], 0.0))


class CandidatesTest(unittest.TestCase):
    def test_model_first_wait_second_no_duplicates(self):
        from royale.simulation import Play
        hog = Unit(1, "hog_rider", "enemy", 3.5, 16.0, vy=-2.0)
        plans = candidates.generate(state([hog]), Play(0, 8, 9), cards.profile(HOG), limit=8)
        self.assertEqual([p.kind for p in plans[:2]], ["base", "wait"])
        keys = [tuple((s.card, s.tile, s.delay_s) for s in p.steps) for p in plans]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertLessEqual(len(plans), 8)
        self.assertTrue(any(p.kind == "card" for p in plans))
        self.assertTrue(all(cards.card(s.card).can_hit("hog_rider") or cards.card(s.card).kind != "troop"
                            for p in plans if p.kind == "card" for s in p.steps))


class ContractTest(unittest.TestCase):
    def test_planned_path_and_evidence(self):
        a = contract.Action("cannon", (8, 9), 1.0)
        a.move(contract.VALIDATED, 1.0).move(contract.PLANNED, 1.0).move(contract.EXECUTED, 2.0)
        with self.assertRaises(ValueError):
            a.confirm(2.5, [])
        a.confirm(2.5, ["hand changed"])
        self.assertEqual(a.state, contract.CONFIRMED)

    def test_failure_names_a_layer(self):
        a = contract.Action("cannon", (8, 9), 1.0).move(contract.VALIDATED, 1.0).move(contract.EXECUTED, 1.0)
        with self.assertRaises(ValueError):
            a.fail(2.0, "bad luck", "?")
        a.fail(2.0, "execution", "refused")
        self.assertEqual((a.state, a.layer), (contract.FAILED, "execution"))


class FakeFight:
    refused = [0, 0]
    plays = [0, 0]


class FallbackTest(unittest.TestCase):
    """Whatever breaks inside the engine, the base model's decision goes out."""

    def arbiter(self, lookahead):
        from royale.simulation import Play
        base = lambda view, rng: Play(0, 8, 9)                       # noqa: E731
        arb = Arbiter(base, HOG, PRESETS["full"], lookahead)
        arb.fight, arb.seat, arb.pending, arb._open, arb.decision, arb.actions = FakeFight(), 0, None, [], 0, []
        arb._watch = []
        hog = Unit(1, "hog_rider", "enemy", 3.5, 16.0, vy=-2.0)
        arb.tracker = type("T", (), {"from_crforge": staticmethod(lambda fight: state([hog]))})()
        arb._feedback = lambda s: None
        return arb

    def test_fork_error_abstains_to_the_model(self):
        class Broken:
            def run(self, *a, **k):
                raise ForkError("over budget")
        arb = self.arbiter(Broken())
        play = arb(None, random.Random(0))
        self.assertEqual((play.slot, play.x, play.y), (0, 8, 9))
        self.assertEqual(arb.log[-1]["outcome"], "abstain")

    def test_any_error_abstains_to_the_model(self):
        class Crash:
            def run(self, *a, **k):
                raise KeyError("boom")
        arb = self.arbiter(Crash())
        self.assertEqual(arb(None, random.Random(0)).x, 8)
        self.assertIn("KeyError", arb.log[-1]["why"])


class KnowledgeTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def record(self, seed=1, observed=-0.3, contract_state="confirmed", outcome="tile"):
        from royale.abi import knowledge
        r = knowledge.DecisionRecord("m", seed, knowledge.split_of(seed), 20.0, {}, ["cannon", 8, 9],
                                     ["cannon", 9, 10], outcome, "test", [], expected=0.1, observed=observed,
                                     contract=contract_state)
        r.error = knowledge.classify(r)
        return r

    def test_split_errors_and_only_confirmed_build_records_teach(self):
        from royale.abi import knowledge
        store = knowledge.KnowledgeStore(self.dir.name)
        self.assertEqual(self.record().error, "strategy")
        self.assertEqual(self.record(contract_state="failed").error, "execution")
        self.assertEqual(self.record(seed=1000).split, "eval")
        store.add([self.record() for _ in range(5)])                       # confirmed build: teach
        store.add([self.record(seed=1000) for _ in range(9)])              # eval: never teaches
        store.add([self.record(contract_state="executed", outcome="card") for _ in range(9)])   # unconfirmed
        lessons = store.propose(min_count=5)
        self.assertEqual([(l["kind"], l["card"], l["count"]) for l in lessons], [("tile", "cannon", 5)])
        self.assertEqual(store.propose(min_count=5), [])                   # nothing new: no duplicate lesson

    def test_lessons_are_reviewed_and_reversible(self):
        from royale.abi import knowledge
        store = knowledge.KnowledgeStore(self.dir.name)
        store.add([self.record() for _ in range(5)])
        lid = store.propose(min_count=5)[0]["id"]
        store.accept(lid, "looked at it")
        self.assertEqual(store.revert(lid, "changed my mind")["status"], "reverted")
        self.assertEqual([h[0] for h in store.lessons()[0]["history"]], ["proposed", "accepted", "reverted"])
        with self.assertRaises(KeyError):
            store.accept("nope")

    def lesson_store(self, eval_observed, matches=4):
        from royale.abi import knowledge
        store = knowledge.KnowledgeStore(self.dir.name)
        for m in range(matches):                                          # build: 4 matches, observed far below
            store.add([dataclasses_replace(self.record(seed=10 + m, observed=-0.3 - 0.01 * k), match=f"b{m}")
                       for k in range(3)])
        for m in range(matches):
            store.add([dataclasses_replace(self.record(seed=2000 + m, observed=eval_observed - 0.01 * k),
                                           match=f"e{m}") for k in range(3)])
        lid = store.propose(min_count=5)[0]["id"]
        return store, lid

    def test_verified_lifecycle_needs_independent_evidence_before_approval(self):
        store, lid = self.lesson_store(eval_observed=-0.3)
        lesson = store.lessons()[0]
        for key in ("source", "versions", "context", "sample", "confidence", "scope", "date", "reason"):
            self.assertIn(key, lesson)
        self.assertEqual(lesson["sample"]["matches"], 4)
        with self.assertRaises(ValueError):
            store.approve(lid, "DANIEL", "too early")                     # not independently evaluated yet
        self.assertEqual(store.validate(lid)["stage"], "validated")
        self.assertEqual(store.evaluate(lid)["stage"], "independently_evaluated")
        self.assertEqual(store.approve(lid, "DANIEL", "reviewed")["stage"], "approved")
        self.assertEqual(store.monitor(lid)["history"][-1][2], "no new eval records")

    def test_lesson_that_does_not_hold_on_held_out_games_is_rejected(self):
        store, lid = self.lesson_store(eval_observed=0.4)                 # held-out games say the opposite
        store.validate(lid)
        self.assertEqual(store.evaluate(lid)["stage"], "rejected")
        with self.assertRaises(ValueError):
            store.approve(lid, "DANIEL", "no")


def dataclasses_replace(record, **kw):
    import dataclasses
    return dataclasses.replace(record, **kw)


def crforge_here():
    """Whether CRForge's packages are on this PC, WITHOUT leaving them on the path or importing them: other test
    modules decide what to skip from what this process can import, and must not see CRForge because of this one."""
    import importlib.util
    from royale.abi.runtime import ensure_crforge
    saved = list(sys.path)
    try:
        return ensure_crforge() is None and importlib.util.find_spec("crforge_env") is not None
    finally:
        sys.path[:] = saved


@unittest.skipUnless(crforge_here(), "CRForge is not available on this PC")
class LookaheadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from royale.abi.runtime import ensure_crforge
        cls.saved = list(sys.path)
        ensure_crforge()

    @classmethod
    def tearDownClass(cls):
        sys.path[:] = cls.saved

    def test_forks_leave_the_battle_alone_and_deal_our_guess(self):
        from royale.abi.counterfactual import Lookahead, Plan
        from royale import simulation as sim
        d = sim.decks()
        fight = sim.CRForgeBattle((d["hog"], d["native"]), 3)
        for _ in range(12):
            fight.step([None, None], 20)
        look = Lookahead(4, rollout_factory=lambda: sim.policy("wait"))
        tick, towers = fight.tick, fight.view(0).our_towers
        o = OpponentModel()
        dealt = look.unseen(fight, 0, o)
        other = sim.CRForgeBattle.__new__(sim.CRForgeBattle)
        self.assertTrue(dealt)
        before, values, info = look.run(fight, 0, [Plan("a", "", []), Plan("b", "", [])], o, horizon_s=2, forks=2)
        self.assertEqual((fight.tick, fight.view(0).our_towers), (tick, towers))
        self.assertEqual(len(values), 2)
        self.assertEqual(info["unseen_dealt"], dealt)
        del other


if __name__ == "__main__":
    unittest.main()
