"""royale.abi.twin (Phase C): cycle reconstruction, coordinates, and the CRForge round trip from seen plays only."""
import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from royale.abi import twin as tw  # noqa: E402
from test_abi import crforge_here  # noqa: E402

DECK = ["a", "b", "c", "d", "e", "f", "g", "h"]


def cycle(order, plays):
    """The real cycle rule, forward: -> False when a play was not in the hand."""
    hand, queue = list(order[:4]), list(order[4:])
    for card in plays:
        if card not in hand:
            return False
        k = hand.index(card)
        hand[k] = queue.pop(0)
        queue.append(card)
    return True


class CycleTest(unittest.TestCase):
    def test_found_order_lets_every_play_happen(self):
        rng = random.Random(4)
        for _ in range(200):
            order = DECK[:]
            rng.shuffle(order)
            hand, queue, plays = order[:4], order[4:], []
            for _ in range(rng.randint(0, 25)):
                card = rng.choice(hand)
                plays.append(card)
                k = hand.index(card)
                hand[k] = queue.pop(0)
                queue.append(card)
            found = tw.cycle_order(plays, DECK)
            self.assertIsNotNone(found)
            self.assertEqual(sorted(found), sorted(DECK))
            self.assertTrue(cycle(found, plays))
            self.assertTrue(cycle(tw.cycle_order(plays, DECK, order[:4]), plays))

    def test_impossible_sequences_have_no_order(self):
        self.assertIsNone(tw.cycle_order(["a", "a"], DECK))            # played twice in a row: it is in the queue
        self.assertIsNone(tw.cycle_order(["z"], DECK))                  # not in the deck
        self.assertIsNone(tw.cycle_order(["e"], DECK, ["a", "b", "c", "d"]))   # not in the hand that was read

    def test_seen_plays_leave_out_what_was_not_read(self):
        from royale.abi.opponent import OpponentModel
        from royale.perception import battle_memory as bm
        opp = OpponentModel()
        opp.saw("hog_rider", 12.0, (3, 17), "drop")
        opp.saw("zap", 20.0)
        mine = bm.Action("fireball", (4, 26), 13.0)
        for state in (bm.VALID, bm.PLANNED, bm.EXECUTED, bm.CONFIRMED):
            mine.move(state, 13.5)
        lost = bm.Action("knight", None, 15.0)
        plays, left = tw.seen_plays(opp, [mine, lost])
        self.assertEqual([(p.side, p.card, p.x, p.y, p.t) for p in plays],
                         [("enemy", "hog_rider", 3.5, 17.5, 12.0), ("own", "fireball", 4.5, 26.5, 13.5)])
        self.assertEqual(len(left), 1)
        self.assertIn("zap", left[0])

    def test_mirrored_units_for_seat_one(self):
        self.assertEqual(tw.tile_units(0, 8.5, 0.5), (8500, 500))
        self.assertEqual(tw.tile_units(1, 8.5, 0.5), (9499, 31499))


class LegalSpotTest(unittest.TestCase):
    """A troop read on the river cannot have run there: it moves to the nearest legal row, nothing else moves."""

    def test_river_rows_move_to_the_nearest_legal_row(self):
        self.assertEqual(tw.legal_spot("own", "hog-rider", 4.2, 15.3), (4.2, 14.5, True))
        self.assertEqual(tw.legal_spot("own", "hog-rider", 4.2, 16.6), (4.2, 17.5, True))
        self.assertEqual(tw.legal_spot("enemy", "hog-rider", 4.2, 16.7), (4.2, 17.5, True))   # their row 15.3
        self.assertEqual(tw.legal_spot("enemy", "hog-rider", 4.2, 15.2), (4.2, 14.5, True))   # their row 16.8

    def test_legal_reads_spells_and_tower_rows_are_kept(self):
        self.assertEqual(tw.legal_spot("own", "hog-rider", 9.3, 14.2), (9.3, 14.2, False))
        self.assertEqual(tw.legal_spot("own", "fireball", 9.0, 15.5), (9.0, 15.5, False))
        self.assertEqual(tw.legal_spot("own", "musketeer", 9.0, 0.5), (9.0, 0.5, False))     # CRForge runs it


