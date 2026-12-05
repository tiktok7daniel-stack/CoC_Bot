"""6.9.71: greyed (unaffordable) hand cards are identified from the same card seen in colour earlier in the session."""
import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
try:
    import cv2
except ImportError:                      # pragma: no cover - opencv is optional on bare runners
    cv2 = None
if cv2 is not None:
    from royale.perception.hand import GreyedHand, NextPreview


@dataclass
class Slot:
    candidates: list
    card: str | None
    status: str
    ready: bool


def art(seed):
    noise = np.random.default_rng(seed).integers(0, 256, (30, 22, 3), np.uint8)
    return cv2.resize(noise, (220, 300), interpolation=cv2.INTER_CUBIC)


def greyed(tile):
    """What the HUD does to an unaffordable card: no colour, washed out, one part of the sweep darker."""
    grey = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY).astype(np.float32) * 0.5 + 110
    grey[:, :90] -= 60
    return cv2.cvtColor(np.clip(grey, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)


def seen(name, score=0.999):
    return Slot([(name, score)], name, "recognized", True)


def unread(ready=False, status="unknown_card"):
    return Slot([("knight", 0.4)], None, status, ready)


@unittest.skipIf(cv2 is None, "opencv not installed")
class GreyedHandTest(unittest.TestCase):
    def setUp(self):
        self.reader = GreyedHand()
        self.tiles = [art(1), art(2), art(3), art(4)]
        self.reader.read(self.tiles, [seen(n) for n in ("hog-rider", "musketeer", "fireball", "log")])

    def read_one(self, tile, slot):
        others = [seen("ice-golem"), seen("skeletons"), seen("cannon")]
        return self.reader.read([tile, art(7), art(8), art(9)], [slot, *others])[0]

    def test_greyed_card_is_recovered_and_stays_unplayable(self):
        out = self.read_one(greyed(self.tiles[1]), unread())
        self.assertEqual((out.card, out.status, out.ready), ("musketeer", "recognized_greyed", False))

    def test_unknown_art_and_empty_slot_stay_unread(self):
        self.assertIsNone(self.read_one(greyed(art(55)), unread()).card)
        self.assertIsNone(self.read_one(np.full((300, 220, 3), (120, 70, 20), np.uint8), unread()).card)

    def test_coloured_or_unsupported_form_slots_are_never_filled(self):
        self.assertIsNone(self.read_one(greyed(self.tiles[1]), unread(ready=True)).card)
        self.assertIsNone(self.read_one(greyed(self.tiles[1]), unread(status="unsupported_form")).card)

    def test_no_reference_before_the_card_was_seen_in_colour(self):
        fresh = GreyedHand()
        out = fresh.read([greyed(self.tiles[1])], [unread()])[0]
        self.assertIsNone(out.card)

    def test_weak_colour_reads_do_not_become_references(self):
        fresh = GreyedHand()
        fresh.read([self.tiles[1]], [seen("musketeer", 0.96)])
        self.assertIsNone(fresh.read([greyed(self.tiles[1])], [unread()])[0].card)

    def test_a_recovery_that_would_duplicate_a_card_is_dropped(self):
        out = self.reader.read([greyed(self.tiles[1]), self.tiles[1]], [unread(), seen("musketeer")])
        self.assertIsNone(out[0].card)


@unittest.skipIf(cv2 is None, "opencv not installed")
class NextPreviewTest(unittest.TestCase):
    """6.9.72: a preview the classifier names correctly but doubts is confirmed by an earlier sure sighting."""

    def setUp(self):
        self.reader = NextPreview()
        self.assertEqual(self.reader.read(art(1), "ice-spirit", 0.999, "ice-spirit"), "ice-spirit")

    def test_doubted_preview_is_confirmed_when_picture_and_classifier_agree(self):
        self.assertEqual(self.reader.read(art(1), "ice-spirit", 0.3, None), "ice-spirit")

    def test_disagreement_or_unknown_picture_stays_unread(self):
        self.assertIsNone(self.reader.read(art(1), "skeletons", 0.3, None))
        self.assertIsNone(self.reader.read(art(55), "ice-spirit", 0.3, None))

    def test_a_weak_accepted_read_is_returned_but_not_kept_as_reference(self):
        fresh = NextPreview()
        self.assertEqual(fresh.read(art(2), "cannon", 0.96, "cannon"), "cannon")
        self.assertIsNone(fresh.read(art(2), "cannon", 0.3, None))


if __name__ == "__main__":
    unittest.main()
