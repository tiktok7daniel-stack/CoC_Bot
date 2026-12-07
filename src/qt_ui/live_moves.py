"""
A model's real move, drawn on the Live picture the way a player makes it: the card is pressed, a line goes to the place,
the place lights up with the card's name and tile, and when the game has taken the card it all fades.

A move is a dict made by whoever sent the touches: t (time.time() when chosen), card, card_at and target (fractions of the
screen), tile (or None), dry (worked out, not sent), confirmed (time.time() when the card left the hand, or None). Nothing
is drawn without one, and drawing waits for nothing: the touches are already on their way.

6.11: a move may carry its state (royale.crbot_play): planned (the card is selected, the target it would go to is dashed),
doing (the target was tapped), done (the game took it), cancelled (let go, crossed out) and unconfirmed (tapped, the game
never showed it). Each fades when its state ends; several can be on the picture together, each as it really is.
"""
import functools
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPen

from .theme import ui_font

PRESS, LINE, HOLD, FADE = 0.16, 0.22, 1.6, 0.45       # seconds: the press, the line's way, the longest wait, the end
CYAN, AMBER, GREEN = QColor("#22d3ee"), QColor("#ffd166"), QColor("#4ade80")   # sent; only worked out; the game took it
RED = QColor("#f87171")                                                         # let go, or never taken
PLANNED_MAX, GONE = 3.0, 0.3            # s a selection can be shown at most; s a cancelled one stays before it fades
MARK = {"planned": " …", "done": " ✓", "cancelled": " ✕", "unconfirmed": " ?"}


def title(card):
    return " ".join(x.capitalize() for x in str(card or "").replace("-", "_").split("_") if x)[:24]


def strength(move, now):
    """How visible it is now: 1 while it happens, down to 0 after the card is down."""
    age = now - move["t"]
    if age < 0:
        return 0.0
    state = move.get("state")
    if state == "planned":
        return 1.0 if age < PLANNED_MAX else 0.0
    if state in ("cancelled", "unconfirmed"):
        since = now - move.get("changed", now)
        return max(0.0, min(1.0, 1 - (since - GONE) / FADE))
    end = HOLD
    if move.get("confirmed"):
        end = min(end, max(PRESS + LINE + 0.35, move["confirmed"] - move["t"]))
    return max(0.0, min(1.0, 1 - (age - end) / FADE))


@functools.lru_cache(maxsize=64)
def radius(card):
    """How many tiles the circle is (a spell's area, a troop's or building's reach), or None: the data has none."""
    from royale.brain import cards_db
    from royale.deck_catalog import variant_key
    base = str(card or "").lower().replace("-", "_").removesuffix("_ev1").removesuffix("_hero")
    facts = next((v for k, v in cards_db().items() if variant_key(k) == variant_key(base)), None)
    if not facts:
        return None
    size = facts.get("splash") if facts.get("kind") == "spell" else facts.get("range")
    return float(size) if isinstance(size, (int, float)) and size > 0 else None


def layout(iw, ih):
    """(grid x0, y0, x1, y1; card width, height) as fractions of this screen."""
    from royale.screen_geometry import PROFILES, profile_for
    from royale.vision import constants as C
    profile = profile_for(iw, ih) or PROFILES[0]
    card = C.DISPLAY_CARD_WIDTH / C.DISPLAY_WIDTH
    return profile.grid, (card, card * C.DISPLAY_CARD_HEIGHT / C.DISPLAY_CARD_WIDTH * iw / ih)


def tile_at(point, grid):
    x0, y0, x1, y1 = grid
    return (max(0, min(17, int((point[0] - x0) / (x1 - x0) * 18))),
            max(0, min(31, int((y1 - point[1]) / (y1 - y0) * 32))))


