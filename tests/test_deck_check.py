"""The deck in the game is read off its Decks page on any screen shape, forms included, before a model may play."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from royale import deck_check
from royale.model_manager import HOG
from royale.training_deck import _templates

ART = ROOT / "assets/royale/cards"


def page(cards, size, top, noise=6):
    """A Decks page drawn with the shipped card pictures: frame size (w, h), first row's centre in widths."""
    w, h = size
    frame = np.random.default_rng(1).normal(100, noise, (h, w, 3)).clip(0, 255).astype(np.uint8)
    for i, card in enumerate(cards):
        art = cv2.cvtColor(cv2.imread(str(ART / f"{card.replace('-', '_')}.jpg")), cv2.COLOR_BGR2RGB)
        tw = round(.19 * w)
        tile = cv2.resize(art, (tw, round(tw * art.shape[0] / art.shape[1])), interpolation=cv2.INTER_AREA)
        x = round(deck_check.COLUMNS[i % 4] * w - tw / 2)
        y = round((top + .407 * (i // 4)) * w - tile.shape[0] * .4)
        frame[y:y + tile.shape[0], x:x + tw] = tile
    return frame


class DeckCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.folder = tempfile.TemporaryDirectory()
        cls.bank = Path(cls.folder.name) / "empty.npz"
        np.savez(cls.bank, labels=np.array([], dtype=str), images=np.empty((0, 0, 0, 3), dtype=np.uint8))
        cls.hog = ["the-log" if c == "log" else c for c in HOG]
        names = {p.stem for p in ART.glob("*.jpg")}
        cls.art = [c if c.replace("-", "_") in names else c.removeprefix("the-") for c in cls.hog]

    @classmethod
    def tearDownClass(cls):
        _templates.cache_clear(); deck_check._small.cache_clear()
        cls.folder.cleanup()

    def check(self, frame):
        return deck_check.check(frame, self.art, self.bank)

    def test_the_deck_is_read_on_emulator_and_phone_screens(self):
        for size, top in (((720, 1280), .50), ((720, 1280), .44), ((1080, 2400), .537), ((540, 960), .5)):
            with self.subTest(size=size, top=top):
                seen = self.check(page(self.art, size, top))
                self.assertEqual(len(seen), 8)

    def test_an_evolution_or_a_hero_in_the_deck_is_not_the_base_card(self):
        for form in ("cannon_ev1", "musketeer_hero", "ice_golem_hero", "skeletons_ev1"):
            if not (ART / f"{form}.jpg").is_file():
                continue
            base = form.rsplit("_", 1)[0].replace("_", "-")
            cards = [form if c == base else c for c in self.art]
            with self.subTest(form=form), self.assertRaises(ValueError):
                self.check(page(cards, (720, 1280), .5))

    def test_another_card_is_named(self):
        cards = ["knight" if c == "cannon" else c for c in self.art]
        with self.assertRaisesRegex(ValueError, "cannon.*knight"):
            self.check(page(cards, (720, 1280), .5))

    def test_a_screen_that_is_not_the_deck_is_never_a_deck(self):
        for frame in (np.full((1280, 720, 3), 90, np.uint8), page(["giant", "witch", "minions", "knight", "arrows",
                      "zap", "pekka", "balloon"], (720, 1280), .5), np.zeros((720, 1280, 3), np.uint8)):
            with self.assertRaises(deck_check.NotReadable):
                self.check(frame)

    def test_cards_the_account_lacks(self):
        have = {deck_check.variant_key(c).replace("thelog", "log"): (11, 1) for c in HOG[1:]}
        with patch("royale.deck_pick.owned", return_value=(have, [], {})):
            self.assertEqual(deck_check.missing_cards("main", HOG), [HOG[0]])
        with patch("royale.deck_pick.owned", side_effect=OSError("offline")):
            self.assertIsNone(deck_check.missing_cards("main", HOG))


if __name__ == "__main__":
    unittest.main()
