"""royale.abi.state (Phase B): immutable numbered snapshots, facts with kind/confidence, temporal handling."""
import dataclasses
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale.abi import state as st  # noqa: E402
from royale.perception.battle_memory import ESTIMATED, OBSERVED  # noqa: E402


def row(t, frame, units=(), elixir=5.0, slots=None, towers=None):
    """A Clash Farmer frames.jsonl row on a 720x1280 frame (9:16)."""
    out = {"frame": frame, "elapsed_s": t, "width": 720, "height": 1280, "units": list(units),
           "slots": slots if slots is not None else [{"card": "knight", "ready": True}]}
    if elixir is not None:
        out["elixir"] = elixir
    if towers is not None:
        out["public_tower_hp"] = towers
    return out


def unit(track, name="knight", enemy=True, cx=360, bottom=640):
    return {"track_id": track, "name": name, "enemy": enemy, "conf": 0.9, "box": [cx - 20, bottom - 50, cx + 20, bottom]}


class SnapshotTest(unittest.TestCase):
    def test_snapshot_is_immutable_and_numbered(self):
        tr = st.StateTracker()
        a = tr.from_vision(row(10.0, 1, [unit(7)]))
        b = tr.from_vision(row(10.1, 2, [unit(7)]))
        self.assertEqual(a.battle_id, b.battle_id)
        self.assertGreater(b.revision, a.revision)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            a.elixir = 9
        with self.assertRaises(dataclasses.FrozenInstanceError):
            a.units[0].x = 1
        with self.assertRaises(TypeError):
            a.towers["enemy_king"] = 0
        with self.assertRaises(AttributeError):
            a.units.append(None)

    def test_later_plays_do_not_reach_an_old_snapshot(self):
        tr = st.StateTracker()
        a = tr.from_vision(row(10.0, 1))
        tr.opponent.saw("hog-rider", 10.5)
        b = tr.from_vision(row(11.0, 2))
        self.assertEqual(len(a.opponent.plays), 0)
        self.assertEqual(len(b.opponent.plays), 1)

    def test_same_frame_twice_is_the_same_snapshot(self):
        tr = st.StateTracker()
        r = row(10.0, 1, [unit(7)])
        self.assertIs(tr.from_vision(r), tr.from_vision(dict(r)))

    def test_clock_backwards_is_a_new_battle(self):
        tr = st.StateTracker()
        a = tr.from_vision(row(100.0, 1, [unit(7)]))
        b = tr.from_vision(row(2.0, 2))
        self.assertNotEqual(a.battle_id, b.battle_id)
        self.assertEqual(len(b.units), 0)


class FactsTest(unittest.TestCase):
    def test_missing_elixir_is_unknown_not_zero_certain(self):
        tr = st.StateTracker()
        s = tr.from_vision(row(10.0, 1, elixir=None))
        self.assertEqual(s.fact("elixir").kind, st.UNKNOWN)
        self.assertFalse(s.known("elixir"))
        self.assertFalse(any(h[3] for h in tr.from_vision(row(10.1, 2, elixir=None, slots=["knight"])).hand))

    def test_missing_elixir_after_a_reading_is_estimated_with_falling_confidence(self):
        tr = st.StateTracker()
        tr.from_vision(row(10.0, 1, elixir=4.0))
        s1 = tr.from_vision(row(10.5, 2, elixir=None))
        s2 = tr.from_vision(row(11.5, 3, elixir=None))
        self.assertEqual(s1.fact("elixir").kind, ESTIMATED)
        self.assertGreater(s1.elixir, 4.0)
        self.assertGreater(s1.fact("elixir").confidence, s2.fact("elixir").confidence)

    def test_elixir_rising_faster_than_the_game_is_doubted(self):
        tr = st.StateTracker()
        tr.from_vision(row(10.0, 1, elixir=2.0))
        s = tr.from_vision(row(10.2, 2, elixir=9.0))
        self.assertEqual(s.fact("elixir").kind, ESTIMATED)
        self.assertLess(s.fact("elixir").confidence, 0.5)
        ok = tr.from_vision(row(10.4, 3, elixir=2.2))
        self.assertEqual(ok.fact("elixir").kind, OBSERVED)

    def test_tower_hp_list_is_read_in_order(self):
        tr = st.StateTracker()
        s = tr.from_vision(row(10.0, 1, towers=[3000, 4800, 3000, 3000, 4800, 1500]))
        self.assertEqual(set(s.towers), set(st.TOWER_ORDER))
        tr.from_vision(row(9.0, 0, towers=[3000, 4800, 3000, 3000, 4800, 3000]))   # older clock: new battle
        tr2 = st.StateTracker()
        tr2.from_vision(row(10.0, 1, towers=[3000, 4800, 3000, 3000, 4800, 3000]))
        s2 = tr2.from_vision(row(10.5, 2, towers=[3000, 4800, 3000, 3000, 4800, 1500]))
        self.assertAlmostEqual(s2.towers["enemy_right"], 0.5)
        self.assertEqual(s2.fact("towers").kind, ESTIMATED)


