"""A troop's team, read from the colour of its own level badge or HP bar (blue: ours, red: theirs).

The unit detector mislabels troops that walk into the other half; KataCR's team label on badges is
also unreliable in crowds. The badge colour drawn by the game is the evidence used here.
"""
import cv2
import numpy as np

MARK_CONFIDENCE = 0.75
MARGIN = 15                 # pair-score lead the head marker needs over any rival marker or troop
HEAD = (-0.3, 0.2)          # marker centre from the box top, in box heights
MIN_PIXELS = 12
CONFIRM = 3                 # frames of the same clear colour before a track's team is overridden
SPELLS = {"arrows", "fireball", "zap", "log", "the-log", "graveyard", "poison", "rocket", "lightning",
          "freeze", "rage", "tornado", "earthquake", "snowball", "giant-snowball", "royal-delivery",
          "barbarian-barrel", "goblin-barrel", "clone", "mirror", "void", "goblin-curse"}
DOMINANCE = 0.2             # the minority colour may cover at most this share of the majority


def marker_colour(img, box):
    """+1 red (theirs), -1 blue (ours), 0 unclear. box in img coordinates."""
    x1, y1, x2, y2 = (round(v) for v in box)
    patch = img[max(0, y1):max(0, y2), max(0, x1):max(0, x2)]
    if not patch.size:
        return 0
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    strong = (hsv[..., 1] > 120) & (hsv[..., 2] > 120)
    red = int(np.count_nonzero(((hsv[..., 0] < 8) | (hsv[..., 0] > 170)) & strong))
    blue = int(np.count_nonzero((hsv[..., 0] > 95) & (hsv[..., 0] < 125) & strong))
    if max(red, blue) < MIN_PIXELS or min(red, blue) > DOMINANCE * max(red, blue):
        return 0
    return 1 if red > blue else -1


def _overlaps(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _score(unit, mark):
    """CR-Bot's troop/bar pairing geometry, team ignored; boxes on the 1080x2400 frame."""
    dx = abs((mark[0] + mark[2]) / 2 - (unit[0] + unit[2]) / 2)
    gap = (unit[1] + unit[3]) / 2 - (mark[1] + mark[3]) / 2
    if gap < 0 or dx > 120 or gap > 220:
        return None
    height = unit[3] - unit[1]
    if height <= 0 or not HEAD[0] <= ((mark[1] + mark[3]) / 2 - unit[1]) / height <= HEAD[1]:
        return None
    return dx + 2 * gap


class TeamMarks:
    def __init__(self):
        self.teams = {}         # track -> enemy, once CONFIRM frames agree
        self.streak = {}        # track -> (enemy, frames in a row)

    def read(self, img, units, marks, towers=()):
        """units: (track, name, enemy, img box); marks: img boxes of level badges; towers: img boxes.
        -> {track: enemy} for tracks whose confirmed badge colour disagrees with the detector."""
        h, w = img.shape[:2]
        scale = lambda b: (b[0] * 1080 / w, b[1] * 2400 / h, b[2] * 1080 / w, b[3] * 2400 / h)
        boxes = [scale(box) for _, _, _, box in units]
        # A tower's own level badge must never be lent to a troop or spell standing on it.
        marks = [mark for mark in marks if not any(_overlaps(mark, tower) for tower in towers)]
        places = [scale(mark) for mark in marks]
        for i, (track, name, _, _) in enumerate(units):
            if track is None or track < 0 or name in SPELLS:
                continue
            near = sorted((score, j) for j, place in enumerate(places)
                          if (score := _score(boxes[i], place)) is not None)
            if not near:
                continue
            best, j = near[0]
            colour = marker_colour(img, marks[j])
            if not colour:
                continue
            rivals = [marker_colour(img, marks[k]) for score, k in near[1:] if score - best <= MARGIN]
            if any(rival != colour for rival in rivals):
                continue
            if any(k != i and (score := _score(boxes[k], places[j])) is not None and score <= best + MARGIN
                   for k in range(len(units))):
                continue
            enemy = colour > 0
            previous, count = self.streak.get(track, (enemy, 0))
            count = count + 1 if previous == enemy else 1
            self.streak[track] = enemy, count
            if count >= CONFIRM:
                self.teams[track] = enemy
        return {track: self.teams[track] for track, _, enemy, _ in units
                if track in self.teams and self.teams[track] != enemy}
