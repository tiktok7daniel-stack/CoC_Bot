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



# ---------------- Mission 016 additions ----------------
import subprocess
sys.path.insert(0, str(HERE / "sim_experimental"))
import sim_variant_b as B

SCEN6 = dict(SCEN)
SCEN6.update({"S3": [("them", "skeleton_army", 14, 18), ("us", "valkyrie", 14, 10), ("us", "fireball", 14, 16)],
              "S5": [("them", "giant", 9, 20), ("us", "pekka", 9, 13)],
              "S6": [("them", "musketeer", 4, 19), ("us", "musketeer", 4, 12)]})


def summary6(mod, scen, dt):
    a = mod.Arena()
    for x in SCEN6[scen]: a.play(*x)
    a.run_to(12.0, dt=dt)
    return sorted((u.name, u.team, round(u.hp, 2)) for u in a.units), a.towers()


class Mission016(unittest.TestCase):
    def test_variant_a_all_six_scenarios_at_default_dt(self):
        for s in SCEN6:
            self.assertEqual(summary6(A, s, 0.4), summary6(A, s, 0.003125), s)

    def test_variant_a_known_residual_s3_dt01(self):
        # documented residual (M3/M4 ordering): one Valkyrie hit; pinned so a change is noticed
        self.assertNotEqual(summary6(A, "S3", 0.1), summary6(A, "S3", 0.003125))

    def test_variant_b_all_six_scenarios(self):
        for s in SCEN6:
            for dt in (0.4, 0.2, 0.1):
                self.assertEqual(summary6(B, s, dt), summary6(A, s, 0.003125), (s, dt))

    def test_all_variants_same_fine_limit(self):
        for s in SCEN6:
            ref = summary6(A, s, 0.003125)
            self.assertEqual(summary6(BASE, s, 0.003125), ref, s)
            self.assertEqual(summary6(B, s, 0.003125), ref, s)

    def test_invalid_dt_rejected_by_variants(self):
        for mod in (A, B):
            for bad in (0.0, -0.1, float("nan"), float("inf")):
                a = mod.Arena()
                with self.assertRaises(ValueError):
                    a.run_to(5.0, dt=bad)
            with self.assertRaises(ValueError):
                mod.Arena().run_to(float("nan"))

    def test_baseline_hangs_on_zero_dt(self):
        code = (f"import sys; sys.path.insert(0,{str(ROOT / 'src')!r}); from royale import sim; "
                "a=sim.Arena(); a.run_to(1.0, dt=0.0)")
        with self.assertRaises(subprocess.TimeoutExpired):
            subprocess.run([sys.executable, "-B", "-c", code], timeout=3, capture_output=True)

    def test_simultaneous_spells_add_exactly(self):
        c = cards_db()
        expected = c["knight"]["hp"] - c["fireball"]["damage"] - c["arrows"]["damage"]
        for mod in (BASE, A, B):
            a = mod.Arena(); a.play("them", "knight", 9, 20); a.run_to(1.2)
            a.play("us", "fireball", 9, 19); a.play("us", "arrows", 9, 19); a.run_to(3.0)
            k = [u for u in a.units if u.name == "knight"]
            self.assertAlmostEqual(k[0].hp, expected, places=6)

    def test_variant_a_mutual_kill_is_order_dependent(self):
        # documented M4 limitation of A: with both units ready and lethal, the first in the list wins
        out = []
        for order in (0, 1):
            c = cards_db()["knight"]
            a = A.U("knight", "us", 5.0, 5.0, c); a.wait = 0.0; a.hp = 1.0
            b = A.U("knight", "them", 5.0, 6.0, c); b.wait = 0.0; b.hp = 1.0
            A.step([a, b] if order == 0 else [b, a], 0.4)
            out.append((a.hp > 0, b.hp > 0))
        self.assertEqual(out, [(True, False), (False, True)])


if __name__ == "__main__":
    unittest.main()
