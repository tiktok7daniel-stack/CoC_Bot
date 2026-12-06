"""6.9.83: evolved hand cards told from base ones by their art (royale.perception.card_forms)."""
import os
import unittest

import cv2
import numpy as np

from royale.perception.card_forms import CardForms

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "royale_cards")


def katacr_face(name):
    """KataCR card crops (wty-yy/Clash-Royale-Detection-Dataset, MIT): the face without the bottom of the slot."""
    img = cv2.imread(os.path.join(FIXTURES, name))
    return img[:int(.86 * img.shape[0]), 4:img.shape[1] - 4, ::-1]


def phone_frame(strip, width, height):
    bottom = cv2.resize(strip, (width, round(strip.shape[0] * width / strip.shape[1])), interpolation=cv2.INTER_CUBIC)
    frame = np.zeros((height, width, 3), np.uint8)
    frame[-bottom.shape[0]:] = bottom
    return frame


class CardFormTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.forms = CardForms()

    def test_evolved_art_is_found(self):
        self.assertTrue(self.forms.evolved_face(katacr_face("katacr_ice-spirit-evolution_02730_1.jpg"), "ice-spirit"))
        self.assertTrue(self.forms.evolved_face(katacr_face("katacr_skeletons-evolution_02790_1.jpg"), "skeletons"))

    def test_base_art_is_not_evolved(self):
        self.assertFalse(self.forms.evolved_face(katacr_face("katacr_ice-spirit_00015_1.jpg"), "ice-spirit"))
        self.assertFalse(self.forms.evolved_face(katacr_face("katacr_skeletons_00225_4.jpg"), "skeletons"))
        self.assertFalse(self.forms.evolved_face(katacr_face("katacr_cannon_00030_2.jpg"), "cannon"))

    def test_base_cannon_under_the_evolution_header_is_not_evolved(self):
        """Recorded Hog 2.6 frame: slot 4 holds a base Cannon below the purple header with empty pips."""
        strip = cv2.imread(os.path.join(FIXTURES, "hand_skeletons_ice-spirit_fireball_cannon-evo-slot_8152.png"))
        for size in ((1080, 2400), (1216, 2688)):
            with self.subTest(size=size):
                frame = phone_frame(strip, *size)
                self.assertIs(self.forms.evolved(frame, 4, "cannon"), False)
                self.assertIs(self.forms.evolved(frame, 1, "skeletons"), False)
                self.assertIs(self.forms.evolved(frame, 2, "ice-spirit"), False)

    def test_nearest_art_names_the_card_or_nothing(self):
        """6.9.85: recorded frame where our classifier gave the Ice Golem 0.82; the art match names it."""
        strip = cv2.imread(os.path.join(FIXTURES, "hand_musketeer_ice-golem_fireball_cannon_7344.png"))
        frame = np.zeros((2688, 1216, 3), np.uint8)
        frame[-strip.shape[0]:] = strip
        deck = ["hog-rider", "musketeer", "ice-golem", "skeletons", "ice-spirit", "cannon", "fireball", "log"]
        self.assertEqual([self.forms.nearest(self.forms.face(frame, slot), deck) for slot in (1, 2, 3, 4)],
                         ["musketeer", "ice-golem", "fireball", "cannon"])
        empty = frame.copy()
        empty[:] = (120, 60, 20)                                       # the empty slot's dark blue
        self.assertIsNone(self.forms.nearest(self.forms.face(empty, 2), deck))

    def test_card_without_an_evolved_art_is_unknown(self):
        self.assertIsNone(self.forms.evolved_face(katacr_face("katacr_cannon_00030_2.jpg"), "not-a-card"))


if __name__ == "__main__":
    unittest.main()
