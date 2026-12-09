"""6.9.88: the shared card reader (royale.perception.card_recognition) on labelled LDPlayer frames.

Fixtures: the bottom 260 rows of five 720x1280 LDPlayer Training Camp frames (2026-12-06), labelled by eye:
gold-framed Log / Hog Rider (CR-Bot's classifier left them unread), an Ice Golem it scored below its bar, the deal at
the start (empty slots), and a result screen with no hand. KataCR's labelled card crops (MIT) are the independent set
of tests/fixtures/royale_cards."""
import os
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from royale.perception import card_recognition as cr  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "card_reader"
CROPS = ROOT / "tests" / "fixtures" / "royale_cards"
DECK = ["hog-rider", "cannon", "musketeer", "skeletons", "ice-golem", "ice-spirit", "fireball", "log"]


def frame(name):
    img = cv2.imread(str(FIXTURES / name))
    if img is None:
        raise FileNotFoundError(FIXTURES / name)
    return img


@unittest.skipUnless(os.path.exists(cr.CardForms.__init__.__globals__["EMBEDDER"]), "card embedder not installed")
class CardReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = cr.CardReader()

    def check(self, name, hand, nxt, candidates=DECK):
        reading = self.reader.read(frame(name), candidates)
        self.assertTrue(reading.present)
        self.assertEqual(reading.cards(), hand, [(s.status, s.score, s.margin) for s in reading.slots])
        self.assertEqual(reading.next.card, nxt, reading.next)
        return reading

    def test_a_gold_framed_log_is_read_as_the_log(self):
        reading = self.check("ld_tc1_gold_log.png", ["fireball", "ice-spirit", "musketeer", "log"], "cannon")
        self.assertEqual(reading.slots[3].status, cr.READ)
        self.assertIsNone(reading.slots[3].form)          # the Log has no evolved art: no form claimed

    def test_a_gold_framed_hog_and_the_next_card(self):
        self.check("ld_run4_gold_hog.png", ["hog-rider", "ice-spirit", "musketeer", "log"], "ice-golem")

    def test_ice_golem_in_hand_and_skeletons_next(self):
        reading = self.check("ld_run4_ice_golem.png", ["ice-golem", "ice-spirit", "musketeer", "log"], "skeletons")
        self.assertIsNone(reading.slots[0].form)          # Ice Golem has no evolved art: no form claimed

    def test_the_deal_shows_empty_slots_not_cards(self):
        reading = self.reader.read(frame("ld_tc1_deal_empty.png"), DECK)
        self.assertTrue(reading.present)
        self.assertEqual([s.status for s in reading.slots], [cr.EMPTY] * 4)
        self.assertEqual(reading.next.card, "cannon")

    def test_no_hand_on_a_result_screen_reads_nothing(self):
        reading = self.reader.read(frame("ld_tc1_result_no_hand.png"), DECK)
        self.assertFalse(reading.present)
        self.assertTrue(all(s.status == cr.HAND_ABSENT and s.card is None for s in reading.slots + [reading.next]))

    def test_a_shifted_or_bigger_capture_is_read_the_same(self):
        img = frame("ld_tc1_gold_log.png")
        padded = np.vstack([img, np.zeros((50, img.shape[1], 3), np.uint8)])    # a black band under the game
        reading = self.reader.read(padded, DECK)
        self.assertNotEqual(reading.offset, 0)
        self.assertEqual(reading.cards(), ["fireball", "ice-spirit", "musketeer", "log"])
        big = cv2.resize(img, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)   # 1080 wide
        reading = self.reader.read(big, DECK)
        self.assertEqual(reading.cards(), ["fireball", "ice-spirit", "musketeer", "log"])
        self.assertEqual(reading.next.card, "cannon")

    def test_no_deck_given_reads_against_every_known_card_without_wrong_reads(self):
        reading = self.reader.read(frame("ld_run4_gold_hog.png"))
        for slot, truth in zip(reading.slots, ["hog-rider", "ice-spirit", "musketeer", "log"]):
            self.assertIn(slot.card, (truth, None))      # read right or not read, never another card
        self.assertIn(reading.next.card, ("ice-golem", None))
        self.assertGreater(len(self.reader.catalog), 100)

    def test_independent_katacr_crops_are_never_read_as_another_card(self):
        for path in sorted(CROPS.glob("katacr_*.jpg")):
            truth = path.name.split("_")[1]
            form = "evolved" if truth.endswith("-evolution") else "base"
            truth = truth.replace("-evolution", "")
            reading = self.reader.read_hand_face(cv2.imread(str(path))[:, :, ::-1], DECK)
            self.assertIn(reading.card, (truth, None), path.name)
            if reading.read and reading.form is not None:
                self.assertEqual(reading.form, form, path.name)

    def test_a_crop_with_no_pixels_is_reported_not_guessed(self):
        reading = self.reader.read_hand_face(np.zeros((2, 2, 3), np.uint8), DECK)
        self.assertEqual(reading.status, cr.BAD_CROP)
        self.assertEqual(self.reader.read_hand_face(np.zeros((72, 56, 3), np.uint8), []).status, cr.NO_CANDIDATES)


if __name__ == "__main__":
    unittest.main()
