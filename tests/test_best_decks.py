"""Best decks (meta list order + RoyaleMind results read at run time) and verified official pictures."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from royale import best_decks, display_assets


class BestDecksTest(unittest.TestCase):
    def setUp(self):
        best_decks._cache = None

    def tearDown(self):
        best_decks._cache = None

    def test_all_meta_decks_in_order(self):
        meta = json.loads(best_decks.META.read_text(encoding="utf-8"))
        out = best_decks.best_decks()
        self.assertEqual(out["total"], len(meta["decks"]))
        self.assertEqual(len(out["decks"]), 184)
        ranks = [d["rank"] for d in out["decks"]]
        self.assertEqual(ranks, sorted(ranks))
        for d in out["decks"]:
            self.assertEqual(len(d["cards"]), 8)
            self.assertTrue(d["title"])
            self.assertEqual(d["mode"], "1v1")

    def test_without_royalemind_results_are_missing_not_made_up(self):
        with mock.patch.object(best_decks, "SHOWCASE", [Path(tempfile.gettempdir()) / "no-such-showcase.json"]):
            out = best_decks.best_decks()
        self.assertIsNone(out["source"]["results"])
        self.assertTrue(all(d["tests"] is None for d in out["decks"]))
        self.assertEqual([d["rank"] for d in out["decks"]], list(range(1, 185)))

    def test_wrong_showcase_hash_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "showcase-decks.json"
            f.write_text(json.dumps({"decks": [{"rank": 1, "catalogName": "Fake", "sweep": {"winRate": 99}}]}))
            with mock.patch.object(best_decks, "SHOWCASE", [f]):
                out = best_decks.best_decks()
        self.assertNotIn("Fake", [d["title"] for d in out["decks"]])

    @unittest.skipUnless(any(p.is_file() for p in best_decks.SHOWCASE), "RoyaleMind not installed here")
    def test_royalemind_first_deck_matches_its_list(self):
        out = best_decks.best_decks()
        first = out["decks"][0]
        self.assertEqual(first["rank"], 1)
        self.assertEqual(first["title"], "Minion Giant · Fireball · Hero Knight")
        self.assertAlmostEqual(first["tests"]["winRate"], 0.693, delta=0.0006)


class OfficialPictureTest(unittest.TestCase):
    def setUp(self):
        display_assets._official = None

    def tearDown(self):
        display_assets._official = None

    def test_official_file_name(self):
        self.assertEqual(display_assets.official_file("https://x/cards/300/AbC.png"), "cards_300_AbC.png")

    def test_only_files_with_matching_hash_are_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            good, bad = b"good-png", b"bad-png"
            (tmp / "cards_300_good.png").write_bytes(good)
            (tmp / "cards_300_bad.png").write_bytes(bad)
            manifest = tmp / "official_assets.json"
            manifest.write_text(json.dumps({"cards": {
                "a": {"images": {"base": {"url": "https://x/cards/300/good.png",
                                          "sha256": hashlib.sha256(good).hexdigest()}}},
                "b": {"images": {"base": {"url": "https://x/cards/300/bad.png",
                                          "sha256": hashlib.sha256(b"other").hexdigest()}}}}}))
            with mock.patch.object(display_assets, "OFFICIAL", manifest), \
                    mock.patch.object(display_assets, "OFFICIAL_DIR", tmp):
                found = display_assets._load_official()
        self.assertIn(("a", "base"), found)
        self.assertEqual(found[("a", "base")]["file"], "official_art/cards_300_good.png")
        self.assertNotIn(("b", "base"), found)


if __name__ == "__main__":
    unittest.main()
