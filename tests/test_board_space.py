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
