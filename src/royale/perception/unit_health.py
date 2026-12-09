"""Troop health from the screen: a troop's own bar, the level badge alone (enemy troops at full health) and, for any
troop, no bar at all: the game draws a troop's bar from its first damage on."""
import cv2
import numpy as np

BADGE_CONFIDENCE = 0.75
UNIT_CONFIDENCE = 0.75
MARGIN = 15                 # pair-score lead a badge's owner needs over any other troop
BAR_PIXELS = 0.15
HEAD = (-0.3, 0.2)          # badge centre from the box top, in box heights: where a troop's own badge sits           # bar-coloured share beside a badge that means a bar is there


def _bar_beside(frame, badge, bars):
    width = badge["x2"] - badge["x1"]
    if any(bar["team"] == badge["team"] and abs(bar["x1"] - badge["x2"]) < .6 * width
           and bar["y1"] < badge["y2"] and bar["y2"] > badge["y1"] for bar in bars):
        return True
    # A bar the detector missed still paints its fill or dark track to the right of the badge.
    top, bottom = round(badge["y1"] + (badge["y2"] - badge["y1"]) / 3), round(badge["y2"] - (badge["y2"] - badge["y1"]) / 3)
    left = round(badge["x2"]) + 3
    strip = frame[top:bottom, left:left + round(1.5 * width)].astype(int)
    if not strip.size:
        return True
    blue, green, red = strip[..., 0], strip[..., 1], strip[..., 2]
    if badge["team"] == "enemy":
        paint = ((red > 150) & (green < 90) & (blue < 110)) | ((red > 45) & (red < 120) & (green < 45) & (blue < 70))
    else:
        paint = ((blue > 170) & (red < 130)) | ((blue > 60) & (blue < 140) & (red < 45) & (green < 80))
    return float(np.mean(paint)) >= BAR_PIXELS


def full_health(frame, units, hud, measured):
    """frame: 1080x2400 BGR; units/hud: adapted boxes; measured: {track: fraction} -> {track: 1.0}."""
    from cr_bot.vision.units import pair_score

    badges = [box for box in hud if box["class_name"] == "bar-level"]
    bars = [box for box in hud if box["class_name"] == "bar"]
    found = {}
    for unit in units:
        track = unit["track_id"]
        if track is None or str(track) in measured or unit["confidence"] < UNIT_CONFIDENCE:
            continue
        # 6.9.87: a second badge near the troop (a small troop beside a Giant, LDPlayer Training Camp 2026-12-06) no
        # longer hides its own one: the closest badge, where a troop's own badge sits, clearly ahead of the next, and
        # no bar beside any of them - whichever is really its own, it shows no damage.
        near = sorted((score, i) for i, badge in enumerate(badges) if (score := pair_score(unit, badge)) is not None)
        if (not near or len(near) > 1 and near[1][0] - near[0][0] <= MARGIN
                or any(_bar_beside(frame, badges[i], bars) for _score, i in near[1:])):
            continue
        badge = badges[near[0][1]]
        height = unit["y2"] - unit["y1"]
        if (badge["confidence"] < BADGE_CONFIDENCE
                or not HEAD[0] <= (badge["center_y"] - unit["y1"]) / height <= HEAD[1]):
            continue
        scores = sorted(score for other in units if (score := pair_score(other, badge)) is not None)
        if len(scores) > 1 and scores[1] - scores[0] <= MARGIN or pair_score(unit, badge) != scores[0]:
            continue
        # The detector mislabels troops in the opposite half; a marker of the other team this close
        # means the team, and so the badge, is in doubt.
        rival = dict(unit, team="ally" if unit["team"] == "enemy" else "enemy")
        doubts = [score for marker in badges + bars if marker["team"] == rival["team"]
                  and (score := pair_score(rival, marker)) is not None]
        if doubts and min(doubts) <= scores[0] + MARGIN:
            continue
        if not _bar_beside(frame, badge, bars):
            found[str(track)] = 1.0
    return found


# 6.9.86: where a troop's own bar sits, measured on the bars CR-Bot paired on four recordings (centre from the troop's
# top -0.2..+0.1 of its height, from its centre -0.1..+0.4 of its width); every pairing checked outside that seat was
# another troop's bar (24 of 24 by eye: a Musketeer given the Cannon's bar, our Skeletons the enemy Witch's).
SEAT_ROW = (-0.3, 0.2)
SEAT_COLUMN = (-0.25, 0.45)
# Bar paint (HSV, OpenCV ranges): own fill and empty track, enemy fill (red, pink on some phones) and empty track.
BAR_COLOURS = (((95, 120, 120), (106, 255, 255)), ((106, 80, 80), (114, 160, 140)),
               ((0, 150, 150), (8, 255, 255)), ((163, 150, 150), (179, 255, 255)), ((155, 80, 55), (172, 180, 120)))