class TemporalTest(unittest.TestCase):
    def test_track_ids_are_kept_per_unit(self):
        tr = st.StateTracker()
        s = tr.from_vision(row(10.0, 1, [unit(11, cx=200), unit(22, name="archers", cx=500)]))
        self.assertEqual({u.uid for u in s.units}, {11, 22})

    def test_unseen_unit_is_estimated_with_falling_confidence_then_departs(self):
        tr = st.StateTracker()
        tr.from_vision(row(10.0, 1, [unit(7)]))
        s1 = tr.from_vision(row(10.5, 2))
        s2 = tr.from_vision(row(11.0, 3))
        self.assertEqual(s1.units[0].known, ESTIMATED)
        self.assertGreater(s1.units[0].confidence, s2.units[0].confidence)
        s3 = tr.from_vision(row(12.0, 4))
        self.assertEqual(len(s3.units), 0)
        self.assertEqual(len(s3.departed), 1)
        self.assertLess(s3.departed[0].p_dead, 0.9)           # vision gives no life: not called dead

    def test_unit_seen_again_where_expected_keeps_its_identity(self):
        tr = st.StateTracker()
        tr.from_vision(row(10.0, 1, [unit(7)]))
        tr.from_vision(row(10.4, 2))
        s = tr.from_vision(row(10.8, 3, [unit(99)]))            # the tracker gave it a new id
        self.assertEqual([u.uid for u in s.units], [7])
        self.assertEqual(s.units[0].known, OBSERVED)

    def test_gap_is_recorded_and_estimates_across_it_are_less_sure(self):
        tr = st.StateTracker()
        tr.from_vision(row(10.0, 1, [unit(7), unit(8, name="archers", cx=500)]))
        s = tr.from_vision(row(11.4, 2, [unit(8, name="archers", cx=500)]))
        self.assertAlmostEqual(s.gap_s, 1.4)
        est = [u for u in s.units if u.known == ESTIMATED][0]
        self.assertLess(est.confidence, 1 - 1.4 / 2)

    def test_double_detection_is_one_unit(self):
        tr = st.StateTracker()
        s = tr.from_vision(row(10.0, 1, [unit(1), unit(2, cx=362)]))
        self.assertEqual(len(s.units), 1)


class VisionIdentityTest(unittest.TestCase):
    def test_class_flicker_on_one_track_keeps_the_majority_name(self):
        tr = st.StateTracker()
        for i, name in enumerate(["bat", "bat", "bat-evolution", "bat"]):
            s = tr.from_vision(row(10.0 + i * 0.2, i + 1, [unit(5, name)]))
            self.assertEqual([u.card for u in s.units], ["bat"])

    def test_detection_off_the_arena_is_not_a_unit(self):
        tr = st.StateTracker()
        s = tr.from_vision(row(10.0, 1, [unit(5, bottom=4), unit(6)]))   # bottom edge above the board's top
        self.assertEqual([u.uid for u in s.units], [6])


class LiveShadowTest(unittest.TestCase):
    def test_writes_one_line_a_battle_frame_and_never_raises(self):
        import json
        import tempfile
        from royale.abi.live_shadow import LiveShadow
        with tempfile.TemporaryDirectory() as d:
            sh = LiveShadow(d)
            self.assertIsNotNone(sh.observe({**row(10.0, 1, [unit(5)]), "battle": True}))
            self.assertIsNone(sh.observe({**row(10.2, 2), "battle": False}))           # menus: nothing
            for i in range(10):                                                        # broken rows
                self.assertIsNone(sh.observe({"battle": True, "frame": 3 + i, "elapsed_s": "x"}))
            self.assertFalse(sh.enabled)                                               # turned itself off
            self.assertIsNone(sh.observe({**row(12.0, 20, [unit(5)]), "battle": True}))
            sh.close()
            lines = (Path(d) / "battle_state.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            summary = json.loads((Path(d) / "battle_state_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["frames"], 1)
            self.assertEqual(len(summary["errors"]), 5)


if __name__ == "__main__":
    unittest.main()
