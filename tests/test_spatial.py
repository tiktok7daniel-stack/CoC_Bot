"""royale.spatial: geometry, validation layers, knowledge sources kept apart, and the shadow review never acting."""
import copy
import json
import sys
import tempfile
import unittest

import numpy as np
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from royale import action_diagnosis as ad                          # noqa: E402
from royale.perception.board_space import Board, farmer_tile       # noqa: E402
from royale.spatial import knowledge, tactics, validation          # noqa: E402
from royale.spatial.shadow import SpatialShadow                    # noqa: E402
from test_action_diagnosis import look, phone_point                 # noqa: E402

W, H = 720, 1280


def tap(tile):
    """Farmer tile -> the frame fraction of its centre on the measured 9:16 board."""
    return Board(W, H).cell_centre(*farmer_tile(*tile))


def unit_box(name, x, y, enemy):
    """A detection whose feet stand on Farmer tile floats (x, y)."""
    fx, fy = Board(W, H).to_frame(x, tactics.ROWS - y)
    px, py = fx * W, fy * H
    return {"name": name, "enemy": enemy, "box": [px - 10, py - 30, px + 10, py]}


class TacticsTest(unittest.TestCase):
    def test_names_from_every_source_reach_one_card(self):
        for name in ("hog-rider", "Hog Rider", "hog_rider"):
            self.assertEqual(tactics.norm(name), "hog_rider")
        self.assertEqual(tactics.norm("log"), "the_log")
        self.assertTrue(tactics.facts("log").anywhere)

    def test_tower_cover(self):
        self.assertIn("own_left", tactics.tower_cover(3, 9))
        self.assertEqual(tactics.tower_cover(3, 20), [])
        self.assertNotIn("own_king", tactics.tower_cover(8, 6))
        self.assertIn("own_king", tactics.tower_cover(8, 6, king_active=True))
        self.assertEqual(tactics.tower_cover(3, 9, towers_down=("own_left",)), [])

    def test_central_cannon_pulls_a_bridge_hog_and_a_corner_cannon_does_not(self):
        # CRForge, 8 seeds (docs/advanced-battle-intelligence.md): (5,10) and (8,9) took no tower damage, (1,3) 0.31
        for tile in ((5, 10), (8, 9)):
            self.assertTrue(tactics.pulls(tile, "hog_rider", (3, 17))[0], tile)
        self.assertFalse(tactics.pulls((1, 3), "hog_rider", (3, 17))[0])
        self.assertFalse(tactics.pulls((5, 10), "balloon", (3, 17))[0])       # air: no pull

    def test_reach_respects_air_and_ground(self):
        enemies = [{"name": "valkyrie", "x": 4.5, "y": 10.5}]
        self.assertEqual(tactics.in_reach(4, 11, "musketeer", enemies), ["valkyrie"])
        self.assertEqual(tactics.in_reach(4, 11, "minions", enemies), [])
        self.assertEqual(tactics.in_reach(4, 11, "cannon", [{"name": "hog_rider", "x": 4.5, "y": 11.5}]),
                         ["hog_rider"])


class ValidationTest(unittest.TestCase):
    def test_farmer_zones_match_the_brain_on_every_tile(self):
        from royale.brain import Brain
        brain = Brain([])
        for card in ("knight", "cannon", "fireball", "the_log", "hog_rider"):
            for x in range(18):
                for y in range(32):
                    self.assertEqual(validation.farmer_legal(x, y, card), brain.legal(x, y, card), (card, x, y))

    def test_pocket_opens_when_their_tower_falls(self):
        self.assertFalse(validation.farmer_legal(3, 18, "knight"))
        self.assertTrue(validation.farmer_legal(3, 18, "knight", towers_down=("enemy_left",)))
        self.assertFalse(validation.farmer_legal(14, 18, "knight", towers_down=("enemy_left",)))

    def test_clean_placement_passes(self):
        v = validation.validate("cannon", (8, 9), hand=["cannon", "log"], state_age_s=0.2, frame_shape=(H, W),
                                tap=tap((8, 9)), board_cell=farmer_tile(8, 9))
        self.assertTrue(v.ok, v.as_dict())
        self.assertIsNone(v.layer)

    def test_each_layer_is_named(self):
        cases = {
            validation.VISION: dict(hand=["log"]),
            validation.COORDINATE: dict(frame_shape=(H, W), tap=phone_point(*farmer_tile(8, 9))),
        }
        for layer, extra in cases.items():
            self.assertEqual(validation.validate("cannon", (8, 9), **extra).layer, layer)
        self.assertEqual(validation.validate("cannon", (3, 5)).layer, validation.STRATEGY)     # on our tower
        self.assertEqual(validation.validate("cannon", (8, 9), state_age_s=2.5).layer, validation.VISION)
        both = validation.validate("cannon", (3, 5), state_age_s=2.5)
        self.assertEqual(both.layer, validation.VISION)             # the earliest layer explains the rest

    def test_unverified_grid_only_warns(self):
        v = validation.validate("cannon", (8, 9), frame_shape=(2688, 1216), tap=(0.5, 0.5))
        self.assertTrue(v.ok)
        self.assertTrue(any("unverified 20:9" in w for w in v.warnings))

    def test_spell_far_from_everything_is_a_warning_not_a_failure(self):
        v = validation.validate("fireball", (8, 9), enemies=[{"name": "knight", "x": 3.5, "y": 25.5}])
        self.assertTrue(v.ok)
        self.assertTrue(v.warnings)

    def test_diagnosis_causes_map_to_layers(self):
        play = ad.Play(1, 0.0, "hog-rider", 0, (3, 17), None, None, True, True, True, [ad.COORDINATE])
        self.assertEqual(validation.layer_of_diagnosis(play), (validation.COORDINATE, ad.COORDINATE))
        play.causes = [ad.UNCONFIRMED, ad.NOT_TAKEN]
        self.assertEqual(validation.layer_of_diagnosis(play), (validation.EXECUTION, ad.NOT_TAKEN))
        play.causes = []
        self.assertEqual(validation.layer_of_diagnosis(play), (None, None))