# Horizontal bar-coloured strokes above a troop. Troops CR-Bot measured as damaged on four recordings: 1,083 of 1,097
# gave at least this many; of the 14 others (checked by eye) 13 had been given another troop's bar and one bar was
# flashing white on a hit (a troop's earlier frames mark it, see FarmerTelemetry._health).
PAINT_PIXELS = 100


def seated(unit, bar):
    """Whether bar sits where unit's own bar is drawn."""
    w, h = max(1, unit["x2"] - unit["x1"]), max(1, unit["y2"] - unit["y1"])
    return (SEAT_ROW[0] <= (bar["center_y"] - unit["y1"]) / h <= SEAT_ROW[1]
            and SEAT_COLUMN[0] <= (bar["center_x"] - unit["center_x"]) / w <= SEAT_COLUMN[1])


def seated_bars(units, bars):
    """{track: bar}: a troop's one bar of its team in its seat, when that bar sits on no other troop (of any team
    label: the detector mislabels troops in the opposite half)."""
    found = {}
    for unit in units:
        if unit["track_id"] is None:
            continue
        mine = [bar for bar in bars if bar["team"] == unit["team"] and seated(unit, bar)]
        if len(mine) != 1:
            continue
        bar, = mine
        if not any(other is not unit and seated(other, bar) for other in units):
            found[str(unit["track_id"])] = bar
    return found


# Enemy bar fill (HSV): red, and the pink-red some phones draw (H 163-169). CR-Bot's reader starts the upper red
# range at H 170 and read 256 of 678 seated enemy bars on four recordings as 0 or a few columns (Witch 0.04 under a
# bar of 0.8); every one of the 54 on the check sheets was the fill this range gives, by eye.
ENEMY_FILL = (((0, 80, 80), (10, 255, 255)), ((163, 80, 80), (179, 255, 255)))


def enemy_fill(frame, bar):
    """Filled share of an enemy troop's bar: the run of fill columns from the bar's left end (0.0 if none)."""
    height, width = bar["y2"] - bar["y1"], bar["x2"] - bar["x1"]
    # The fill sits right of the badge notch and inside the frame line; read the middle third of its height.
    x1, x2 = int(bar["x1"] + .12 * width), int(bar["x1"] + .94 * width)
    y1, y2 = int(bar["y1"] + .2 * height), int(bar["y1"] + .75 * height)
    band = frame[y1:y2, x1:x2]
    band = band[band.shape[0] // 3:2 * band.shape[0] // 3]
    if not band.size:
        return 0.0
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    mask = np.zeros(hsv.shape[:2], np.uint8)
    for low, high in ENEMY_FILL:
        mask |= cv2.inRange(hsv, np.array(low), np.array(high))
    blue, green, red = (band[..., c].astype(np.int16) for c in range(3))
    mask &= (((red > green + 35) & (red > blue + 35)) * 255).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    filled = np.count_nonzero(mask, axis=0) > max(1, mask.shape[0] // 4)
    if not filled.size or not filled[0]:
        return 0.0
    gaps = np.flatnonzero(~filled)
    return (gaps[0] if gaps.size else filled.size) / filled.size


def head(unit):
    """The region above and over a troop's head where its badge and bar are drawn (1080x2400 pixels)."""
    w, h = unit["x2"] - unit["x1"], unit["y2"] - unit["y1"]
    return (int(max(0, unit["x1"] - .3 * w - 20)), int(max(0, unit["y1"] - .45 * h - 70)),
            int(min(1080, unit["x2"] + .3 * w + 20)), int(min(2400, unit["y1"] + .25 * h)))


def seat(unit):
    """The region a troop's own bar covers, around the seat of its centre (1080x2400 pixels)."""
    w, h = unit["x2"] - unit["x1"], unit["y2"] - unit["y1"]
    return (int(max(0, unit["center_x"] - .45 * w)), int(max(0, unit["y1"] + SEAT_ROW[0] * h - 12)),
            int(min(1080, unit["center_x"] + .85 * w)), int(min(2400, unit["y1"] + SEAT_ROW[1] * h + 12)))


def bar_paint(frame, unit, region=head):
    """Pixels of horizontal bar-coloured strokes (either team, fill or empty track) in region(unit)."""
    x1, y1, x2, y2 = region(unit)
    if x2 <= x1 or y2 <= y1:
        return 0
    hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    mask = np.zeros(hsv.shape[:2], np.uint8)
    for low, high in BAR_COLOURS:
        mask |= cv2.inRange(hsv, np.array(low), np.array(high))
    return int(np.count_nonzero(cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 9), np.uint8))))


def marker_over(unit, hud, names=("bar", "bar-level")):
    x1, y1, x2, y2 = head(unit)
    return any(box["class_name"] in names and x1 <= box["center_x"] <= x2 and y1 <= box["center_y"] <= y2
               for box in hud)


def unmarked(frame, unit, hud):
    """No bar or badge of any team detected over the troop's head and no bar paint there."""
    return not marker_over(unit, hud) and bar_paint(frame, unit) < PAINT_PIXELS

