"""Phase 1 (card art and forms): the forms registry assets/royale/card_forms.json and how the app uses it.

Runs the real card_intel / deck_library / web api code on the committed data. Only the user deck file is redirected
to a temporary folder.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
REG = json.loads((ROOT / "assets/royale/card_forms.json").read_text(encoding="utf-8"))


def form(card, variant):
    from royale import card_intel
    return next((f for f in card_intel.forms(card) if f["variant"] == variant), None)


class RegistryTest(unittest.TestCase):
    def test_every_form_answers_each_question_on_its_own(self):
        for k, c in REG["cards"].items():
            for f in c["forms"]:
                self.assertIn(f["release"], ("confirmed", "unverified"), k)
                self.assertIn(f["art"], ("original", "unavailable", "capture", "missing"), k)
                self.assertIsInstance(f["vision"], bool)
                self.assertIsInstance(f["simulation"], bool)
                self.assertEqual(f["variant_id"], f"{c['id']}:{f['variant']}")
                if f["art"] == "original":
                    self.assertTrue((ROOT / f["art_file"]).is_file(), f["art_file"])

    def test_no_two_forms_share_one_original_picture(self):
        seen = {}
        for k, c in REG["cards"].items():
            for f in c["forms"]:
                if f["art"] == "original":
                    self.assertNotIn(f["art_file"], seen, f"{k} {f['variant']} reuses {seen.get(f['art_file'])}")
                    seen[f["art_file"]] = f"{k} {f['variant']}"

    def test_champions_have_no_hero_form(self):
        for k, c in REG["cards"].items():
            if c.get("rarity") == "Champion":
                self.assertNotIn("hero", [f["variant"] for f in c["forms"]], k)


class NameConfusionTest(unittest.TestCase):
    def test_minion_cards_keep_their_own_ids(self):
        from royale import card_intel
        ids = {n: card_intel.get(n)["id"] for n in ("Minion Giant", "Giant", "Minions", "Minion Horde")}
        self.assertEqual(ids, {"Minion Giant": 26000107, "Giant": 26000003, "Minions": 26000005,
                               "Minion Horde": 26000022})
        for alias in ("minion giant", "MinionGiant", "minion_giant"):
            self.assertEqual(card_intel.get(alias)["id"], 26000107, alias)

    def test_minion_giant_picture_is_its_own_capture(self):
        f = form("Minion Giant", "base")
        self.assertEqual(f["art"], "capture")
        self.assertIn("minion_giant", f["art_file"])
        self.assertNotIn("giant.", Path(f["art_file"]).name.replace("minion_giant", ""))


class FormStatesTest(unittest.TestCase):
    def test_single_form_card(self):
        from royale import card_intel
        self.assertEqual([f["variant"] for f in card_intel.forms("Minions")], ["base"])

    def test_confirmed_form_without_art_is_not_passed_off_as_the_normal_picture(self):
        from qt_ui.web import api
        f = form("Giant", "evo")
        self.assertEqual((f["release"], f["art"]), ("confirmed", "unavailable"))
        out = next(x for x in api._forms("Giant") if x["variant"] == "evo")
        from royale import display_assets
        if ("giant", "evo") in display_assets._load_official():
            # the official Evo picture, verified by hash on this PC, is the form's own picture
            self.assertEqual((out["art"], out["exact"]), ("original", True))
            self.assertIn("official_art/", out["picture"])
        else:
            self.assertEqual(out["art"], "unavailable")
            self.assertFalse(out["exact"])

    def test_unverified_form_is_kept_out_of_automatic_play(self):
        """No form is unverified in today's data; the rule is checked on a copy where Mirror Evo has only the files."""
        import copy
        from royale import card_intel
        reg = copy.deepcopy(card_intel._forms_registry())
        f = next(x for x in reg["mirror"]["forms"] if x["variant"] == "evo")
        f.update(release="unverified", why="only in the game files")
        with mock.patch.object(card_intel, "_registry", reg):
            self.assertFalse(form("Mirror", "evo")["verified"])
            deck = ["Mirror:evo", "Knight", "Archers", "Fireball", "Hog Rider", "Cannon", "The Log", "Skeletons"]
            notes = json.dumps(card_intel.check_deck(deck))
        self.assertIn("unverified", notes)
        self.assertIn("not used for automatic play", notes)

    def test_official_release_notes_confirm_forms(self):
        for card, variant in (("Mirror", "evo"), ("Archer Queen", "evo"), ("Giant", "evo")):
            f = form(card, variant)
            self.assertEqual(f["release"], "confirmed", card)
            self.assertTrue(any("official release notes" in e for e in f["evidence"]), card)
        self.assertIn("no official picture link", form("Archer Queen", "evo")["art_source"])

    def test_release_is_not_support(self):
        """A confirmed release does not make vision or models read the form."""
        for card, variant in (("Archer Queen", "evo"), ("Barbarian King", "base")):
            f = form(card, variant)
            self.assertEqual(f["release"], "confirmed")
            self.assertFalse(f["vision"], card)

    def test_barbarian_king_is_a_new_champion_with_an_inferred_id(self):
        from royale import card_intel
        c = card_intel.get("Barbarian King")
        self.assertEqual((c["id"], c["rarity"], c["cost"], c.get("id_inferred")), (26000108, "Champion", 7, True))
        self.assertEqual([f["variant"] for f in card_intel.forms("Barbarian King")], ["base"])

    def test_official_pictures_are_recorded_but_not_bundled(self):
        off = json.loads((ROOT / "assets/royale/official_assets.json").read_text(encoding="utf-8"))
        mg = off["cards"]["miniongiant"]["images"]["base"]
        self.assertEqual(mg["url"], "https://api-assets.clashroyale.com/cards/300/"
                                    "VRjL0yVLzrnoe-IBh2l2fDHDok0L-UoM9cG-X_8xbMk.png")
        self.assertEqual((mg["width"], mg["height"]), (285, 420))
        self.assertEqual(len(mg["sha256"]), 64)
        for c in off["cards"].values():
            for v, img in c["images"].items():
                self.assertRegex(img["url"], r"^https://api-assets\.clashroyale\.com/(cards|cardevolutions|cardheroes)/300/")
        display = {p.name for p in (ROOT / "assets/royale/display/cards").iterdir()}
        self.assertFalse({"miniongiant.png", "ronin.png", "giant.evo.png", "mirror.evo.png"} & display)
        self.assertIn("Fan Content Policy", form("Ronin", "base")["art_source"])

    def test_card_with_no_art_at_all(self):
        f = form("Ronin", "base")
        self.assertEqual((f["release"], f["art"]), ("confirmed", "unavailable"))


class SavedVariantTest(unittest.TestCase):
    def test_custom_deck_keeps_evo_and_hero_after_reopening(self):
        from royale import deck_library as L
        from qt_ui.web import api
        cards = ["Knight:hero", "Cannon:evo", "Archers", "Fireball", "Hog Rider", "Ice Spirit", "The Log", "Skeletons"]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(L, "STORE", Path(tmp) / "decks.json"):
            L.save_custom("Phase 1 test", cards)
            saved = L._load()["custom"]
            self.assertEqual(len(saved), 1)
            self.assertEqual(saved[0]["cards"], cards)
            pics = {p["name"]: p for p in api._deck_out({"cards": saved[0]["cards"]})["pictures"]}
        self.assertEqual(pics["Knight"]["variant"], "hero")
        self.assertEqual(pics["Cannon"]["variant"], "evo")
        self.assertEqual(pics["Archers"]["variant"], "base")
        self.assertEqual(pics["Knight"]["variant_id"], f"{pics['Knight']['id']}:hero")
        for p in pics.values():
            self.assertIn("art", p)
            self.assertIn("verified", p)


if __name__ == "__main__":
    unittest.main()