@unittest.skipUnless(crforge_here(), "CRForge is not available on this PC")
class RoundTripTest(unittest.TestCase):
    """A CRForge battle is played; the twin is built from what one seat saw (plays, its hand, its elixir) and the
    enemy's unseen cards GUESSED, then compared with the real battle at the same tick."""

    @classmethod
    def setUpClass(cls):
        from royale.abi.runtime import ensure_crforge
        cls.saved = list(sys.path)
        ensure_crforge()
        from royale import simulation as sim
        from royale.abi import cards as cardinfo
        cls.sim, cls.cardinfo = sim, cardinfo
        decks = sim.decks()
        cls.pair = (decks["hog"], decks["native"])
        real = sim.CRForgeBattle(cls.pair, 3001)
        policies, rngs = [sim.policy("board")] * 2, [random.Random(1), random.Random(2)]
        cls.first = [real.seat_state(s) for s in (0, 1)]
        cls.T, cls.truth = 1000, None
        while real.tick < cls.T:
            real.step([policies[s](real.view(s), rngs[s]) for s in (0, 1)], real.DECISION)
        cls.truth = [real.seat_state(s) for s in (0, 1)]
        cls.doc = json.loads(real.replay_json())
        cls.twin = tw.DigitalTwin(width=3)

    @classmethod
    def tearDownClass(cls):
        sys.path[:] = cls.saved

    def seen(self, seat):
        plays = []
        for c in self.doc["cmd"]:
            c = c["c"]
            x, y = (c["px"], c["py"]) if seat == 0 else (17999 - c["px"], 31999 - c["py"])
            plays.append(tw.SeenPlay("own" if c["idHi"] == seat else "enemy", self.cardinfo.name_of(c["sel"]["os"]),
                                     x / 1000, y / 1000, c["t2"] / 20))
        return [p for p in plays if p.t * 20 <= self.T]

    def names(self, hand):
        return [self.cardinfo.name_of(h["id"]) for h in hand]

    @staticmethod
    def units(s):
        return sorted((e["card"], e["side"], e["x"], e["y"], e["hp"]) for e in s["entities"] if e["kind"] == "character")

    def build(self, seat, hyps, own_hand=True):
        plays = self.seen(seat)
        return self.twin.build(seat, self.pair[seat], plays, self.T / 20, hyps,
                               own_hand=self.names(self.first[seat]["hand"]) if own_hand else None,
                               own_hand_now=self.names(self.truth[seat]["hand"]), elixir_now=self.truth[seat]["elixir"])

    def guess(self, seat):
        seen = list(dict.fromkeys(p.card for p in self.seen(seat) if p.side == "enemy"))
        fill = [c for c in ("knight", "archers", "musketeer", "valkyrie", "minions", "fireball", "zap", "skeletons")
                if c not in seen]
        return tw.Hypothesis("seen + guesses", tuple((seen + fill)[:8]))

    def test_twin_from_seen_plays_is_the_real_battle(self):
        for seat in (0, 1):
            twin, = self.build(seat, [self.guess(seat)])
            self.assertTrue(twin.ok, twin.why)
            self.assertEqual(self.units(twin.fight.seat_state(seat)), self.units(self.truth[seat]))
            self.assertEqual(twin.fight.seat_state(seat)["towers"], self.truth[seat]["towers"])

    def test_a_hypothesis_that_cannot_be_true_is_refused(self):
        seat = 0
        wrong = tuple(c for c in self.pair[1] if c not in {p.card for p in self.seen(seat) if p.side == "enemy"})
        bad_hand = list(reversed(self.names(self.truth[seat]["hand"])))[:4]
        twins = self.build(seat, [tw.Hypothesis("enemy deck without its seen cards", (wrong + ("knight",) * 8)[:8]),
                                  tw.Hypothesis("not a card", ("not_a_card",) + tuple(self.pair[1][1:]))])
        self.assertFalse(any(t.ok for t in twins))
        self.assertTrue(all(t.why for t in twins))
        moved = self.twin.build(seat, self.pair[seat], self.seen(seat), self.T / 20, [self.guess(seat)],
                                own_hand=bad_hand, own_hand_now=self.names(self.truth[seat]["hand"]),
                                elixir_now=self.truth[seat]["elixir"])[0]
        if moved.fight is not None:                    # a wrong first hand drops our plays: the checks must see it
            self.assertFalse(moved.ok, moved.checks)

    def test_a_play_the_engine_dropped_is_caught(self):
        seat = 0
        twin, = self.build(seat, [self.guess(seat)])
        doc = json.loads(json.dumps(twin.doc))
        own = [c["c"] for c in doc["cmd"] if c["c"]["idHi"] == seat]
        last = own[-1]
        held = {c["c"]["sel"]["os"] for c in doc["cmd"] if c["c"]["idHi"] == seat}
        sp = doc["battle"][f"deck{seat}"]["sp"]
        other = next(i for i, e in enumerate(sp) if e["d"] != last["sel"]["os"] and e["d"] not in held)
        last["sel"]["os"] = sp[other]["d"]                    # a card our deck holds but the hand did not
        last["sel"]["pd"] = self.twin.item(sp[other]["d"], other, sp[other]["l"])
        twin.fight.v.start_from_replays([twin.fight.i], [doc], [self.T])
        checks = self.twin._check(twin.fight, seat, self.seen(seat), self.T, None, None, twin.hypothesis)
        self.assertFalse(checks["own_plays_run"]["ok"], checks)

    def test_too_early_is_refused(self):
        with self.assertRaises(tw.TwinError):
            self.twin.build(0, self.pair[0], [], 0.5, [self.guess(0)])


if __name__ == "__main__":
    unittest.main()
