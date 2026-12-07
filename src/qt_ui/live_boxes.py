"""What is painted on the Live picture over the units, and which of it the user wants to see.

Hiding a layer hides the paint only: the detector, the tracker and the models go on as they were.
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPen

from .theme import ui_font

# setting -> (its name, shown at first)
LAYERS = {"royale_show_boxes": ("ra_show_boxes", True), "royale_show_labels": ("ra_show_labels", True),
          "royale_show_actions": ("ra_show_actions", True), "royale_show_confidence": ("ra_show_confidence", False),
          "royale_show_metrics": ("ra_show_metrics", True)}
COLORS = {True: "#3fa9ff", False: "#ff4d4d", None: "#ffd166"}        # mine, the rival's, not known


def layers(app):
    return {key.removeprefix("royale_show_"): bool((app or {}).get(key, shown)) for key, (_name, shown) in LAYERS.items()}


DEFAULT = layers({})


PROPER = {"pekka": "P.E.K.K.A", "minipekka": "Mini P.E.K.K.A", "mini_pekka": "Mini P.E.K.K.A", "fire_cracker": "Firecracker",
          "xbow": "X-Bow", "x_bow": "X-Bow"}


def title(name):
    proper = PROPER.get(str(name or "").replace("-", "_"))
    if proper:
        return proper
    return " ".join(x.capitalize() for x in str(name or "").replace("-", "_").split("_") if x)[:18]


def place(size, box, taken, area):
    """Where a name goes: above its box, else further up or below it where it covers no other name. None: no room."""
    w, h = size
    x = max(area.left(), min(area.right() - w, box.center().x() - w / 2))
    for y in (box.top() - h - 1, box.top() - 2 * h - 2, box.bottom() + 1, box.top() - 3 * h - 3, box.bottom() + h + 2):
        spot = QRectF(x, y, w, h)
        if area.top() <= y and y + h <= area.bottom() and not any(spot.intersects(t) for t in taken):
            return spot
    return None


def crowds(rows):
    """rows: [(box, rect, color)] -> [(box, rect, color, how many)]: units of one kind and team side by side get one name."""
    left, out = list(rows), []
    while left:
        group = [left.pop(0)]
        box = group[0][0]
        for other in group:                               # grows while it is read: a neighbour's neighbours too
            reach = other[1].adjusted(-other[1].width() * .4, -other[1].height() * .4, other[1].width() * .4,
                                      other[1].height() * .4)
            near = [r for r in left if (r[0].get("n"), r[0].get("m")) == (box.get("n"), box.get("m"))
                    and "fade" not in r[0] and "fade" not in box and reach.intersects(r[1])]
            group += near
            left = [r for r in left if not any(r is n for n in near)]
        around = QRectF(group[0][1])
        for r in group[1:]:
            around = around.united(r[1])
        out.append((box, around, group[0][2], len(group)))
    return out


def paint(p, boxes, P, area, show):
    """boxes: [{"b": [x0, y0, x1, y1] in fractions, "n", "m", "c", "id", "l", "pred", "fade"}]; P: fraction -> point."""
    p.save()
    rows = []
    for box in boxes:
        a, b, c, d = box["b"]
        rect, color = QRectF(P(a, b), P(c, d)), QColor(COLORS[box.get("m")])
        color.setAlphaF(max(0.0, box["fade"]) if "fade" in box else 0.6 if box.get("pred") else 1.0)
        rows.append((box, rect, color))
        if show["boxes"]:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(color, 1.8))
            p.drawRect(rect)
            life = box.get("l")
            if life is not None and life < 0.999:
                bar = QRectF(rect.left(), rect.bottom() + 1, rect.width(), 2)
                p.fillRect(bar, QColor(0, 0, 0, 160))
                p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * max(0.0, life), 2), color)
    if show["labels"] or show["confidence"]:
        p.setFont(ui_font(7.5, QFont.DemiBold))
        metrics, taken = p.fontMetrics(), []
        # the surest get their place first, so a crowd keeps the names that matter
        rows.sort(key=lambda r: ("fade" in r[0], -(r[0].get("c") or 0), r[0].get("id") or 0))
        for box, rect, color, many in crowds(rows) if not show["confidence"] else [(*r, 1) for r in rows]:
            text = title(box.get("n")) + (f" x{many}" if many > 1 else "") if show["labels"] else ""
            if show["confidence"] and box.get("c") is not None:
                text = f"{text} {box['c']:.0%}".strip()
            if not text:
                continue
            spot = place((metrics.horizontalAdvance(text) + 6, metrics.height()), rect, taken, area)
            if spot is None:
                continue
            taken.append(spot)
            back = QColor(8, 12, 18)
            back.setAlphaF(0.78 * color.alphaF())
            p.setPen(Qt.NoPen)
            p.setBrush(back)
            p.drawRoundedRect(spot, 2, 2)
            white = QColor("#ffffff")
            white.setAlphaF(color.alphaF())
            p.setPen(white)
            p.drawText(spot, Qt.AlignCenter, text)
    p.restore()
