"""6.12.0: the two branches joined. CR-Bot's move states feed the ABI action contract (watch only), and the ABI board
gives the same tile as the 6.11.0 geometry for every point (docs/integration-6.11.0-with-abi.md, sections 4 and 5)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.abi.move_contract import LATE_S, MoveContract                   # noqa: E402
from royale.perception import battle_memory as contract                    # noqa: E402
from royale.perception.board_space import Board, farmer_tile               # noqa: E402
from royale.screen_geometry import Geometry                                # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "royale_board" / "ldplayer_towers.json"


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def move(card="hog_rider"):
    return {"t": 1.0, "card": card, "tile": (3, 17), "slot": 0, "confirmed": None}


class MoveContractTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.c = MoveContract(clock=self.clock)

    def test_staged_play_ends_confirmed_with_evidence(self):
        m = move()
        for state in ("planned", "doing", "done"):
            self.c(m, state)
        a = self.c.actions[id(m)]
        self.assertEqual(a.state, contract.CONFIRMED)
        self.assertTrue(a.evidence)
        self.assertEqual([h[1] for h in a.history], [contract.VALIDATED, contract.PLANNED, contract.EXECUTED,
                                                     contract.CONFIRMED])

    def test_late_confirmation_is_not_a_failure(self):
        m = move()
        self.c(m, "doing")
        self.c(m, "unconfirmed")
        self.clock.t += LATE_S - 1
        self.c(m, "done")
        self.assertEqual(self.c.actions[id(m)].state, contract.CONFIRMED)

    def test_no_confirmation_fails_in_execution(self):
        m, other = move(), move("cannon")
        self.c(m, "doing")
        self.c(m, "unconfirmed")
        self.clock.t += LATE_S + 1
        self.c(other, "planned")                                  # any later change settles the old move
        a = self.c.actions[id(m)]
        self.assertEqual((a.state, a.layer), (contract.FAILED, "execution"))

    def test_cancel_before_and_after_the_tap_and_dry(self):
        selected, sent, dry = move(), move(), move()
        self.c(selected, "planned")
        self.c(selected, "cancelled", "switched to cannon")
        self.c(sent, "doing")
        self.c(sent, "cancelled", "input failed")
        self.c(dry, "dry")
        self.assertEqual(self.c.actions[id(selected)].state, contract.CANCELLED)
        self.assertEqual(self.c.actions[id(sent)].layer, "execution")
        self.assertNotIn(id(dry), self.c.actions)

    def test_crbot_player_reports_every_state_change(self):
        from royale.crbot_play import CrBotPlayer
        player = CrBotPlayer.__new__(CrBotPlayer)
        player.contract = self.c
        player._decision_context = {}
        player.action_sink = None
        m = move()
        player._state(m, "doing")
        player._state(m, "done")
        self.assertEqual(m["state"], "done")                       # CR-Bot's own record is unchanged in form
        self.assertEqual(self.c.summary(), {contract.CONFIRMED: 1})

    def test_a_broken_move_never_raises_into_the_player(self):
        self.c({"card": "x", "tile": 5}, "doing")                  # tile is not a point
        self.assertEqual(self.c.errors, 1)


class CoordinatesAgreeTest(unittest.TestCase):
    """ABI's Board and 6.11.0's Geometry: one tile for one point, on the measured 9:16 and 20:9 layouts."""

    def check(self, width, height):
        g, b = Geometry(width, height), Board(width, height)
        self.assertTrue(g.supported and b.supported)
        for tx in range(18):
            for ty in range(32):
                fx, fy = g.tile(tx, ty)
                self.assertEqual(farmer_tile(*b.cell_of(fx, fy)), (tx, ty))
                self.assertTrue(g.in_arena((fx, fy)))

    def test_ldplayer_9_16(self):
        self.check(720, 1280)

    def test_phone_20_9(self):
        self.check(1216, 2688)

    def test_recorded_towers_lie_in_both_arenas(self):
        towers = json.loads(FIXTURE.read_text(encoding="utf-8"))["towers"]
        g, b = Geometry(720, 1280), Board(720, 1280)
        for name, (x0, y0, x1, y1) in towers.items():
            centre = ((x0 + x1) / 2, (y0 + y1) / 2)
            self.assertTrue(g.in_arena(centre), name)
            self.assertIsNotNone(b.cell_of(*centre), name)


def crforge_here():
    import importlib.util
    from royale.abi.runtime import ensure_crforge
    saved = list(sys.path)
    try:
        return ensure_crforge() is None and importlib.util.find_spec("crforge_env") is not None
    finally:
        sys.path[:] = saved                                          # other modules must not see CRForge from here


@unittest.skipUnless(crforge_here(), "CRForge is not available on this PC")
class ShadowChangesNothingTest(unittest.TestCase):
    """The whole engine in shadow mode decides, logs what it would do, and plays exactly what the model plays."""

    @classmethod
    def setUpClass(cls):
        from royale.abi.runtime import ensure_crforge
        cls.saved = list(sys.path)
        ensure_crforge()

    @classmethod
    def tearDownClass(cls):
        sys.path[:] = cls.saved

    def plays(self, shadow):
        from royale import simulation as sim
        from royale.abi.arbiter import PRESETS, Arbiter
        from royale.abi.counterfactual import Lookahead
        d = sim.decks()
        base = sim.policy("board")
        ours = Arbiter(base, d["hog"], PRESETS["shadow"], Lookahead(24, lambda: sim.policy("board")), seed=7)             if shadow else base
        out, holder = [], []
        sim.play((ours, sim.policy("board")), (d["hog"], d["native"]), 7, engine="crforge",
                 bind=holder.append, stop=lambda: holder and holder[0].tick >= 20 * 45,
                 on_play=lambda fight, seat, act, card, conf: out.append((fight.tick, seat, card, act.x, act.y)))
        return out, getattr(ours, "log", [])

    def test_same_plays_as_the_model(self):
        plain, _ = self.plays(False)
        shadowed, log = self.plays(True)
        self.assertTrue(plain)
        self.assertEqual(plain, shadowed)
        self.assertTrue(any("would" in r for r in log))              # it did decide, it only did not act


if __name__ == "__main__":
    unittest.main()
