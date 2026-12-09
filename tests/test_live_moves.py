"""The Live page draws the moves really made, keeps the boxes steady, and mirrors the emulator only where that is true."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication
from qt_ui import live_moves as M
from royale.screen_geometry import Geometry

MOVE = {"t": 100.0, "card": "inferno_tower", "card_at": (.5, .9), "target": (.53, .62), "tile": None, "dry": False,
        "confirmed": None}


class MoveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def drawn(self, move, now):
        image = QImage(360, 640, QImage.Format_ARGB32_Premultiplied)
        image.fill(0)
        p = QPainter(image)
        M.paint(p, move, 0, 0, 360, 640, 720, 1280, now=now)
        p.end()
        return image

    def test_it_is_drawn_and_then_gone(self):
        self.assertEqual(M.strength(MOVE, 99.9), 0)
        self.assertEqual(M.strength(MOVE, 100.5), 1)
        self.assertEqual(M.strength(MOVE, 103), 0)
        confirmed = {**MOVE, "confirmed": 100.4}
        self.assertEqual(M.strength(confirmed, 100.5), 1)        # confirmed early: it is still seen
        self.assertEqual(M.strength(confirmed, 101.5), 0)        # ... and goes sooner
        self.assertEqual(self.drawn(MOVE, 103), self.drawn(MOVE, 99))          # nothing at all
        self.assertNotEqual(self.drawn(MOVE, 100.5), self.drawn(MOVE, 99))

    def test_the_square_is_on_the_tile(self):
        g = Geometry(720, 1280)
        for tile in ((0, 0), (9, 18), (17, 31)):
            self.assertEqual(M.tile_at(g.tile(*tile), M.layout(720, 1280)[0]), tile)
        x, y = g.tile(9, 18)
        self.assertGreater(self.drawn({**MOVE, "target": (x, y)}, 100.6).pixelColor(int(x * 360), int(y * 640)).alpha(), 0)

    def test_a_circle_only_for_a_known_range(self):
        self.assertEqual(M.radius("inferno_tower"), 6.0)
        self.assertEqual(M.radius("fireball"), 2.5)
        self.assertIsNone(M.radius("no such card"))


class SmoothTest(unittest.TestCase):
    @staticmethod
    def box(x, n=1):
        return {"id": n, "b": [x, .5, x + .05, .55]}

    def test_a_walking_unit_is_followed_without_jumps(self):
        s, last, worst = M.SmoothBoxes(), None, 0
        for n in range(120):                                     # 2 s of 60 a second; a correction every 6th
            x = .2 + .1 * n / 60 + (.006 if n // 6 % 2 else 0)
            got = s.step([self.box(x)], n / 60)[0]["b"][0]
            if last is not None and n > 10:
                worst = max(worst, abs(got - last))
            last = got
        self.assertLess(worst, .0055)                            # the raw boxes jump .0077
        self.assertLess(abs(last - (.2 + .1 * 119 / 60)), .012)  # and it is not left behind

    def test_a_gone_box_fades(self):
        s = M.SmoothBoxes()
        s.step([self.box(.2)], 0)
        self.assertIn("fade", s.step([], .05)[0])
        self.assertEqual(s.step([], .5), [])

    def test_another_unit_is_not_dragged_over(self):
        s = M.SmoothBoxes()
        s.step([self.box(.2)], 0)
        self.assertAlmostEqual(s.step([self.box(.6)], .016)[0]["b"][0], .6)


class SourceTest(unittest.TestCase):
    def test_the_original_bots_move_is_told_and_confirmed(self):
        from royale import live_view
        with tempfile.TemporaryDirectory() as t, patch.object(live_view, "DIR", Path(t)):
            live_view.new_battle()
            live_view.move("a", {"card": "hog_rider", "slot": 1, "tile": (3, 14)})
            told = json.loads((Path(t) / "royale_live_a.move.json").read_text("utf-8"))
            self.assertEqual((told["card"], told["tile"]), ("hog_rider", [3, 14]))
            later = told["t"] + 1
            with patch.object(live_view.time, "time", return_value=later):
                self.assertIsNone(live_view._confirm(["a", "hog_rider", "b", "c"])["confirmed"])
                self.assertIsNone(live_view._confirm(["a", None, "b", "c"])["confirmed"])     # unread is not another
                self.assertEqual(live_view._confirm(["a", "knight", "b", "c"])["confirmed"], later)

    def player(self, dispatch, **more):
        from royale.crbot_play import CrBotPlayer
        p = CrBotPlayer(dispatch, costs={"knight": 3})
        p.enabled = True
        for k, v in more.items():
            setattr(p, k, v)
        x, y = Geometry(720, 1280).tile(9, 10)
        hand = [["giant", True], ["knight", True], ["zap", True], ["arrows", True]]
        event = {"outcome": "proposal", "frame": 1, "decision": {"card": "knight", "x": x, "y": y},
                 "battle_evidence": {"hand": hand, "elixir": 9.0}}
        return p, event

    def test_a_models_move_is_shown_and_confirmed_by_the_hand(self):
        sent = []
        p, event = self.player(lambda *a: sent.append(a))
        self.assertTrue(p.offer(event, (p.clock(), 720, 1280)).startswith("PLAYED"))
        self.assertEqual((p.move["card"], p.move["slot"], p.move["confirmed"]), ("knight", 1, None))
        p.observe({**event, "frame": 2})
        self.assertIsNone(p.move["confirmed"])
        after = [["giant", True], ["witch", True], ["zap", True], ["arrows", True]]
        p.observe({"frame": 3, "battle_evidence": {"hand": after}})
        self.assertTrue(p.move["confirmed"])

    def test_the_window_does_not_wait_for_the_touches(self):
        p, event = self.player(lambda *a: time.sleep(.4), background=True)
        started = time.perf_counter()
        p.offer(event, (p.clock(), 720, 1280))
        self.assertLess(time.perf_counter() - started, .2)
        p.last_play_t = -1e9
        self.assertIn("still being sent", p.offer({**event, "frame": 2}, (p.clock(), 720, 1280)))
        p._sending.join()

    def test_a_failed_or_stopped_move_is_not_shown(self):
        def fail(*_):
            raise RuntimeError("adb")
        p, event = self.player(fail)
        self.assertTrue(p.offer(event, (p.clock(), 720, 1280)).startswith("SKIP"))
        self.assertIsNone(p.move)
        sent = []
        p, _ = self.player(lambda *a: sent.append(a), halted=True)
        self.assertFalse(p._send((0, 0), (0, 0), {}))            # F9 between the decision and the touch
        self.assertEqual(sent, [])


class MirrorTest(unittest.TestCase):
    def test_the_seen_part_matches_its_source(self):
        from qt_ui.live_mirror import crop
        self.assertEqual(crop((0, 0, 360, 640), (0, 0, 999, 999), (2, 34, 722, 1314)),
                         ((0, 0, 360, 640), (2, 34, 722, 1314)))
        self.assertEqual(crop((0, -320, 360, 320), (0, 0, 999, 999), (2, 34, 722, 1314)),
                         ((0, 0, 360, 320), (2, 674, 722, 1314)))          # scrolled half away
        self.assertIsNone(crop((0, 0, 360, 640), (0, 700, 360, 900), (0, 0, 720, 1280)))

    def test_only_the_linked_ldplayer_is_mirrored(self):
        from qt_ui.live_mirror import EmulatorWindow
        e = EmulatorWindow()
        for app in ({"royale_emulator": "mumu"}, {"royale_emulator": "ldplayer", "royale_live_source": "usb"}):
            self.assertEqual(e.get(app, "main"), (0, 0))
        from gui_server.emu_setup import parse_list2
        row = parse_list2("2,LDPlayer-2,460620,1115106,1,15328,31240,720,1280,240")[0]
        self.assertEqual((row["top"], row["render"]), (460620, 1115106))


if __name__ == "__main__":
    unittest.main()