class KnowledgeTest(unittest.TestCase):
    def test_wilson(self):
        self.assertEqual(knowledge.wilson(0, 0), 0.0)
        self.assertAlmostEqual(knowledge.wilson(8, 10), 0.4902, places=3)

    def test_split_is_per_session_and_stable(self):
        self.assertEqual(knowledge.split_of("20261207-160428"), knowledge.split_of("20261207-160428"))
        splits = {knowledge.split_of(f"s{i}") for i in range(40)}
        self.assertEqual(splits, {"train", "test"})

    def test_pro_tiles_are_mirrored_for_the_right_lane(self):
        left, right = knowledge.pro_frequency("hog_rider", "left"), knowledge.pro_frequency("hog_rider", "right")
        self.assertEqual(left["kind"], "frequency")
        self.assertGreater(left["n"], 1000)
        self.assertEqual([(17 - x, y) for (x, y), _ in left["tiles"]], [t for t, _ in right["tiles"]])

    def test_atlas_answers_carry_their_engine(self):
        found = knowledge.atlas_value("cannon", "hog_rider", (3, 17), "left")
        self.assertTrue(found)
        self.assertTrue(all(a["kind"] == "simulated" and "royale.sim" in a["source"] for a in found))

    def test_observed_plays_keep_confirmation_apart_from_counts(self):
        folder = Path(tempfile.mkdtemp()) / "20261207-160428"
        folder.mkdir()
        hand = ["hog-rider", "musketeer", "fireball", "log"]
        point = Board(W, H).cell_centre(3, 17)
        events = [look(1983, 35.9, hand, 10.0, ("hog-rider", 0, point, (3, 17))),
                  look(2006, 36.6, ["ice-golem", *hand[1:]], 6.0)]
        (folder / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
        (folder / "plays.jsonl").write_text(json.dumps({"frame": 1983, "result": "PLAYED"}), encoding="utf-8")
        obs = knowledge.Observed()
        obs.add_session(folder, mask=lambda card, down: np.ones((32, 18), bool))
        split = knowledge.split_of(folder.name)
        self.assertEqual(obs.tiles("hog_rider", split)[0][:3], (farmer_tile(3, 17), 1, 1))
        doc = obs.as_json()
        self.assertEqual(doc["schema"], knowledge.SCHEMA)
        self.assertEqual(doc["version"], obs.as_json()["version"])


class OpponentTileTest(unittest.TestCase):
    def test_troop_on_our_half_was_not_dropped_there(self):
        self.assertEqual(knowledge.opponent_tile_kind("dark-prince", (4, 11)), "first_seen_after_moving")
        self.assertEqual(knowledge.opponent_tile_kind("balloon", (1, 17)), "drop_or_first_seen")
        self.assertEqual(knowledge.opponent_tile_kind("goblin-barrel", (2, 7)), "drop_or_first_seen")   # a spell
        self.assertEqual(knowledge.opponent_tile_kind("giant", None), "no_tile")


class ShadowTest(unittest.TestCase):
    def row(self, card, tile, point, units=()):
        return {"frame": 7, "outcome": "proposal", "width": W, "height": H, "units": list(units),
                "decision": {"card": card, "slot": 0, "x": point[0], "y": point[1],
                             "tile": list(farmer_tile(*tile))}}

    def test_review_never_changes_the_row(self):
        row = self.row("cannon", (1, 3), tap((1, 3)), [unit_box("hog-rider", 3.5, 16.5, True)])
        before = copy.deepcopy(row)
        out = SpatialShadow().review(row)
        self.assertEqual(row, before)
        self.assertFalse(out["decision_changed"])
        self.assertEqual(out["situation"]["threat"], "hog_rider")
        self.assertEqual(out["verdict"], "differs_from_simulated")
        self.assertFalse(out["describe"]["pulls_threat"])

    def test_coordinate_fault_is_reported_as_invalid(self):
        out = SpatialShadow().review(self.row("cannon", (8, 9), phone_point(*farmer_tile(8, 9))))
        self.assertEqual((out["verdict"], out["validation"]["layer"]), ("invalid", validation.COORDINATE))

    def test_unknown_card_falls_back_to_the_model(self):
        out = SpatialShadow().review(self.row("not-a-card", (8, 9), tap((8, 9))))
        self.assertEqual(out["verdict"], "insufficient_info")

    def test_review_is_cheap(self):
        sh = SpatialShadow()
        row = self.row("cannon", (8, 9), tap((8, 9)), [unit_box("hog-rider", 3.5, 16.5, True)])
        for _ in range(50):
            sh.review(row)
        self.assertLess(sorted(sh.timings_ms)[25], 5.0)


if __name__ == "__main__":
    unittest.main()
