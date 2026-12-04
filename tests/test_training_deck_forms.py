"""Use shipped art to exercise equipped-form recognition without a game account."""
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from royale.model_manager import NATIVE, Model, analysis_command
from royale.training_deck import _templates, verify_training_deck


class DeckFormTests(unittest.TestCase):
    def test_native_requires_the_base_deck_even_when_forms_are_recognized(self):
        labels = [card.replace("-", "_") for card in NATIVE]
        art = ROOT / "assets" / "royale" / "cards"
        with TemporaryDirectory() as folder:
            fixture = Path(folder)
            (fixture / "cards").mkdir()
            bank = fixture / "empty_bank.npz"
            np.savez(bank, labels=np.array([], dtype=str), images=np.empty((0, 0, 0, 3), dtype=np.uint8))
            for label in (*labels, "knight_ev1", "knight_hero"):
                shutil.copyfile(art / f"{label}.jpg", fixture / "cards" / f"{label}.jpg")
            model = Model("native", "Native Brain", "tactical", checkpoint=bank, cards=NATIVE, mode="replay")
            with patch("royale.vision.constants.IMAGES_DIR", fixture):
                self.assertEqual(len(verify_training_deck(self.deck_image(labels, art), NATIVE, bank)), 8)
                for form, position in (("knight-ev1", 0), ("knight-hero", 1), ("knight-ev1", 2),
                                       ("knight-hero", 2)):
                    with self.subTest(form=form, position=position):
                        equipped = list(NATIVE)
                        equipped[position], equipped[1] = equipped[1], equipped[position]
                        equipped[position] = form
                        image = self.deck_image([card.replace("-", "_") for card in equipped], art)
                        self.assertEqual(verify_training_deck(image, equipped, bank)[position], form)
                        with self.assertRaisesRegex(ValueError, form):
                            verify_training_deck(image, NATIVE, bank)
                        with self.assertRaisesRegex(ValueError, "[Dd]eck"):
                            analysis_command(model, equipped, "cuda", None, None, fixture, live=True, phone_feed=True)
            _templates.cache_clear()

    @staticmethod
    def deck_image(labels, art):
        frame = np.full((1061, 480, 3), 100, dtype=np.uint8)
        for i, label in enumerate(labels):
            image = cv2.imread(str(art / f"{label}.jpg"))
            h, w = image.shape[:2]
            crop = cv2.cvtColor(image[round(h*.15):round(h*.66), round(w*.15):round(w*.85)], cv2.COLOR_BGR2RGB)
            height = round(65 * crop.shape[0] / crop.shape[1])
            tile = cv2.resize(crop, (65, height))
            x = round((.128, .377, .624, .872)[i % 4] * 480) - 33
            y = round((.243, .427)[i // 4] * 1061) - height // 2
            frame[y:y+height, x:x+65] = tile
        return frame
