"""Recognize the full-screen Lucky Chest animation on the calibrated game display."""
import numpy as np
from PIL import Image, ImageDraw
from .image_match import open_image

FRAME_SIZE = (1080, 1920)
SAMPLE_SIZE = (135, 240)
STAR_LAYOUTS = (
    ((67, 63),),
    ((59, 63), (76, 63)),
    ((51, 63), (67, 63), (84, 63)),
    ((67, 54), (51, 63), (84, 63), (67, 72)),
    ((59, 55), (76, 55), (52, 68), (68, 68), (84, 68)),
)
STAR = Image.new('L', (13, 13))
ImageDraw.Draw(STAR).polygon(
    [(6, 1), (8, 4), (11, 5), (9, 7), (10, 11), (6, 9),
     (2, 11), (3, 7), (1, 5), (4, 4)], fill=1
)
STAR_MASK = np.asarray(STAR, dtype=bool)
STAR_AREA = int(STAR_MASK.sum())


def _star_at(mask, x, y):
    # The stars bob slightly and the game can draw them on a bright glow.
    section = mask[y-9:y+10, x-9:x+10]
    windows = np.lib.stride_tricks.sliding_window_view(section, STAR_MASK.shape)
    overlap = (windows & STAR_MASK).sum(axis=(-2, -1))
    union = windows.sum(axis=(-2, -1)) + STAR_AREA - overlap
    return bool(np.any(overlap >= .60 * union))


def lucky_chest_scene(path):
    """Return 'chest' or 'reward' when the stars and background match the animation."""
    with open_image(path) as image:
        if image.size != FRAME_SIZE:
            return None
        pixels = np.asarray(image.convert('RGB').resize(SAMPLE_SIZE, Image.Resampling.BILINEAR), dtype=np.int16)

    # The animation has unobstructed sides. Menus, results and battles have
    # many high-contrast edges here even when they contain star-shaped icons.
    for side in (pixels[9:140, 3:25], pixels[9:140, 110:132]):
        if any((np.abs(np.diff(side, axis=axis)).max(axis=2) > 25).mean() > .065 for axis in (0, 1)):
            return None
    red, green, blue = pixels.transpose(2, 0, 1)
    stars = (red > 219) & (green > 196) & (blue > 108) & (red-blue >= 30) & (green-blue >= 24)
    for scene, offset in (('chest', 0), ('reward', -21)):
        if any(all(_star_at(stars, x, y+offset) for x, y in layout) for layout in STAR_LAYOUTS):
            return scene
    return None


def reward_backdrop(path):
    """The chest's plain purple backdrop with nothing at its sides: also a reveal without stars (2026-11-29, an
    Evolution Shards card stopped autoplay). Only asked once this controller has opened a chest; of 609 saved
    lobby, result and battle frames, none passes."""
    try:
        with open_image(path) as image:
            if image.size != FRAME_SIZE:
                return False
            pixels = np.asarray(image.convert('RGB').resize(SAMPLE_SIZE, Image.Resampling.BILINEAR), dtype=np.int16)
    except OSError:
        return False
    for side in (pixels[9:140, 3:25], pixels[9:140, 110:132]):
        if any((np.abs(np.diff(side, axis=axis)).max(axis=2) > 25).mean() > .065 for axis in (0, 1)):
            return False
    red, green, blue = pixels[9:230].transpose(2, 0, 1)
    return bool(((blue > red + 10) & (red > green + 20)).mean() > .5)


SIDE_BANDS = ((9, 140, 3, 25), (9, 140, 110, 132))
SAME_BACKDROP_MAX_DIFF = 14


def _side_profile(path):
    """Row-mean colours of both plain sides, or None when either side has edges (menus, battles, results)."""
    try:
        with open_image(path) as image:
            if image.size != FRAME_SIZE:
                return None
            pixels = np.asarray(image.convert('RGB').resize(SAMPLE_SIZE, Image.Resampling.BILINEAR), dtype=np.int16)
    except OSError:
        return None
    profile = []
    for top, bottom, left, right in SIDE_BANDS:
        side = pixels[top:bottom, left:right]
        if any((np.abs(np.diff(side, axis=axis)).max(axis=2) > 25).mean() > .065 for axis in (0, 1)):
            return None
        profile.append(side.mean(axis=1))
    return np.stack(profile)


def chest_backdrop(path):
    """The backdrop of a recognised chest frame, to match its starless reveal against (2026-12-03: the chest moved
    from the plain purple backdrop to a pink-to-green one, which reward_backdrop() does not know)."""
    return _side_profile(path)


def same_backdrop(path, backdrop):
    """True when this frame keeps the remembered chest's plain sides, colour for colour, row by row."""
    if backdrop is None:
        return False
    profile = _side_profile(path)
    if profile is None or profile.shape != backdrop.shape:
        return False
    return bool(np.abs(profile - backdrop).max(axis=2).mean() <= SAME_BACKDROP_MAX_DIFF
                and np.abs(profile - backdrop).max() <= 3 * SAME_BACKDROP_MAX_DIFF)
