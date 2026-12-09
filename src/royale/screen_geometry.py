"""
Resolution-independent Clash Royale battle layout for CR-Bot plays (9:16 emulators and 20:9 phones).

Clash Royale fits its arena to the screen: on a 9:16 screen the height binds (the 18x32 tile grid leaves side margins),
on a tall 20:9 phone the width binds (the grid spans almost the full width and extra height goes above / below).
The hand row stays at the bottom and its x positions barely move. So one fixed set of fractions cannot serve both;
each supported aspect ratio has its own measured profile, and a screen that matches neither is refused, never guessed.

Profiles (fractions of the game viewport = the app's own rectangle inside the captured frame):
  9:16  Clash Farmer's 720x1280 battle constants (royale.vision.constants) - the Original bot's production taps on
        LDPlayer / MuMu. Checked against a real 720x1280 battle frame (assets/royale/health_frame.jpg) in the tests.
  20:9  KataCR's 1080x2400 phone constants (github.com/wty-yy/KataCR, katacr/build_dataset/constant.py:
        part2_2.22 arena crop, part3_2.22 + part3_bbox_params card table, katacr/policy/perceptron/utils.py
        xyxy_grids in the 576x896 arena image) - the taps KataCR's agent sent to a real 1080x2400 phone
        (katacr/policy/env/interact_env.py InteractEnv._act). Same arena shape as 9:16 (grid h/w 1.443 vs 1.444).
        verified=False until the user's own REDMAGIC screenshots confirm it: plays are DRY (computed + drawn, not
        sent) on an unverified profile.

Tile convention (as royale.eyes.tile_xy): x 0..17 left to right, y 0..31 from OUR side (bottom) up; centres at +0.5.
"""
from dataclasses import dataclass

ASPECT_TOLERANCE = 0.015    # relative height/width difference allowed to a profile (1080x2340 = 19.5:9 is refused)


@dataclass(frozen=True)
class Profile:
    name: str
    aspect: float           # height / width of the game viewport
    grid: tuple             # x0, y0, x1, y1 of the whole 18x32 tile grid (y0 = top = their side)
    cards: tuple            # centre of hand slots 0..3 (left to right)
    verified: bool
    source: str


def _farmer_9_16():
    from royale.vision import constants as C
    W, H = C.DISPLAY_WIDTH, C.DISPLAY_HEIGHT
    bottom = H - C.TILE_INIT_Y
    grid = (C.TILE_INIT_X / W, (bottom - 32 * C.TILE_HEIGHT) / H, (C.TILE_INIT_X + 18 * C.TILE_WIDTH) / W, bottom / H)
    cards = tuple(((C.DISPLAY_CARD_INIT_X + C.DISPLAY_CARD_WIDTH / 2 + i * C.DISPLAY_CARD_DELTA_X) / W,
                   (C.DISPLAY_CARD_Y + C.DISPLAY_CARD_HEIGHT / 2) / H) for i in range(4))
    return Profile("9:16", H / W, grid, cards, True, "Clash Farmer 720x1280 constants (Original bot taps)")


def _katacr_20_9():
    part2 = (0.020, 0.070, 0.960, 0.690)            # part2_2.22: arena crop x, y, w, h (fractions of 1080x2400)
    background, grids = (576, 896), (4, 82, 574, 884)  # arena crop size and the tile grid inside it (pixels)
    part3 = (0.000, 0.850, 1.000, 0.150)            # part3_2.22: card table
    slots = ((0.222, 0.000, 0.185, 0.745), (0.410, 0.000, 0.185, 0.745),
             (0.600, 0.000, 0.185, 0.745), (0.785, 0.000, 0.185, 0.745))   # part3_bbox_params card1..card4
    gx = lambda px: part2[0] + part2[2] * px / background[0]
    gy = lambda py: part2[1] + part2[3] * py / background[1]
    grid = (gx(grids[0]), gy(grids[1]), gx(grids[2]), gy(grids[3]))
    cards = tuple((part3[0] + part3[2] * (x + w / 2), part3[1] + part3[3] * (y + h / 2)) for x, y, w, h in slots)
    return Profile("20:9", 2400 / 1080, grid, cards, False, "KataCR 1080x2400 phone constants (real phone taps)")


PROFILES = (_farmer_9_16(), _katacr_20_9())


def profile_for(width, height):
    """The profile whose aspect matches a portrait viewport of width x height, else None."""
    if not (width > 0 and height > width):
        return None
    aspect = height / width
    best = min(PROFILES, key=lambda p: abs(aspect - p.aspect))
    return best if abs(aspect - best.aspect) / best.aspect <= ASPECT_TOLERANCE else None


class Geometry:
    """Battle layout for one captured frame (width x height pixels) whose game viewport is `viewport`
    (x0, y0, x1, y1 frame pixels; default the whole frame). Every point returned is a FRACTION OF THE FRAME."""

    def __init__(self, width, height, viewport=None):
        self.width, self.height = width, height
        x0, y0, x1, y1 = viewport or (0, 0, width, height)
        self.viewport = (x0, y0, x1, y1)
        self.profile = profile_for(x1 - x0, y1 - y0)

    @property
    def supported(self):
        return self.profile is not None

    def to_frame(self, vx, vy):
        x0, y0, x1, y1 = self.viewport
        return (x0 + vx * (x1 - x0)) / self.width, (y0 + vy * (y1 - y0)) / self.height

    def card(self, slot):
        return self.to_frame(*self.profile.cards[slot])

    def tile(self, tx, ty):
        """Centre of a tile (royale.eyes.tile_xy convention) as a frame fraction."""
        gx0, gy0, gx1, gy1 = self.profile.grid
        return self.to_frame(gx0 + (tx + 0.5) * (gx1 - gx0) / 18, gy1 - (ty + 0.5) * (gy1 - gy0) / 32)

    def arena(self):
        """x0, y0, x1, y1 of the tile grid as frame fractions."""
        gx0, gy0, gx1, gy1 = self.profile.grid
        return (*self.to_frame(gx0, gy0), *self.to_frame(gx1, gy1))

    def in_arena(self, point, margin=0.01):
        x0, y0, x1, y1 = self.arena()
        return x0 - margin <= point[0] <= x1 + margin and y0 - margin <= point[1] <= y1 + margin

    def river_y(self):
        return self.tile(0, 15.5)[1]
