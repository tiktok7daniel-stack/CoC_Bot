"""
6.9.83: tell an evolved hand card from its base form by the card's art.

A card in an evolution slot carries a purple header with the evolution pips over it before it is evolved: the pips
fill as the card cycles and the art changes only once it evolves. CR-Bot's released check (clash-ai neural.py) took
the purple header alone as "evolved", so a base Cannon in the evolution slot was refused on 255 of 613 battle frames
of a recorded Hog 2.6 match and every such frame was rejected ("hand: unsupported card form"). cr-bot's own rule
(header AND filled pips) missed all 8 real evolved cards of the KataCR card crops.

Here the card face is compared with the card's base art and its evolved art (ClashRoyaleBuildABot's
card_embedder.onnx and card_embeddings.npz, MIT; see assets/royale/NOTICE.md). Measured: KataCR card crops 8/8
evolved found, 3/77 base cards called evolved; the recorded match 1 of 1109 evolvable slots called evolved.
Cards without an evolved art in that set return None (unknown): the caller keeps its own rule for them.
"""
from __future__ import annotations

import os
import sys

import cv2
import numpy as np

_ROOT = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
MODELS = os.path.join(_ROOT, "assets", "royale", "models")
EMBEDDER = os.path.join(MODELS, "card_embedder.onnx")
EMBEDDINGS = os.path.join(MODELS, "card_embeddings.npz")
# Card faces in BuildABot's 368x652 screenshot: the next card, then the four hand cards (left, top, right, bottom).
FACES = [(27, 610, 55, 645)] + [(87 + i * 66, 546, 148 + i * 66, 622) for i in range(4)]
EMBED_CACHE = 64
NAMES = {"log": "the_log"}      # our card names -> BuildABot's


class CardForms:
    def __init__(self):
        for path in (EMBEDDER, EMBEDDINGS):
            if not os.path.exists(path):
                raise FileNotFoundError(f"card form model missing: {path}")
        self.net = cv2.dnn.readNetFromONNX(EMBEDDER)
        data = np.load(EMBEDDINGS)
        self.art = {str(name): vector for name, vector in zip(data["names"], data["vectors"])}
        self.blank = [name for name in self.art if name.startswith("blank")]

    @staticmethod
    def face(img, slot: int):
        """The card face of slot 0 (next card) or 1-4 (hand, left to right), RGB, from a BGR frame of any phone
        size: the hand bar keeps its distance from the bottom of the screen."""
        from royale.perception.frame_cache import small as reference
        small = reference(img)                        # one copy per frame, shared with the other readers
        bottom = small.shape[0]
        x0, y0, x1, y1 = FACES[slot]
        return small[bottom - (652 - y0):bottom - (652 - y1), x0:x1, ::-1]

    def _embed(self, face_rgb):
        """Unit embedding of a face. The same pixels give the same vector, so the last EMBED_CACHE faces are kept
        (keyed by their exact bytes): the hand changes a few times a second and is read ~7 times a frame."""
        key = (face_rgb.shape, np.ascontiguousarray(face_rgb).tobytes())
        cache = self.__dict__.setdefault("_embedded", {})
        hit = cache.get(key)
        if hit is not None:
            return hit
        vector = self._embed_now(face_rgb)
        if len(cache) >= EMBED_CACHE:
            cache.pop(next(iter(cache)))
        cache[key] = vector
        return vector

    def _embed_now(self, face_rgb):
        size = (56, 72)
        crop = cv2.resize(np.ascontiguousarray(face_rgb), size,
                          interpolation=cv2.INTER_AREA if face_rgb.shape[0] > size[1] else cv2.INTER_LINEAR)
        self.net.setInput(crop[None])
        vector = self.net.forward()[0]
        return vector / (np.linalg.norm(vector) + 1e-9)

    def nearest(self, face_rgb, cards) -> str | None:
        """6.9.85: which of cards (our names) the face's art is closest to, counting each card's base and evolved art
        and the empty slot's; None when the empty slot is closest. Raises when a card has no art."""
        arts, owners = [], []
        for card in cards:
            base = NAMES.get(card, card).replace("-", "_")
            if base not in self.art:
                raise KeyError(f"no card art for {card}")
            for name in (base, f"{base}_ev1"):
                if name in self.art:
                    arts.append(self.art[name]); owners.append(card)
        for name in self.blank:
            arts.append(self.art[name]); owners.append(None)
        return owners[int(np.argmax(np.stack(arts) @ self._embed(face_rgb)))]

    def evolved_face(self, face_rgb, card: str) -> bool | None:
        """True when the face is closer to the card's evolved art than to its base art; None when either art is
        unknown."""
        base = NAMES.get(card, card).replace("-", "_")
        if base not in self.art or f"{base}_ev1" not in self.art:
            return None
        vector = self._embed(face_rgb)
        return bool(vector @ self.art[f"{base}_ev1"] > vector @ self.art[base])

    def evolved(self, img, slot: int, card: str) -> bool | None:
        return self.evolved_face(self.face(img, slot), card)
