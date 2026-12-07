"""What FirstLight's interface chooses reaches CRForge as it was chosen, or is refused with a reason."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import bridge

IDS = [26000036, 26000050, 26000062, 26000004, 26000046, 26000042, 28000000, 28000008]
FORMS = [1, 1, 2, 0, 0, 0, 0, 0]


class BridgeTest(unittest.TestCase):
    def test_forms_and_tower_troop(self):
        d = bridge.deck(IDS, FORMS, 159_000_001)
        self.assertEqual([c.partition(":")[2] for c in d[:3]], ["evo", "evo", "hero"])
        self.assertEqual(d[8], "tower:cannon")
        self.assertEqual(len(bridge.deck(IDS, FORMS)), 8)

    def test_the_unknown_is_refused(self):
        for bad in ((IDS[:7] + [1], FORMS, 159_000_000), (IDS, FORMS, 5), (IDS, FORMS[:7], 159_000_000)):
            with self.assertRaises(ValueError):
                bridge.deck(*bad)
        with self.assertRaises(ValueError):
            bridge.model("C:/nothing-here.pt")

    def test_the_bottom_side_is_blue(self):
        row = {"models": [None, "a.pt"], "sides": [{"deck": IDS, "forms": [0] * 8, "tower": 159_000_000},
                                                   {"deck": IDS, "forms": FORMS, "tower": 159_000_000}]}
        with patch.object(bridge, "model", return_value=("general", None)):
            got = bridge.request(row)
        self.assertEqual((got["seat0"], got["seat1"]), ("general", "human"))
        self.assertTrue(got["deck0"][0].endswith(":evo"))
        self.assertFalse(got["deck1"][0].endswith(":evo"))

    def test_saved_and_chosen_decks(self):
        with tempfile.TemporaryDirectory() as t:
            saved = Path(t) / "custom_decks.json"
            saved.write_text(json.dumps({"decks": [{"name": "a", "deck": IDS, "forms": FORMS},
                                                   {"name": "broken", "deck": [1], "forms": [0]}]}), "utf-8")
            with patch.object(bridge, "saved_decks_file", return_value=saved), \
                    patch.object(bridge, "CHOSEN", Path(t) / "x/chosen.json"):
                self.assertEqual(list(bridge.saved_decks()), ["firstlight:a"])
                d = bridge.deck(IDS, FORMS)
                names = bridge.choose_decks(d, d)
                self.assertEqual([bridge.decks()[n] for n in names], [d, d])


if __name__ == "__main__":
    unittest.main()
