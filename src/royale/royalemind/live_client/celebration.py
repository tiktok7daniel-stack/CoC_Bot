"""Recognize the game's full-screen badge / reward celebration (ticket support-r69u-214, 2026-12-06).

After a match (a badge such as "Battle Wins" levels up) and after a challenge reward is collected, the game shows a
full-screen celebration: a deep-blue diamond backdrop that fills the screen edge to edge, a bright cyan glow in the
middle with the badge or reward on it, and no buttons. It closes on a tap. Autoplay did not know it, waited for the
lobby, and stopped ("The game did not return to the selected lobby").

Recognized only when all of these hold on the calibrated 1080x1920 frame:
  * both side strips are mostly the blue backdrop (tiles, outlines and glow edge; sparkles allowed),
  * a large cyan glow (its core may be white-hot) fills part of the middle, centred left-right.
Lobbies, battles, results, chest reveals (purple / pink backdrops) and the challenge pages fail at least one.
Sends no input; callers tap only after two settled frames agree (Navigator.wait_for_lobby)."""
import numpy as np
from PIL import Image
from .image_match import open_image

FRAME_SIZE = (1080, 1920)
SAMPLE_SIZE = (135, 240)
SIDE_COLUMNS = ((0, 6), (129, 135))     # the outer ~45 px of each side, in the 135-wide sample
SIDE_ROWS = (36, 204)                   # 15%-85% of the height: clear of a title above and a hint below
SIDE_BLUE_MIN = .85                     # share of each side strip that must be the blue backdrop (tiles, their
                                        # lighter outlines and its glow edge count; sparkles and menus do not). The
                                        # challenge lobby, on the same tiles, has buttons down its sides: 66-78%
GLOW_BOX = (20, 36, 115, 180)           # x0, y0, x1, y1 in the sample: where the glow sits
GLOW_MIN = .10                          # share of GLOW_BOX that must be the cyan glow (the real badge screen: .32,
                                        # still .19 dimmed to 80%; the challenge lobby: 0; lobbies and the Game Modes
                                        # picker on the same tiles: up to ~.08)
GLOW_CENTRE = (.38, .62)                # the glow's centroid, as a share of the width
TAP_POINT = ('540', '960')              # the middle of the screen, where the badge or reward is


def _sample(frame):
    if isinstance(frame, Image.Image):
        image = frame
        if image.size != FRAME_SIZE:
            return None
        return np.asarray(image.convert('RGB').resize(SAMPLE_SIZE, Image.Resampling.BILINEAR), dtype=np.int16)
    with open_image(frame) as image:
        if image.size != FRAME_SIZE:
            return None
        return np.asarray(image.convert('RGB').resize(SAMPLE_SIZE, Image.Resampling.BILINEAR), dtype=np.int16)


def _backdrop_blue(pixels):
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    return (blue >= 70) & (blue - red >= 50) & (blue - green >= 15) & (red <= 90)


def _cyan(pixels):
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    # Cyan, not sky blue: green at least about as strong as blue (the real glow is ~(50, 255, 240)).
    return (green >= 160) & (blue >= 140) & (green - red >= 100) & (green >= blue - 30)


def _white_hot(pixels):
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    return (red >= 200) & (green >= 225) & (blue >= 225)


# ---- The card / reward reveal after a challenge Collect (ticket support-r69u-221, 2026-12-06) ----
# After the first Grand Challenge Collect the game shows each reward on the same deep-blue diamond backdrop, without
# the cyan glow: the card's name and rarity on top, the card with its count in the middle, its level bar under it,
# and nothing else edge to edge. Autoplay claimed the first reward and stopped there. Lobbies and the Game Modes
# picker on the same tiles have menus, a resource bar or buttons across the top and bottom bands; the reveal has
# plain backdrop there. Only asked straight after this code's own Collect or chest tap.
REVEAL_BANDS = ((4, 36), (180, 228))     # sample rows: the top 2-15% (above the card name) and 75-95% (under the
                                         # level bar), full width
REVEAL_BAND_MIN = .75                    # share of each band that must be the backdrop (the customer's reveal: .93
                                         # and .99; of 3,246 saved lobby, result, battle and menu frames none passes,
                                         # the closest reaches .51)
REVEAL_CENTRE = (34, 48, 101, 156)       # x0, y0, x1, y1 in the sample: the middle, where the reward itself sits
REVEAL_CENTRE_MAX = .70                  # at most this share of it may be plain backdrop (the customer's reveal: .43):
                                         # an empty blue screen is not a reveal


def reward_reveal_scene(frame):
    """True when frame (a path or a PIL image) shows a reward reveal on the plain deep-blue backdrop: both side strips
    and the full-width bands above and below the reward are backdrop, and something (the reward) fills the middle.
    Never raises on a missing or unreadable frame."""
    try:
        pixels = _sample(frame)
    except (OSError, ValueError, TypeError):
        return False
    if pixels is None:
        return False
    top, bottom = SIDE_ROWS
    for left, right in SIDE_COLUMNS:
        if _backdrop_blue(pixels[top:bottom, left:right]).mean() < SIDE_BLUE_MIN:
            return False
    if not all(_backdrop_blue(pixels[y0:y1]).mean() >= REVEAL_BAND_MIN for y0, y1 in REVEAL_BANDS):
        return False
    x0, y0, x1, y1 = REVEAL_CENTRE
    return bool(_backdrop_blue(pixels[y0:y1, x0:x1]).mean() <= REVEAL_CENTRE_MAX)


def celebration_scene(frame):
    """True when frame (a path or a PIL image) shows the full-screen badge / reward celebration. Never raises on a
    missing or unreadable frame: it is just not a celebration."""
    try:
        pixels = _sample(frame)
    except (OSError, ValueError, TypeError):
        return False
    if pixels is None:
        return False
    top, bottom = SIDE_ROWS
    for left, right in SIDE_COLUMNS:
        if _backdrop_blue(pixels[top:bottom, left:right]).mean() < SIDE_BLUE_MIN:
            return False
    x0, y0, x1, y1 = GLOW_BOX
    box = pixels[y0:y1, x0:x1]
    cyan = _cyan(box)
    glow = cyan | _white_hot(box)
    if cyan.mean() < GLOW_MIN:
        return False
    xs = np.nonzero(glow)[1] + x0
    centre = float(xs.mean()) / SAMPLE_SIZE[0]
    return GLOW_CENTRE[0] <= centre <= GLOW_CENTRE[1]
