"""royale.abi.projectiles on made-up flights shaped like CRForge's (straight line, constant speed, 4 frames a second).
The measured accuracy in CRForge is scripts/projectile_eval.py (docs/ultimate-7.0.md)."""
import math
import unittest

from royale.abi.projectiles import ENEMY_KING, ProjectileIntel, classify

FRAME = 0.25


def flight(name, target, speed, start=ENEMY_KING, t0=1.0):
    """[(t, x, y)] from start to target, one per frame, then nothing (it landed)."""
    d = math.dist(start, target)
    ux, uy = (target[0] - start[0]) / d, (target[1] - start[1]) / d
    out, s, t = [], 0.0, t0
    while s < d:
        out.append((t, start[0] + ux * s, start[1] + uy * s))
        s += speed * FRAME
        t += FRAME
    return out


def run(name, target, speed, upto=None, start=ENEMY_KING):
    intel, preds = ProjectileIntel(), []
    pts = flight(name, target, speed, start)
    for t, x, y in pts[:upto]:
        preds = intel.observe(t, [(name, x, y)])
    if upto is None:
        t = pts[-1][0]
        for k in range(1, 4):
            intel.observe(t + k * FRAME, [])
    return intel, preds


class Flights(unittest.TestCase):
    def test_one_track_per_projectile_even_when_fast(self):
        intel, _ = run("fireball", (3.5, 6.5), 12.0)
        self.assertEqual(intel._ids, 1)                  # 3 tiles a frame is still one fireball
        self.assertEqual(len(intel.events), 1)

    def test_a_barrel_at_a_tower_lands_there(self):
        intel, preds = run("goblin_barrel", (3.5, 6.5), 8.0, upto=5)
        p = preds[0]
        self.assertEqual(p.target.kind, "normal")
        self.assertEqual(p.target.tower, "left")
        self.assertLess(math.dist(p.landing, (3.5, 6.5)), 1.0)
        self.assertAlmostEqual(p.speed, 8.0, delta=0.3)
        left = math.dist((p.x, p.y), (3.5, 6.5)) / 8.0
        self.assertAlmostEqual(p.impact_s, left, delta=0.2)

    def test_a_deep_barrel_is_a_hypothesis_and_wins_once_past_the_tower(self):
        target = (3.5, 2.5)
        pts = flight("goblin_barrel", target, 8.0)
        intel = ProjectileIntel()
        mid = None
        for t, x, y in pts:
            preds = intel.observe(t, [("goblin_barrel", x, y)])
            if y > 12 and preds:
                mid = preds[0]
            last = preds[0] if preds else last
        self.assertIn("deep", [h.kind for h in mid.hypotheses])
        self.assertEqual(last.target.kind, "deep")       # past the tower: normal dropped

    def test_the_landing_is_where_it_vanished(self):
        intel, _ = run("goblin_barrel", (14.5, 3.5), 8.0)
        _, _, _, name, (x, y) = intel.events[0]
        self.assertLess(math.dist((x, y), (14.5, 3.5)), 1.2)
        self.assertEqual(classify((x, y)), "deep")

    def test_a_decoy_at_the_bridge(self):
        intel, preds = run("goblin_barrel", (8.5, 13.5), 8.0, upto=3)
        self.assertIn("short", [h.kind for h in preds[0].hypotheses])
        self.assertEqual(classify((8.5, 13.5)), "short")

    def test_arrows_are_one_sighting(self):
        intel = ProjectileIntel()
        preds = intel.observe(1.0, [("arrows", 8.4, 26.9), ("arrows", 8.8, 27.2), ("arrows", 9.4, 27.4)])
        self.assertEqual(len(preds), 1)

    def test_an_area_spell_is_known_at_once(self):
        intel = ProjectileIntel()
        p = intel.observe(2.0, [("Poison", 4.5, 9.5)])[0]
        self.assertEqual(p.name, "poison")
        self.assertEqual(p.landing, (4.5, 9.5))
        self.assertEqual(p.confidence, 1.0)
        self.assertGreater(p.radius or 0, 2)               # from the card knowledge base

    def test_the_answer_is_timed_to_the_landing(self):
        intel, preds = run("goblin_barrel", (3.5, 6.5), 8.0, upto=4)
        a = intel.answer(preds[0], ["knight", "the_log", "zap"])
        self.assertEqual(a["card"], "the_log")
        self.assertAlmostEqual(a["tap_in_s"], preds[0].impact_s - 0.55, delta=0.01)
        self.assertIsNone(intel.answer(preds[0], ["knight"]))

    def test_results_move_the_prior(self):
        intel = ProjectileIntel()
        before = intel.prior["deep"]
        intel.learn("deep", 2)
        self.assertEqual(intel.prior["deep"], before + 2)


if __name__ == "__main__":
    unittest.main()


class OpponentDecks(unittest.TestCase):
    def setUp(self):
        from royale.abi import deck_guess
        self.g = deck_guess
        self.saved = list(deck_guess.library())
        deck_guess.set_library([
            ({"hogrider", "cannon", "musketeer", "skeletons", "icegolem", "icespirit", "fireball", "thelog"}, 3.0,
             "Cycle", "Hog", "Hog 2.6"),
            ({"hogrider", "valkyrie", "musketeer", "skeletons", "icegolem", "icespirit", "fireball", "thelog"}, 1.0,
             "Cycle", "Hog", "Hog Valk"),
            ({"golem", "nightwitch", "babydragon", "lumberjack", "tornado", "zap", "barbarianbarrel", "megaminion"},
             1.0, "Beatdown", "Golem", "Golem"),
        ])

    def tearDown(self):
        self.g.set_library(self.saved)

    def test_hypotheses_follow_the_cards_seen(self):
        h = self.g.hypotheses(["hog_rider", "the_log"])
        self.assertEqual([d["name"] for d in h][:2], ["Hog 2.6", "Hog Valk"])
        self.assertAlmostEqual(sum(d["probability"] for d in h), 1.0, places=2)
        self.assertEqual(self.g.archetypes(["golem"]), {"Beatdown": 1.0})

    def test_a_card_held_by_every_fitting_deck_is_certain(self):
        odds = self.g.card_odds(["hog_rider", "cannon"])
        self.assertEqual(odds["musketeer"], 1.0)
        self.assertNotIn("golem", odds)

    def test_nothing_fits_says_so(self):
        self.assertEqual(self.g.fit(["xbow", "tesla"]), 0)
        self.assertEqual(self.g.hypotheses(["xbow", "tesla"]), [])

    def test_the_opponent_model_offers_them(self):
        from royale.abi.opponent import OpponentModel
        m = OpponentModel()
        m.saw("hog_rider", 3.0)
        m.saw("cannon", 6.0)
        self.assertEqual(m.deck_hypotheses()[0]["name"], "Hog 2.6")
        self.assertEqual(len(m.predicted_cards()), 6)
        self.assertIn("musketeer", m.predicted_cards())
