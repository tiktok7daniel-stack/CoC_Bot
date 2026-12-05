"""
6.9.71: read greyed (not yet affordable) hand cards for CR-Bot.

CR-Bot's released HUD classifier reads colour cards well, but the game draws an unaffordable card grey with a
clock sweep over it, and the classifier then falls under its 0.95 threshold, so the whole frame was rejected.
Here such a slot is compared with the same card as it was seen in colour earlier in the session (HUD pixels, local
contrast only, so colour and brightness do not matter). Nothing is remembered about where a card is: every
recovery is a match against the pixels of the current frame. Colour slots, empty slots, unsupported card forms
and cards not yet seen in colour stay unread. A recovered card keeps ready=False, so it cannot be proposed.
"""
from dataclasses import replace

import cv2
import numpy as np

REFERENCE_SCORE = 0.99      # classifier score a colour read needs to become a reference
REFERENCES = 3              # kept per card
MATCH_SCORE = 0.6           # recorded match: true greyed cards 0.6-1.0, empty slots and other art under 0.4
MATCH_MARGIN = 0.2          # over the second-best card
SHIFT = 8                   # pixels of search around the aligned position
ART = (slice(44, 226), slice(30, 190))      # card art of a 220x300 HUD tile, without frame and cost drop


def _structure(tile):
    grey = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY).astype(np.float32)
    delta = grey - cv2.GaussianBlur(grey, (0, 0), 6)
    spread = np.sqrt(cv2.GaussianBlur(delta * delta, (0, 0), 6)) + 4
    return np.clip(delta / spread, -3, 3)[ART]


class GreyedHand:
    def __init__(self):
        self.references = {}

    def _match(self, tile):
        probe = _structure(tile)[SHIFT:-SHIFT, SHIFT:-SHIFT]
        scores = sorted(((max(float(cv2.matchTemplate(view, probe, cv2.TM_CCOEFF_NORMED).max()) for view in views),
                          name) for name, views in self.references.items()), reverse=True)
        if not scores or scores[0][0] < MATCH_SCORE:
            return None
        if len(scores) > 1 and scores[0][0] - scores[1][0] < MATCH_MARGIN:
            return None
        return scores[0][1]

    def read(self, tiles, slots):
        """tiles: the four 220x300 BGR hand tiles; slots: the classifier's readings of them. -> readings."""
        for tile, slot in zip(tiles, slots, strict=True):
            if slot.card and slot.ready and slot.candidates and slot.candidates[0][1] >= REFERENCE_SCORE:
                views = self.references.setdefault(slot.card, [])
                if len(views) < REFERENCES:
                    views.append(_structure(tile))
        found = {i: self._match(tiles[i]) for i, slot in enumerate(slots)
                 if slot.card is None and not slot.ready and slot.status == "unknown_card"}
        names = [slot.card for slot in slots if slot.card] + [name for name in found.values() if name]
        output = list(slots)
        for i, name in found.items():
            if name and names.count(name) == 1:
                output[i] = replace(slots[i], card=name, status="recognized_greyed")
        return output


class NextPreview(GreyedHand):
    """The small next-card preview, confirmed against sure sightings of the same preview this session."""

    def read(self, tile, label, confidence, accepted):
        """label/confidence: the classifier's top answer; accepted: the name it passed, or None. -> name."""
        tile = cv2.resize(tile, (220, 300))
        if accepted:
            views = self.references.setdefault(accepted, [])
            if confidence >= REFERENCE_SCORE and len(views) < REFERENCES:
                views.append(_structure(tile))
            if not views:
                del self.references[accepted]
            return accepted
        # Both the classifier and the picture have to name the same card.
        return label if self._match(tile) == label else None
