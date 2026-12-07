"""royale.action_diagnosis on a session laid out like ~/.CoC_Bot/royale_sessions (values from recorded LDPlayer plays)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import action_diagnosis as ad            # noqa: E402
from royale.perception.board_space import Board      # noqa: E402

PHONE = (0.205 - 3.5 * (0.59 / 11), 0.59 / 11, 0.425 - 16 * 0.01737, 0.01737)     # clashai.tiles.PHONE


def phone_point(col, row):
    x0, tw, y0, th = PHONE
    return x0 + (col + .5) * tw, y0 + (row + .5) * th


def look(frame, t, hand, elixir, decision=None):
    row = {"frame": frame, "elapsed_s": t, "outcome": "proposal" if decision else "neural_wait",
           "battle_evidence": {"hand": [[card, True] for card in hand], "elixir": elixir,
                               "towers": [3052, 4824, 3052, 3052, 4824, 3052]}}
    if decision:
        card, slot, (x, y), tile = decision
        row["decision"] = {"card": card, "slot": slot, "x": x, "y": y, "tile": list(tile)}
        row["execution_preview"] = {"status": "control_disabled", "frame_pixel": [int(x * 720), int(y * 1280)]}
    return row


def own_half(card, down):
    mask = np.zeros((32, 18), bool)
    mask[17:] = True
    if card in ("fireball", "log"):
        mask[:] = True
    return mask


class DiagnoseTest(unittest.TestCase):
    def session(self, events, plays):
        folder = Path(tempfile.mkdtemp())
        (folder / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
        (folder / "plays.jsonl").write_text("\n".join(json.dumps(p) for p in plays), encoding="utf-8")
        return folder

    def test_phone_point_on_9_16_is_a_coordinate_error_and_a_taken_play_is_confirmed(self):
        hand = ["hog-rider", "musketeer", "fireball", "log"]
        folder = self.session(
            [look(1983, 35.9, hand, 10.0, ("hog-rider", 0, phone_point(3, 17), (3, 17))),
             look(2006, 36.6, ["ice-golem", *hand[1:]], 6.0)],
            [{"frame": 1983, "result": "PLAYED"}, {"frame": 2006, "result": "SKIP"}])
        (play,) = ad.diagnose(folder, own_half)
        self.assertEqual(play.intended, (3, 17))
        self.assertEqual(play.landed, Board(720, 1280).cell_of(*phone_point(3, 17)))
        self.assertIn(ad.COORDINATE, play.causes)
        self.assertTrue(play.confirmed)
        self.assertNotIn(ad.UNCONFIRMED, play.causes)

    def test_a_board_point_has_no_coordinate_error(self):
        point = Board(720, 1280).cell_centre(14, 23)
        hand = ["musketeer", "ice-spirit", "fireball", "log"]
        folder = self.session(
            [look(629, 7.6, hand, 8.1, ("musketeer", 0, point, (14, 23))),
             look(650, 8.3, ["cannon", *hand[1:]], 4.2)],
            [{"frame": 629, "result": "PLAYED"}])
        (play,) = ad.diagnose(folder, own_half)
        self.assertEqual(play.causes, [])

    def test_unchanged_hand_and_elixir_is_a_touch_the_game_ignored(self):
        """Recorded session 2026-12-07 10:20: musketeer and ice spirit sent 26 times, hand and full elixir never moved."""
        hand = ["fireball", "ice-spirit", "musketeer", "log"]
        point = Board(720, 1280).cell_centre(3, 23)
        folder = self.session(
            [look(756, 11.9, hand, 10.0, ("musketeer", 2, point, (3, 23))),
             look(787, 12.9, hand, 10.0), look(811, 13.7, hand, 10.0)],
            [{"frame": 756, "result": "PLAYED"}])
        (play,) = ad.diagnose(folder, own_half)
        self.assertEqual(play.causes, [ad.UNCONFIRMED, ad.NOT_TAKEN])

    def test_landing_on_the_river_from_a_legal_cell(self):
        board = Board(720, 1280)
        river = board.cell_centre(5, 16)
        folder = self.session([look(10, 1.0, ["musketeer", "a", "b", "c"], 9.0, ("musketeer", 0, river, (5, 17)))],
                              [{"frame": 10, "result": "PLAYED"}])
        (play,) = ad.diagnose(folder, own_half)
        self.assertIn(ad.LANDED_ILLEGAL, play.causes)
        self.assertNotIn(ad.CHOSE_ILLEGAL, play.causes)

    def test_summary_counts(self):
        hand = ["hog-rider", "musketeer", "fireball", "log"]
        folder = self.session(
            [look(1, 1.0, hand, 10.0, ("hog-rider", 0, phone_point(3, 17), (3, 17))),
             look(2, 1.5, ["cannon", *hand[1:]], 6.0)],
            [{"frame": 1, "result": "PLAYED"}])
        report = ad.summary(ad.diagnose(folder, own_half))
        self.assertEqual(report["plays"], 1)
        self.assertEqual(report["confirmed"], 1)
        self.assertEqual(report["causes"], {ad.COORDINATE: 1})
        self.assertEqual(sum(report["cell_shift_counts"].values()), 1)


if __name__ == "__main__":
    unittest.main()