def paint(p, move, ox, oy, w, h, iw, ih, now=None):
    now = time.time() if now is None else now
    k = strength(move, now)
    if k <= 0 or not move.get("target"):
        return False
    age = now - move["t"]
    grid, (cw, ch) = layout(iw, ih)
    tw, th = (grid[2] - grid[0]) / 18 * w, (grid[3] - grid[1]) / 32 * h
    P = lambda q: QPointF(ox + q[0] * w, oy + q[1] * h)
    state = move.get("state")
    planned = state == "planned"
    base = (RED if state == "cancelled" else AMBER if move.get("dry") or state == "unconfirmed" else
            GREEN if move.get("confirmed") else CYAN)
    if planned:
        age = PRESS + LINE                                # held where it is: nothing was tapped on the arena yet

    def color(a):
        c = QColor(base)
        c.setAlphaF(max(0.0, min(1.0, a * k)))
        return c

    def glow(draw, width=1.6):
        for extra, a in ((6, .10), (3, .20), (0, 1.0)):
            p.setPen(QPen(color(a), width + extra, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            draw()

    p.save()
    p.setBrush(Qt.NoBrush)
    target, start = P(move["target"]), P(move["card_at"]) if move.get("card_at") else None
    reached = 1.0
    if start is not None:
        press = 1 - .10 * math.sin(math.pi * min(1.0, age / PRESS))
        rect = QRectF(0, 0, cw * w * press, ch * h * press)
        rect.moveCenter(start)
        p.setBrush(color(.16))
        glow(lambda: p.drawRoundedRect(rect, 6, 6), 2)
        p.setBrush(Qt.NoBrush)
        reached = max(0.0, min(1.0, (age - PRESS * .5) / LINE))
        reached = 1 - (1 - reached) ** 3
        if reached > 0 and planned:
            p.setPen(QPen(color(.9), 2.2, Qt.DashLine, Qt.RoundCap))
            p.drawLine(start, target)
        elif reached > 0:
            end = start + (target - start) * reached
            glow(lambda: p.drawLine(start, end), 2.6)
            p.setPen(Qt.NoPen)
            p.setBrush(color(1))
            p.drawEllipse(end, 4, 4)
            p.setBrush(Qt.NoBrush)
    if reached >= .98:
        size = radius(move["card"])
        if size:
            p.setPen(QPen(color(.75), 1.6, Qt.DashLine))
            p.setBrush(color(.07))
            p.drawEllipse(target, size * tw, size * th)
        square = QRectF(0, 0, tw * 1.15, th * 1.15)
        square.moveCenter(target)
        if planned:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(color(1), 1.6, Qt.DashLine))
            p.drawRect(square)
        else:
            p.setBrush(color(.22 + .12 * math.sin(age * 9)))
            glow(lambda: p.drawRect(square))
        if state == "cancelled":
            p.setPen(QPen(color(1), 2.2))
            p.drawLine(square.topLeft(), square.bottomRight())
            p.drawLine(square.topRight(), square.bottomLeft())
        text = title(move['card']) + MARK.get(state, " ✓" if move.get("confirmed") else "")
        p.setFont(ui_font(8, QFont.DemiBold))
        wide = p.fontMetrics().horizontalAdvance(text) + 12
        box = QRectF(max(ox + 4, min(ox + w - wide - 4, target.x() - wide / 2)), square.top() - 24, wide, 18)
        back = QColor(8, 18, 26)
        back.setAlphaF(.85 * k)
        p.setPen(QPen(color(1), 1.6))
        p.setBrush(back)
        p.drawRoundedRect(box, 5, 5)
        white = QColor("#ffffff")
        white.setAlphaF(k)
        p.setPen(white)
        p.drawText(box, Qt.AlignCenter, text)
    p.restore()
    return True


def paint_all(p, moves, ox, oy, w, h, iw, ih, now=None):
    """Every move still on the picture, oldest first: what is planned and what was done can be seen together."""
    now = time.time() if now is None else now
    return sum(bool(paint(p, m, ox, oy, w, h, iw, ih, now)) for m in list(moves))


class SmoothBoxes:
    """Steady boxes: each goes with its track's own motion, a correction is taken in over a moment instead of a jump,
    and one that is gone fades instead of vanishing. Places are in fractions of the screen."""

    SETTLE, SNAP, WALK, FADE = 0.13, 0.10, 0.02, 0.18

    def __init__(self):
        self.seen, self.t = {}, None

    def step(self, boxes, now):
        """boxes: [{"id", "b": [x0, y0, x1, y1], ...}] -> the same, placed steadily, plus those fading ("fade": 0..1)."""
        dt = 0.0 if self.t is None else max(0.0, min(0.2, now - self.t))
        self.t = now
        k = 1 - math.exp(-dt / self.SETTLE)
        out, new = [], {}
        for box in boxes:
            key = box.get("id")
            if key is None:
                out.append(box)
                continue
            b, old = box["b"], self.seen.get(key)
            if old is None or max(abs(a - c) for a, c in zip(b, old["b"])) > self.SNAP:
                place, walk = list(b), [0.0] * 4
            else:
                walk = old["speed"]
                if dt:
                    step = [(a - c) / dt for a, c in zip(b, old["aim"])]
                    if max(map(abs, step)) < 0.6:         # the track's own motion; anything faster is a correction
                        walk = [0.8 * v + 0.2 * s for v, s in zip(walk, step)]
                place = [o + v * dt for o, v in zip(old["b"], walk)]
                place = [o + (a - o) * k for o, a in zip(place, b)]
            new[key] = {"b": place, "aim": list(b), "box": box, "t": now, "speed": walk}
            out.append({**box, "b": place})
        for key, old in self.seen.items():
            if key not in new and now - old["t"] < self.FADE:
                new[key] = old
                out.append({**old["box"], "b": old["b"], "fade": 1 - (now - old["t"]) / self.FADE})
        self.seen = new
        return out
