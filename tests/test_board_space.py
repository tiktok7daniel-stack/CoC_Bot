"""Board coordinate spaces (royale.perception.board_space) against real recorded LDPlayer tower positions.

Fixture: median detector boxes of the six towers over 2431 720x1280 Live frames (8 sessions, 2026-12-06/07).
Public footprints (cr_bot.features.action_space; rows from the top): princess towers cols 2-4 and 13-15, enemy rows 5-7,
own rows 24-26; king towers cols 7-10. So tower centres sit at columns 3.5 / 14.5 / 9.0 and the two princess towers of
a lane are 19 rows apart."""
import json
import os
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
TOWERS = json.loads((Path(__file__).parent / "fixtures/royale_board/ldplayer_towers.json").read_text())["towers"]

from royale.perception.board_space import Board, CrBotBoard, ROWS, farmer_tile   # noqa: E402


def centre(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


@dataclass(frozen=True)
class Unit:
    name: str
    box: tuple


class Phone:
    """clashai.tiles.PHONE's values (the user's REDMAGIC phone grid), so these tests run without the Clash-AI runtime."""
    x0, tw, y0, th = 0.205 - 3.5 * (0.59 / 11), 0.59 / 11, 0.425 - 16 * 0.01737, 0.01737

    def center(self, col, row):
        return self.x0 + (col + .5) * self.tw, self.y0 + (row + .5) * self.th


class NineSixteenBoardTest(unittest.TestCase):
    board = Board(720, 1280)

    def test_profile_fits_recorded_towers(self):
        want = {"left": 3.5, "right": 14.5, "king": 9.0}
        for name, box in TOWERS.items():
            col, _ = self.board.to_board(*centre(box))
            # Detector boxes of our princess towers sit up to 0.18 columns right of the footprint centre (perspective);
            # PHONE misses the same towers by 0.55-0.76 columns.
            self.assertAlmostEqual(col, want[name.split("_")[1]], delta=0.2, msg=name)
        for side in ("left", "right"):
            gap = self.board.to_board(*centre(TOWERS[f"own_{side}"]))[1] - \
                self.board.to_board(*centre(TOWERS[f"enemy_{side}"]))[1]
            self.assertAlmostEqual(gap, 19, delta=0.4, msg=side)

    def test_every_cell_round_trips(self):
        for col in range(18):
            for row in range(32):
                self.assertEqual(self.board.cell_of(*self.board.cell_centre(col, row)), (col, row))

    def test_outside_the_board_is_none_and_bad_cells_raise(self):
        self.assertIsNone(self.board.cell_of(0.5, 0.95))          # the hand row
        self.assertIsNone(self.board.cell_of(0.01, 0.4))          # the left margin
        with self.assertRaises(ValueError):
            self.board.cell_centre(18, 0)
        with self.assertRaises(ValueError):
            self.board.cell_centre(3.0, 4)

    def test_farmer_tile_counts_rows_from_our_side(self):
        self.assertEqual(farmer_tile(3, 0), (3, ROWS - 1))
        self.assertEqual(farmer_tile(3, 31), (3, 0))


class CrBotBoardTest(unittest.TestCase):
    phone = Phone()

    def test_phone_grid_misplaces_recorded_towers_on_9_16(self):
        """The defect this layer removes: PHONE read straight off a 9:16 frame."""
        col = (centre(TOWERS["own_left"])[0] - self.phone.x0) / self.phone.tw
        gap = (centre(TOWERS["own_left"])[1] - centre(TOWERS["enemy_left"])[1]) / self.phone.th
        self.assertGreater(abs(col - 3.5), 0.4)
        self.assertGreater(gap, 22)

    def test_units_reach_the_policy_in_their_true_cell(self):
        crbot = CrBotBoard(720, 1280, phone=self.phone)
        self.assertTrue(crbot.active)
        board = crbot.board
        for col in range(18):
            for row in range(32):
                fx, fy = board.cell_centre(col, row)
                px, py = crbot.policy_fraction(fx, fy)
                self.assertEqual((int((px - self.phone.x0) / self.phone.tw), int((py - self.phone.y0) / self.phone.th)),
                                 (col, row))

    def test_box_centre_and_feet_keep_their_cell(self):
        crbot = CrBotBoard(720, 1280, phone=self.phone)
        x, y = crbot.board.cell_centre(14, 20)
        unit = Unit("musketeer", (x * 720 - 20, y * 1280 - 50, x * 720 + 20, y * 1280))
        (moved,) = crbot.policy_units([unit])
        x1, _, x2, y2 = moved.box
        self.assertEqual(int(((x1 + x2) / 2 / 720 - self.phone.x0) / self.phone.tw), 14)
        self.assertEqual(int((y2 / 1280 - 1e-9 - self.phone.y0) / self.phone.th), 20)
        self.assertEqual(moved.name, "musketeer")

    def test_chosen_cell_is_tapped_on_the_frame_board(self):
        crbot = CrBotBoard(720, 1280, phone=self.phone)
        for cell in ((3, 17), (14, 17), (8, 28), (3, 10)):
            self.assertEqual(crbot.board.cell_of(*crbot.cell_point(*cell)), cell)

    def test_other_screens_are_left_to_phone(self):
        for size in ((1080, 2400), (800, 1000)):
            crbot = CrBotBoard(*size, phone=self.phone)
            self.assertFalse(crbot.active)
            self.assertEqual(crbot.policy_fraction(0.3, 0.6), (0.3, 0.6))
            self.assertEqual(crbot.cell_point(3, 17), self.phone.center(3, 17))
            unit = Unit("knight", (1, 2, 3, 4))
            self.assertEqual(crbot.policy_units([unit]), [unit])


class PhoneLayoutTest(unittest.TestCase):
    """The opponent tracker's 1080x2400 picture: board cells must sit where PHONE expects them, pixels and boxes alike."""
    phone = Phone()

    def test_cell_centres_move_onto_phone_centres(self):
        from royale.perception.board_space import PhoneLayout

        layout = PhoneLayout(720, 1280, phone=self.phone)
        board = Board(720, 1280)
        for col in range(18):
            for row in range(32):
                fx, fy = board.cell_centre(col, row)
                px, py = self.phone.center(col, row)
                self.assertAlmostEqual(layout.x(fx * 1080), px * 1080, places=6)
                self.assertAlmostEqual(layout.y(fy * 2400), py * 2400, places=6)

    def test_frame_pixels_follow_the_boxes(self):
        import numpy as np
        from royale.perception.board_space import PhoneLayout

        layout = PhoneLayout(720, 1280, phone=self.phone)
        stretched = np.zeros((2400, 1080, 3), np.uint8)
        fx, fy = Board(720, 1280).cell_centre(14, 24)              # our right princess tower
        x, y = round(fx * 1080), round(fy * 2400)
        stretched[y - 6:y + 6, x - 6:x + 6] = 255
        box = layout.box(dict(x1=x - 6, y1=y - 6, x2=x + 6, y2=y + 6, center_x=x, center_y=y, track_id=7))
        ys, xs = np.nonzero(layout.frame(stretched)[..., 0] > 128)
        self.assertAlmostEqual(xs.mean(), box["center_x"], delta=1.5)
        self.assertAlmostEqual(ys.mean(), box["center_y"], delta=1.5)
        self.assertEqual(box["track_id"], 7)

    def test_real_frame_river_lands_in_phone_river_rows(self):
        """Recorded 720x1280 Training Camp battle frame (assets: health_frame.jpg is the repo's real 9:16 battle frame)."""
        import cv2
        import numpy as np
        from royale.perception.board_space import PhoneLayout

        img = cv2.imread(str(Path(__file__).resolve().parents[1] / "assets/royale/health_frame.jpg"))
        self.assertIsNotNone(img)
        self.assertEqual(img.shape[:2], (1280, 720))
        out = PhoneLayout(720, 1280, phone=self.phone).frame(cv2.resize(img, (1080, 2400)))
        b, g, r = (out[..., i].astype(int) for i in range(3))
        water = ((b > 170) & (r < 120) & (b - r > 90))[:, 300:780].mean(1)
        rows = np.nonzero(water > .5)[0]
        self.assertGreater(len(rows), 0)
        river = (self.phone.y0 + 15 * self.phone.th) * 2400, (self.phone.y0 + 17 * self.phone.th) * 2400
        self.assertGreaterEqual(np.median(rows), river[0])
        self.assertLessEqual(np.median(rows), river[1])

    def test_other_sources_are_untouched(self):
        import numpy as np
        from royale.perception.board_space import PhoneLayout

        layout = PhoneLayout(1080, 2400, phone=self.phone)
        frame = np.zeros((2400, 1080, 3), np.uint8)
        box = dict(x1=1, y1=2, x2=3, y2=4, center_x=2, center_y=3)
        self.assertFalse(layout.active)
        self.assertIs(layout.frame(frame), frame)
        self.assertIs(layout.box(box), box)


@unittest.skipUnless((CLASH_AI / "clashai/neural.py").is_file(), "local Clash-AI runtime not available")
class InstalledRuntimeTest(unittest.TestCase):
    """The same checks through the installed CR-Bot runtime: its PHONE grid and its action grid."""

    def setUp(self):
        sys.path.insert(0, str(CLASH_AI))
        from clashai.neural_telemetry import _load_upstream
        _load_upstream()

    def test_policy_grid_cell_matches_the_board(self):
        from cr_bot.features.action_space import ACTION_GRID
        from clashai.neural import _position
        from clashai.tiles import PHONE

        crbot = CrBotBoard(720, 1280)
        self.assertEqual((crbot.phone.x0, crbot.phone.th), (PHONE.x0, PHONE.th))
        for col, row in ((0, 0), (3, 17), (14, 24), (9, 31), (17, 15)):
            px, py = crbot.policy_fraction(*crbot.board.cell_centre(col, row))
            x = _position(px, PHONE.x0, PHONE.tw * 18, ACTION_GRID.x0, ACTION_GRID.width)
            y = _position(py, PHONE.y0, PHONE.th * 32, ACTION_GRID.y0, ACTION_GRID.height)
            self.assertEqual(ACTION_GRID.norm_to_cell(x, y), (col, row))

    def test_tracker_update_gets_frame_troops_and_clocks_in_phone_layout(self):
        import numpy as np
        from cr_bot.domain.game_state import Match
        from cr_bot.vision.units import detection_from_dict
        from royale.perception.board_space import PhoneLayout, phone_layout_tracker

        calls = []

        class Tracker:                     # stands in for EnemyCardTracker's update (external)
            def update(self, time_left_s, matches, clock_boxes=None, now_s=None, own_actions=None,
                       pending_own_spell_targets=None, arena_px=None, frame=None, **options):
                calls.append((matches, clock_boxes, frame, arena_px))

        layout = PhoneLayout(720, 1280)
        tracker = Tracker()
        phone_layout_tracker(tracker, lambda: layout)
        box = dict(x1=900, y1=1500, x2=960, y2=1600, center_x=930, center_y=1550, track_id=3, team="enemy",
                   confidence=.9, class_name="knight")
        frame = np.zeros((2400, 1080, 3), np.uint8)
        tracker.update(250, [Match(detection_from_dict(box), None)], clock_boxes=[box], now_s=1.0, frame=frame,
                       arena_px=(1, 2, 3, 4))
        (matches, clocks, sent, arena), = calls
        self.assertAlmostEqual(matches[0].troop.center_x, layout.x(930))
        self.assertAlmostEqual(matches[0].troop.y2, layout.y(1600))
        self.assertAlmostEqual(clocks[0]["center_y"], layout.y(1550))
        self.assertEqual(sent.shape, frame.shape)
        self.assertEqual(arena, (1, 2, 3, 4))

    def test_board_decision_moves_the_tap_and_keeps_the_phone_point(self):
        from royale.cr_battle_capture import board_decision
        from clashai.tiles import PHONE

        x, y = PHONE.center(3, 17)
        row = {"decision": {"card": "hog-rider", "slot": 0, "x": x, "y": y, "tile": (3, 17)},
               "execution_preview": {"target": (int(x * 720), int(y * 1280))}}
        board_decision(row, (1280, 720, 3))
        board = Board(720, 1280)
        self.assertEqual(board.cell_of(row["decision"]["x"], row["decision"]["y"]), (3, 17))
        self.assertEqual(row["farmer_board"]["phone_point"], [x, y])
        self.assertEqual(row["execution_preview"]["target"],
                         (int(row["decision"]["x"] * 720), int(row["decision"]["y"] * 1280)))
        phone_row = {"decision": {"card": "log", "slot": 0, "x": x, "y": y, "tile": (3, 17)}}
        board_decision(phone_row, (2400, 1080, 3))
        self.assertEqual((phone_row["decision"]["x"], phone_row["decision"]["y"]), (x, y))


if __name__ == "__main__":
    unittest.main()
