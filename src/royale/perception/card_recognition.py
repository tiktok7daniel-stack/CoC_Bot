"""
6.9.88: one card reader for every model (CR-Bot, FirstLight, Everlight, future ones): the four hand cards and the
next card of a battle frame, read from the screen only, with every slot either read or explicitly not read.

    reader = CardReader()
    hand = reader.read(frame_bgr, candidates=deck_or_None)
    hand.present            the battle hand bar was found (False on menus, result screens, loading)
    hand.slots[0..3]        CardReading per hand slot, left to right
    hand.next               CardReading of the next card

A CardReading is never a guess: status is "read" (card set), "empty" (an empty slot), or one of the ABSTAIN statuses
with the reason; score and margin say how sure it was. Callers decide what an abstention means for them.

How each part is read (measured in the KB note "Card Recognition Service 6.9.88"):
  - geometry: card faces in a 368-wide screen, anchored to the bottom of the frame (any width; the hand bar keeps its
    distance from the bottom). The hand bar is FOUND, not assumed: the elixir drop at the bar's left must be magenta,
    searched over a vertical range, so a taller phone or a letterboxed capture shifts every slot with it; when it is
    not found the frame has no hand (HAND_ABSENT) and nothing is read.
  - hand cards: ClashRoyaleBuildABot's card embedder (MIT, assets/royale/NOTICE.md) compares the face with the art of
    every candidate card (base and evolved art) and with the empty slot. Read only when the best card is at least
    HAND_SIMILARITY and leads every other card and the empty slot by HAND_MARGIN. Gold / hero-slot frames do not
    matter: the art is compared, not the frame (a frame colour is not a card form).
  - next card: drawn too small for the embedder (measured: right card first, but leads of 0.04), so it is matched as
    pixels against each candidate's card art (assets/royale/cards) over a range of scales. When the hand was read,
    the next card can only be a deck card not in the hand, which the caller's candidates allow.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from royale.perception.card_forms import CardForms, NAMES, _ROOT

SCHEMA = "card-reading/1"
WIDTH, HEIGHT = 368, 652                      # the reference screen the faces are given in
HAND_FACES = [(87 + i * 66, 546, 148 + i * 66, 622) for i in range(4)]
NEXT_FACE = (27, 610, 55, 645)
NEXT_WINDOW = (23, 606, 59, 649)               # the next card plus a few pixels to search in
DROP = (76, 626, 96, 646)                      # the elixir drop left of the elixir bar
DROP_SEARCH = 40                               # reference pixels searched above / below its place
DROP_MAGENTA = 0.5                             # measured: hand bar 0.73-0.74, menus / result screens <= 0.06
HAND_SIMILARITY = 0.75                         # measured on labelled hand faces: right card >= 0.767
HAND_MARGIN = 0.35                             # measured: right card leads >= 0.406; non-cards lead <= 0.31
NEXT_SCORE = 0.75                              # measured: right card 0.88-0.92
NEXT_MARGIN = 0.2                              # measured: right card leads >= 0.37
NEXT_SHORTLIST = 8                             # pixel-matched candidates when no deck narrows them
CARDS = os.path.join(_ROOT, "assets", "royale", "cards")

READ, EMPTY = "read", "empty"
HAND_ABSENT, LOW_SCORE, LOW_MARGIN, NO_CANDIDATES, BAD_CROP = (
    "hand_absent", "low_score", "low_margin", "no_candidates", "bad_crop")


@dataclass(frozen=True)
class CardReading:
    slot: int                   # 0-3 hand, left to right; 4 the next card
    card: str | None            # our card name, set only when status is "read"
    status: str
    score: float = 0.0
    margin: float = 0.0
    form: str | None = None     # "base" / "evolved" when the card has a known evolved art and it was read; else None
    source: str = ""

    @property
    def read(self) -> bool:
        return self.status == READ


@dataclass
class HandReading:
    present: bool
    slots: list = field(default_factory=list)
    next: CardReading | None = None
    offset: int = 0             # reference pixels the hand bar sat from its usual place
    ms: float = 0.0
    schema: str = SCHEMA

    def cards(self):
        return [slot.card for slot in self.slots]


def _art_name(card: str) -> str:
    return NAMES.get(card, card).replace("-", "_")


def _magenta(region) -> float:
    r = region.astype(np.int16)
    return float(((r[..., 2] > 140) & (r[..., 0] > 140) & (r[..., 1] < 110)).mean()) if r.size else 0.0


class CardReader:
    def __init__(self, forms: CardForms | None = None, cards_dir: str = CARDS):
        self.forms = forms or CardForms()
        self.cards_dir = cards_dir
        self._art_cache, self._inners = {}, {}
        ours = {art: card for card, art in NAMES.items()}
        self.catalog = sorted({ours.get(base, base.replace("_", "-")) for base in
                               (name.replace("_ev1", "") for name in self.forms.art if not name.startswith("blank"))})

    # ------------------------------------------------------------------------------------------------ geometry
    @staticmethod
    def reference(img):
        """The frame scaled to the reference width (the height follows the frame)."""
        from royale.perception.frame_cache import small
        return small(img, WIDTH)                      # one copy per frame, shared with the other readers

    @staticmethod
    def _box(small, box, offset):
        bottom = small.shape[0]
        x0, y0, x1, y1 = box
        top, low = bottom - (HEIGHT - y0) + offset, bottom - (HEIGHT - y1) + offset
        if top < 0 or low > bottom:
            return None
        return small[top:low, x0:x1]

    def find_hand(self, small):
        """-> offset of the hand bar in reference pixels, or None when there is no battle hand on screen."""
        found = []
        for offset in range(-DROP_SEARCH, DROP_SEARCH + 1, 2):
            region = self._box(small, DROP, offset)
            if region is not None:
                found.append((_magenta(region), -abs(offset), offset))
        if not found:
            return None
        value, _, offset = max(found)
        return offset if value >= DROP_MAGENTA else None

    def _full(self, img, box, offset):
        """A box of the reference screen cut from the full-resolution frame (more pixels for the small next card)."""
        h, w = img.shape[:2]
        scale = w / WIDTH
        x0, y0, x1, y1 = box
        top = round(h - (HEIGHT - y0 - offset) * scale)
        low = round(h - (HEIGHT - y1 - offset) * scale)
        if top < 0 or low > h:
            return None
        return img[top:low, round(x0 * scale):round(x1 * scale)]

    # ------------------------------------------------------------------------------------------------ hand
    def _arts(self, candidates):
        arts, owners = [], []
        for card in candidates:
            base = _art_name(card)
            for name in (base, f"{base}_ev1"):
                if name in self.forms.art:
                    arts.append(self.forms.art[name]); owners.append((card, "evolved" if name != base else "base"))
        return arts, owners

    def read_hand_face(self, face_rgb, candidates, slot=0) -> CardReading:
        if face_rgb is None or face_rgb.size == 0 or min(face_rgb.shape[:2]) < 8:
            return CardReading(slot, None, BAD_CROP, source="art-embedding")
        arts, owners = self._arts(candidates)
        if not arts:
            return CardReading(slot, None, NO_CANDIDATES, source="art-embedding")
        vector = self.forms._embed(face_rgb)
        sims = np.stack(arts) @ vector
        blank = max(float(self.forms.art[name] @ vector) for name in self.forms.blank)
        per_card = {}
        for (card, form), sim in zip(owners, sims):
            if sim > per_card.get(card, (-2.0, None))[0]:
                per_card[card] = (float(sim), form)
        ranked = sorted(per_card.items(), key=lambda kv: -kv[1][0])
        card, (score, form) = ranked[0]
        second = ranked[1][1][0] if len(ranked) > 1 else -1.0
        if blank > score:
            margin = blank - max(score, -1.0)
            return CardReading(slot, None, EMPTY if margin >= HAND_MARGIN else LOW_MARGIN, round(blank, 4),
                               round(margin, 4), source="art-embedding")
        margin = score - max(second, blank)
        if score < HAND_SIMILARITY:
            return CardReading(slot, None, LOW_SCORE, round(score, 4), round(margin, 4), source="art-embedding")
        if margin < HAND_MARGIN:
            return CardReading(slot, None, LOW_MARGIN, round(score, 4), round(margin, 4), source="art-embedding")
        has_evolved = f"{_art_name(card)}_ev1" in self.forms.art
        return CardReading(slot, card, READ, round(score, 4), round(margin, 4), form if has_evolved else None,
                           "art-embedding")

    # ------------------------------------------------------------------------------------------------ next
    def _art(self, card):
        if card not in self._art_cache:
            path = os.path.join(self.cards_dir, _art_name(card) + ".jpg")
            art = cv2.imread(path)
            self._art_cache[card] = art
        return self._art_cache[card]

    def _template_score(self, window, art, width):
        ah, aw = art.shape[:2]
        best = -1.0
        for w in range(int(width * 0.80), int(width * 1.02) + 1, max(1, width // 28)):
            inner = self._inners.get((id(art), w))        # the arts are kept, so the same few sizes come every look
            if inner is None:
                small = cv2.resize(art, (w, max(1, round(ah * w / aw))), interpolation=cv2.INTER_AREA)
                inner = small[int(small.shape[0] * .12):int(small.shape[0] * .80),
                              int(small.shape[1] * .1):int(small.shape[1] * .9)]
                self._inners[(id(art), w)] = inner
            if inner.shape[0] >= window.shape[0] or inner.shape[1] >= window.shape[1] or inner.size == 0:
                continue
            best = max(best, float(cv2.matchTemplate(window, inner, cv2.TM_CCOEFF_NORMED).max()))
        return best

    def read_next_window(self, window_bgr, face_width, candidates, slot=4) -> CardReading:
        if window_bgr is None or window_bgr.size == 0 or min(window_bgr.shape[:2]) < 10:
            return CardReading(slot, None, BAD_CROP, source="art-template")
        scores = []
        for card in candidates:
            art = self._art(card)
            if art is not None:
                scores.append((self._template_score(window_bgr, art, face_width), card))
        if not scores:
            return CardReading(slot, None, NO_CANDIDATES, source="art-template")
        scores.sort(reverse=True)
        score, card = scores[0]
        margin = score - (scores[1][0] if len(scores) > 1 else -1.0)
        if score < NEXT_SCORE:
            return CardReading(slot, None, LOW_SCORE, round(score, 4), round(margin, 4), source="art-template")
        if margin < NEXT_MARGIN:
            return CardReading(slot, None, LOW_MARGIN, round(score, 4), round(margin, 4), source="art-template")
        return CardReading(slot, card, READ, round(score, 4), round(margin, 4), source="art-template")

    # ------------------------------------------------------------------------------------------------ frame
    def read(self, img, candidates=None, next_candidates=None) -> HandReading:
        """candidates: the cards that may be in the hand (the deck when known; None = every card the reader knows).
        next_candidates: the cards the next card may be; by default the candidates not read in the hand (the next
        card is never one of the four hand cards), or all candidates when a hand slot was not read."""
        start = time.perf_counter()
        pool = sorted(candidates) if candidates else self.catalog
        small = self.reference(img)
        offset = self.find_hand(small)
        if offset is None:
            absent = [CardReading(i, None, HAND_ABSENT) for i in range(4)]
            return HandReading(False, absent, CardReading(4, None, HAND_ABSENT), 0,
                               (time.perf_counter() - start) * 1000)
        slots = []
        for i, box in enumerate(HAND_FACES):
            face = self._box(small, box, offset)
            slots.append(self.read_hand_face(None if face is None else face[:, :, ::-1], pool, i))
        if next_candidates is None:
            held = {slot.card for slot in slots if slot.read}
            complete = all(slot.read for slot in slots)
            next_candidates = [card for card in pool if card not in held] if complete else pool
        scale = img.shape[1] / WIDTH
        window = self._full(img, NEXT_WINDOW, offset)
        next_candidates = sorted(next_candidates)
        if len(next_candidates) > NEXT_SHORTLIST:
            # Many candidates (no deck given): the embedder's order is right even at this size (measured: right card
            # first on 71/71 next cards), so only its first NEXT_SHORTLIST are matched as pixels.
            face = self._full(img, NEXT_FACE, offset)
            if face is not None and face.size:
                arts, owners = self._arts(next_candidates)
                sims = np.stack(arts) @ self.forms._embed(face[:, :, ::-1])
                order = []
                for index in np.argsort(-sims):
                    if owners[index][0] not in order:
                        order.append(owners[index][0])
                next_candidates = order[:NEXT_SHORTLIST]
        nxt = self.read_next_window(window, round((NEXT_FACE[2] - NEXT_FACE[0]) * scale), next_candidates)
        return HandReading(True, slots, nxt, offset, (time.perf_counter() - start) * 1000)
