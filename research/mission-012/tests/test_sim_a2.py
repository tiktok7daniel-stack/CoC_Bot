"""Mission 018 regression tests for research Variant A2 (two-phase damage). Not the bot.
Run from the repo root:  python -m unittest research/mission-012/tests/test_sim_a2.py -v"""
import importlib.util, json, hashlib, math, sys, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]; ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(HERE / "sim_experimental"))
from royale import sim as BASE
from royale.brain import cards_db
import sim_variant_a2 as A2

C = cards_db()
SCEN = {"S1": [("them", "hog_rider", 3, 20), ("them", "giant", 14, 22), ("us", "cannon", 8, 8), ("us", "musketeer", 13, 6)],
        "S2": [("them", "knight", 3, 18), ("us", "knight", 3, 12)],
        "S3": [("them", "skeleton_army", 14, 18), ("us", "valkyrie", 14, 10), ("us", "fireball", 14, 16)],
        "S4": [("them", "minions", 14, 22), ("them", "balloon", 3, 24)],
        "S5": [("them", "giant", 9, 20), ("us", "pekka", 9, 13)],
        "S6": [("them", "musketeer", 4, 19), ("us", "musketeer", 4, 12)]}


def summ(mod, s, dt):
    a = mod.Arena()
    for x in SCEN[s]: a.play(*x)
    a.run_to(12.0, dt=dt)
    return sorted((u.name, u.team, round(u.hp, 2)) for u in a.units), a.towers()


def mutual(order):
    a = A2.U("knight", "us", 5.0, 5.0, C["knight"]); a.wait = 0.0; a.hp = 1.0
    b = A2.U("knight", "them", 5.0, 6.0, C["knight"]); b.wait = 0.0; b.hp = 1.0
    A2.step([a, b] if order == 0 else [b, a], 0.4)
    return a.hp > 0, b.hp > 0


class VariantA2(unittest.TestCase):
    def test_mutual_kill_symmetric_and_order_independent(self):
        self.assertEqual(mutual(0), mutual(1))
        self.assertEqual(mutual(0), (False, False))

    def test_hit_count_analytic(self):
        for dt in (0.4, 0.2, 0.1, 0.05, 0.025):
            atk = A2.U("knight", "us", 5.0, 5.0, C["knight"]); atk.wait = 0.0
            tgt = A2.U("knight", "them", 5.0, 6.0, C["knight"]); tgt.wait = 0.0; tgt.dmg = 0.0; tgt.spd = 0.0
            tgt.hp = tgt.hp0 = 1e9
            for _ in range(round(10.0 / dt)): A2.step([atk, tgt], dt)
            self.assertEqual(round((1e9 - tgt.hp) / atk.dmg), math.floor((10.0 - 1e-9) / atk.hit) + 1, dt)

    def test_default_dt_matches_fine_reference_all_scenarios(self):
        for s in SCEN:
            self.assertEqual(summ(A2, s, 0.4), summ(A2, s, 0.003125), s)

    def test_same_fine_limit_as_baseline(self):
        for s in SCEN:
            self.assertEqual(summ(A2, s, 0.003125), summ(BASE, s, 0.003125), s)

    def test_known_residual_s3_dt01(self):
        self.assertNotEqual(summ(A2, "S3", 0.1), summ(A2, "S3", 0.003125))   # M3 move-then-attack; pinned

    def test_rejects_invalid_dt_and_deterministic(self):
        for bad in (0.0, -1.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                A2.Arena().run_to(5.0, dt=bad)
        hs = {hashlib.sha256(json.dumps(summ(A2, "S1", 0.4)).encode()).hexdigest() for _ in range(3)}
        self.assertEqual(len(hs), 1)


if __name__ == "__main__":
    unittest.main()
