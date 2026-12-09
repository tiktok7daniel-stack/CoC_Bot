"""Clash Farmer Ultimate: the card knowledge base, the meta deck set and the deck compatibility matrix."""
import json
import unittest
from pathlib import Path

from royale import card_intel, deck_library, deck_support

ROOT = Path(__file__).resolve().parents[1]


class CardKnowledge(unittest.TestCase):
    def test_every_spelling_finds_the_same_card(self):
        a = card_intel.get("dart_goblin")
        for name in ("Dart Goblin", "BlowdartGoblin", "dart-goblin", "dart_goblin:evo", 26000040, "26000040"):
            self.assertIs(card_intel.get(name), a, name)

    def test_dart_goblin_and_dark_prince_ids_are_the_games(self):
        # They were swapped in cards.json and the vision namespace before 7.0.0 (each carried the other's stats).
        self.assertEqual(card_intel.get("dart goblin")["id"], 26000040)
        self.assertEqual(card_intel.get("dark prince")["id"], 26000027)
        db = json.loads((ROOT / "assets/royale/cards.json").read_text(encoding="utf-8"))["cards"]
        self.assertEqual(db["dart_goblin"]["id"], 26000040)
        self.assertGreater(db["dart_goblin"]["range"], 5)            # Dart Goblin shoots from afar
        self.assertEqual(db["dark_prince"]["id"], 26000027)
        self.assertLess(db["dark_prince"]["range"], 2)               # Dark Prince is melee
        from royale.vision.namespaces.cards import Cards
        self.assertEqual(Cards.DART_GOBLIN.id_, 26000040)
        self.assertEqual(Cards.DARK_PRINCE.id_, 26000027)

    def test_the_newer_game_version_wins_and_both_are_kept(self):
        hut = card_intel.get("goblin hut")
        self.assertEqual(hut["cost"], 4)
        self.assertEqual(card_intel.get("barbarian hut")["cost"], 6)
        db = json.loads((ROOT / "assets/royale/cards.json").read_text(encoding="utf-8"))["cards"]
        self.assertEqual(db["goblin_hut"]["cost"], 4)
        self.assertEqual(db["barbarian_hut"]["cost"], 6)

    def test_every_conflict_says_what_was_kept_and_why(self):
        for c in card_intel.conflicts():
            self.assertIn("kept", c)
            self.assertTrue(c["why"])
            self.assertNotEqual(c["why"], "unresolved", c)

    def test_only_cards_the_game_shows_are_playable(self):
        names = {c["key"] for c in card_intel.cards()}
        self.assertEqual(len(names), card_intel.meta()["playable"])
        self.assertIn("knight", names)
        self.assertNotIn("superwitch", names)                         # event-only row
        self.assertNotIn("chardisabled1", names)

    def test_forms_and_heroes(self):
        self.assertTrue(card_intel.get("knight")["evolution"])
        self.assertTrue(card_intel.get("knight")["hero"])
        self.assertIsNone(card_intel.get("hog rider")["evolution"])

    def test_deck_library_reads_the_knowledge_base(self):
        c = deck_library.card("Void")
        self.assertEqual(c["id"], 28000023)
        self.assertEqual(c["cost"], 5)
        self.assertEqual(deck_library.picture("Void")[0].name, "void.jpg")
        self.assertEqual(card_intel.get("spirit empress")["id"], 28000025)   # had id 0 before 7.0
        self.assertEqual(card_intel.get("rune giant")["id"], 26000101)
        self.assertEqual(deck_library.picture("Tesla:evo")[1] in ("evo", ""), True)
        path, form = deck_library.picture("knight:evo")
        self.assertEqual(form, "evo")
        self.assertTrue(path.name.endswith("_ev1.jpg"))


class MetaDecks(unittest.TestCase):
    data = json.loads((ROOT / "assets/royale/decks/meta_decks.json").read_text(encoding="utf-8"))

    def test_the_set_is_whole(self):
        self.assertEqual(self.data["count"], 184)
        self.assertEqual(self.data["unique_base_decks"], 172)
        self.assertEqual(self.data["with_evolution"], 126)
        self.assertEqual(self.data["with_hero"], 95)

    def test_compositions_and_imported_ranking_fields(self):
        for d in self.data["decks"]:
            required = {"id", "cards", "card_ids", "slots", "base", "problems", "notes"}
            imported = {"win_rate", "wins", "ranking_name", "ci95_hi", "ci95_lo", "score", "losses", "rank", "games"}
            self.assertTrue(required <= set(d))
            self.assertFalse(set(d) - required - imported)
            self.assertEqual(len(d["card_ids"]), 8)

    def test_forms_follow_the_slots(self):
        for d in self.data["decks"]:
            for card, slot in zip(d["cards"], d["slots"]):
                self.assertEqual(card.endswith(":evo"), slot == 1)
                self.assertEqual(card.endswith(":hero"), slot == 2)

    def test_the_copy_link_keeps_the_game_ids_in_order(self):
        d = self.data["decks"][0]
        deck = deck_library.describe(d["cards"], source="meta", deck_id=d["id"])
        self.assertEqual(deck["card_ids"], d["card_ids"])
        self.assertIn(";".join(map(str, d["card_ids"])), deck["copy_url"])


class Compatibility(unittest.TestCase):
    def test_a_library_deck_is_not_supported_by_being_listed(self):
        level = deck_support.support(["golem", "night_witch", "baby_dragon", "lumberjack", "tornado", "zap",
                                      "barbarian_barrel", "mega_minion"])
        self.assertEqual(level["level"], deck_support.TRAIN)
        self.assertEqual(level["models"], [])

    def test_the_hog_deck_has_a_live_model(self):
        from royale.model_manager import HOG
        s = deck_support.support(HOG)
        self.assertEqual(s["level"], deck_support.FULL)
        self.assertTrue(s["models"])

    def test_forms_the_model_never_saw_are_experimental(self):
        from royale.model_manager import HOG
        s = deck_support.support(["cannon:evo"] + [c for c in HOG if c != "cannon"])
        self.assertEqual(s["level"], deck_support.EXPERIMENTAL)

    def test_an_unknown_card_is_unsupported(self):
        s = deck_support.support(["notacard", "knight", "archers", "giant", "musketeer", "fireball", "zap", "bats"])
        self.assertEqual(s["level"], deck_support.UNSUPPORTED)

    def test_evidence_is_kept_apart_from_the_level(self):
        from royale.model_manager import HOG
        self.assertTrue(deck_support.support(HOG)["evidence"].startswith("CRForge"))
        s = deck_support.support(["golem", "night_witch", "baby_dragon", "lumberjack", "tornado", "zap",
                                  "barbarian_barrel", "mega_minion"])
        self.assertEqual(s["evidence"], "not tested")


if __name__ == "__main__":
    unittest.main()
