"""Mission 015 numerical regression tests for the research copy sim_experimental/sim_variant_a.py (not the bot).
Run from the repo root:  python -m unittest research/mission-012/tests/test_sim_numerics.py -v"""
import hashlib, importlib.util, json, math, sys, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
from royale import sim as BASE
from royale.brain import cards_db
_spec = importlib.util.spec_from_file_location("sim_variant_a", HERE / "sim_experimental/sim_variant_a.py")
A = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(A)

SCEN = {"S1": [("them", "hog_rider", 3, 20), ("them", "giant", 14, 22), ("us", "cannon", 8, 8), ("us", "musketeer", 13, 6)],
        "S2": [("them", "knight", 3, 18), ("us", "knight", 3, 12)],
        "S4": [("them", "minions", 14, 22), ("them", "balloon", 3, 24)]}


def hits(mod, dt, T=10.0):
    c = cards_db()["knight"]
    atk = mod.U("knight", "us", 5.0, 5.0, c); atk.wait = 0.0
    tgt = mod.U("knight", "them", 5.0, 6.0, c); tgt.wait = 0.0; tgt.dmg = 0.0; tgt.spd = 0.0; tgt.hp = tgt.hp0 = 1e9
    n = round(T / dt)
    for _ in range(n): mod.step([atk, tgt], dt)
    return round((1e9 - tgt.hp) / atk.dmg), atk.hit


def summary(mod, scen, dt):
    a = mod.Arena()
    for team, name, x, y in SCEN[scen]: a.play(team, name, x, y)
    a.run_to(12.0, dt=dt)
    return sorted((u.name, u.team, round(u.hp, 2)) for u in a.units), a.towers()


class VariantA(unittest.TestCase):
    def test_hit_count_matches_analytic_at_every_dt(self):
        for dt in (0.4, 0.2, 0.1, 0.05, 0.025):
            n, hit = hits(A, dt)
            self.assertEqual(n, math.floor((10.0 - 1e-9) / hit) + 1, f"dt={dt}")

    def test_coarse_step_matches_fine_reference(self):
        for s in SCEN:
            self.assertEqual(summary(A, s, 0.4), summary(A, s, 0.003125), s)

    def test_same_limit_as_baseline(self):
        # the correction must not change the physics: at a fine step both agree exactly
        for s in SCEN:
            self.assertEqual(summary(A, s, 0.003125), summary(BASE, s, 0.003125), s)

    def test_deterministic(self):
        h = {hashlib.sha256(json.dumps(summary(A, "S1", 0.4)).encode()).hexdigest() for _ in range(3)}
        self.assertEqual(len(h), 1)

    def test_no_dead_units_or_overheal(self):
        for s in SCEN:
            a = A.Arena()
            for team, name, x, y in SCEN[s]: a.play(team, name, x, y)
            for t in range(1, 61):
                a.run_to(float(t))
                for u in a.units:
                    self.assertTrue(all(math.isfinite(v) for v in (u.x, u.y, u.hp)))
                    self.assertTrue(u.tower or u.hp > 0)
                    self.assertLessEqual(u.hp, u.hp0 + 1e-6)


class BaselineDocumentedDefects(unittest.TestCase):
    """The shipped simulator's known time-step defects, pinned so a future fix is noticed."""

    def test_baseline_loses_hits_from_float_cooldown(self):
        n, hit = hits(BASE, 0.1)
        self.assertEqual(n, math.floor((10.0 - 1e-9) / hit))   # one hit short of the analytic 9

    def test_baseline_coarse_step_differs_from_fine(self):
        self.assertNotEqual(summary(BASE, "S1", 0.4), summary(BASE, "S1", 0.003125))


if __name__ == "__main__":
    unittest.main()
