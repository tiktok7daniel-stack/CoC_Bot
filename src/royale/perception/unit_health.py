"""Full-health troops: Clash Royale shows only the level badge until a troop takes damage."""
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
        near = [badge for badge in badges if pair_score(unit, badge) is not None]
        if len(near) != 1 or near[0]["confidence"] < BADGE_CONFIDENCE:
            continue
        badge, = near
        height = unit["y2"] - unit["y1"]
        if not HEAD[0] <= (badge["center_y"] - unit["y1"]) / height <= HEAD[1]:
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
