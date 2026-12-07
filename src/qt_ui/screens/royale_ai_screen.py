"""
Live AI — the battle as the AI sees and thinks it, on the real game picture (its own screen, the user's request):

  picture   the game as it is now (twice a second), with every unit the eyes read (box, name, life bar: red theirs,
            blue ours), the moves the battle engine thought through (dots: green = better than waiting, red = worse,
            with their value), the AI model's own choices (white rings) and the move made: a gold arrow from the card
            in the hand to the tile it went on
  panel     the AI model: play now or wait (%), each card's chance; the decision and why; both elixirs; our hand,
            their hand and next card as the bot counts them; the last plays of both sides

Reads royale.live_view's files (~/.CoC_Bot/learn/royale_live_<account>.json / .jpg), 4 times a second.
"""
import json, time
from pathlib import Path
from threading import Thread

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import on_lang, tr
from ..theme import TOKENS, ui_font
from ..widgets import GlassCard, IconButton, label
from .. import icons
from ..components.royale_model_manager import RoyaleModelManager
from .base import Screen, scroll
from .. import live_moves
from ..live_moves import SmoothBoxes
from .royale_live_screen import decision_projection


def model_text(live):
    """The "playing now" panel for a model session (royale.model_live.ModelLive). Proposed, rejected, simulated
    and played actions are told apart; readings that are missing show as "—", never guessed."""
    from html import escape
    from royale.model_live import PLAYED, PROPOSED, REJECTED, SIMULATED
    ok, bad, warn, dim, crimson = TOKENS["ok"], TOKENS["bad"], TOKENS["warn"], TOKENS["dim"], TOKENS["crimson"]
    dash = "—"
    out = [f"<b style='color:{crimson}'>{tr('ml_title')}</b>",
           f"{escape(live.model)} · {escape(live.deck or dash)}",
           f"{tr('ml_device')}: <b>{escape(live.device or dash)}</b> · "
           + (f"<span style='color:{bad}'>{tr('ml_quiet')}</span>" if live.quiet
              else f"<span style='color:{ok}'>{tr('ml_connected')}</span>")]
    mode_color = {"play": ok, "dry": warn}.get(live.mode, dim)
    mode = tr("ml_mode_" + (live.mode or "watch"))
    if live.mode_note and live.mode != "play":
        mode += f" · {escape(live.mode_note)}"
    out.append(f"<span style='color:{mode_color}'>{mode}</span>")
    if live.battle is None:
        state = tr("ml_battle_unknown")
    else:
        state = tr("ml_battle_yes") if live.battle else tr("ml_battle_no")
    out.append(f"<br><b>{state}</b> · {tr('ml_timer')} <b>{live.clock_text or dash}</b> · "
               f"{tr('rl_elixir')} <b>{dash if live.elixir is None else f'{live.elixir:.1f}'}</b>")
    if live.hand:
        cards = " · ".join(escape(_nice(card) if card else "?") + (" " + icons.img_tag("check", 10, ok) if ready else "")
                           for card, ready in live.hand)
        out.append(f"{tr('rl_hand')} ({live.hand_read}/4): {cards}"
                   + (f" · {tr('rl_next')}: {escape(_nice(str(live.next_card)))}" if live.next_card else ""))
    else:
        out.append(f"{tr('rl_hand')}: {dash}")
    conf = live.confidence
    out.append(f"<small>{tr('ml_confidence')} {dash if conf is None else f'{conf * 100:.0f}%'} · "
               f"{tr('ml_latency')} {dash if live.latency_ms is None else f'{live.latency_ms:.0f} ms'} · "
               f"{live.frames} {tr('ml_frames')}</small>")
    out.append(f"<br><b style='color:{crimson}'>{tr('ra_decision')}</b>")
    if live.decision:
        target = live.decision["target"]
        where = tuple(round(v, 2) if isinstance(v, float) else v for v in target) if target else dash
        out.append(f"<b>{escape(_nice(str(live.decision['card'])))}</b> → {escape(str(where))}")
    elif live.reason:
        out.append(f"{tr('ml_waiting')}: <span style='color:{dim}'>{escape(str(live.reason))}</span>")
    else:
        out.append(tr("rl_waiting"))
    counts = live.counts
    out.append(f"<small>{tr('ml_proposed')} {counts[PROPOSED] + counts[REJECTED] + counts[SIMULATED] + counts[PLAYED]}"
               f" · {tr('ml_rejected')} {counts[REJECTED]} · {tr('ml_simulated')} {counts[SIMULATED]}"
               f" · {tr('ml_played')} {counts[PLAYED]}</small>")
    if live.rejections:
        top = ", ".join(f"{escape(str(why))} ×{n}" for why, n in live.rejections.most_common(3))
        out.append(f"<small style='color:{bad}'>{tr('ml_top_rejections')}: {top}</small>")
    if live.history:
        out.append(f"<br><b>{tr('rl_events')}</b>")
        colors = {PLAYED: ok, SIMULATED: warn, REJECTED: bad, PROPOSED: dim}
        for item in reversed(live.history):
            target = item["target"]
            where = tuple(round(v, 2) if isinstance(v, float) else v for v in target) if target else ""
            why = f" · {escape(str(item['why']))}" if item["why"] else ""
            out.append(f"<span style='color:{colors[item['kind']]}'>{tr('ml_kind_' + item['kind'])}</span> "
                       f"{escape(item['t'] or '')} {escape(_nice(str(item['card'])))} {escape(str(where))}"
                       f"<small>{why}</small>")
    if live.status and live.quiet:
        out.append(f"<br><small>{escape(live.status)}</small>")
    return "<br>".join(out)


def _nice(n):
    return " ".join(x.capitalize() for x in str(n or "").replace("-", "_").split("_") if x)[:16]


import os as _os
try:                                   # drawn by the graphics card (OpenGL) — a plain widget where there is no screen
    if _os.environ.get("QT_QPA_PLATFORM") == "offscreen": raise ImportError
    from PySide6.QtOpenGLWidgets import QOpenGLWidget as _Base
except Exception:
    _Base = QWidget


class AiPicture(_Base):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(320, 560)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.img, self.img_t, self.d = None, 0.0, {}
        self.frame_boxes, self.capture_age = None, None
        self.source_label = ""
        self.mirror, self.move = None, None   # the emulator's own picture is shown (its size); the model's last move
        self.smooth, self.mirror_note = SmoothBoxes(), ""
        self.live_t, self.seq, self.fps, self._n, self._n_t = 0.0, 0, 0.0, 0, time.monotonic()

    def _badge(self, p, ox, oy, w, h, iw, ih):
        if not self.mirror and time.monotonic() - self.live_t >= (1.5 if getattr(self, "preview", False) else 0.5):
            return
        p.setFont(ui_font(8, QFont.Bold))
        fps = 0 if self.mirror else getattr(self, "stream_fps", 0) or self.fps     # a mirror is the emulator's own
        # the live dot is painted (a filled circle), not put in the text: QPainter.drawText is plain text, so an
        # HTML <img> tag there shows as literal markup and makes the badge far too wide
        live = not getattr(self, "preview", False)
        tag = f"LIVE · {fps:.0f} fps · {iw}x{ih}" if fps >= 1 else f"LIVE · {iw}x{ih}"
        if not live:
            tag = f"{tr('ra_emulator_preview')} · {iw}x{ih}"
        if self.mirror:
            tag += " · GPU"
        elif self.source_label and self.capture_age is not None:
            tag += f" · {self.source_label} · {self.capture_age * 1000:.0f} ms"
        trk = getattr(self, "tracker", None)
        if self.frame_boxes is not None:
            seen = sum(1 for box in self.frame_boxes if not box.get("pred"))
            if self.frame_boxes:
                tag += f" · YOLO {seen}"
        elif trk is not None:
            bot_boxes = trk.visible() if self.d.get("phase") == "battle" and trk.active() else []
            if bot_boxes:
                tag += f" · YOLO {len(bot_boxes)}"
            elif trk.local_state == "ready" and time.time() - trk._local_t < 0.75:
                tag += f" · YOLO {len(trk.local_tracker.visible_rich())}"
        if self.mirror_note and not self.mirror:
            tag += " · " + tr(self.mirror_note)
        dot = 8 if live else 0
        gap = 4 if live else 0
        r = QRectF(ox + 6, oy + h * 0.78, p.fontMetrics().horizontalAdvance(tag) + 10 + dot + gap, 16)
        p.fillRect(r, QColor(0, 0, 0, 170))
        green = QColor("#4ade80")
        if live:
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(green)
            p.drawEllipse(QRectF(r.left() + 5, r.center().y() - dot / 2, dot, dot))
            p.restore()
        p.setPen(green)
        p.drawText(r.adjusted(dot + gap, 0, 0, 0), Qt.AlignCenter, tag)

    def set_frame(self, img, ts=None, preview=False, frame_boxes=None, frame_age=None):
        """A full-size picture straight from the bot's video; ts = the wall-clock time it arrived (6.9.17: the boxes
        are placed for THAT moment, so they sit on the units in the picture)."""
        self.img, self.live_t = img, time.monotonic()
        self.frame_ts = ts
        self.preview = preview
        self.frame_boxes = frame_boxes
        self.capture_age = frame_age
        self.snapshot = None
        self._n += 1
        if time.monotonic() - self._n_t >= 1.0:
            self.fps, self._n, self._n_t = self._n / (time.monotonic() - self._n_t), 0, time.monotonic()
        self.update()

    def set_mirror(self, frame_boxes=None):
        """The emulator's own picture is on the page (qt_ui.live_mirror): only what is painted on it changes."""
        self.live_t, self.frame_ts, self.preview = time.monotonic(), None, False
        self.frame_boxes, self.capture_age, self.snapshot = frame_boxes, None, None

    def clear_live(self):
        if self.img is not None:
            self.img, self.snapshot = None, None
            self.update()

    def _track(self, d):
        """Smooth tracking (5.95): each box is matched with the same unit in the last update (same name, nearest)
        and given a speed; between the bot's updates (10 a second) it keeps moving with its unit on every picture
        (up to 240 a second) instead of jumping."""
        now = time.time()
        old = getattr(self, "_boxes", [])
        new = []
        for b in d.get("boxes") or []:
            x0, y0, x1, y1 = b["b"]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            best, bd = None, 0.06
            for o in old:
                if o["n"] != b.get("n") or o["m"] != b.get("m"): continue
                dd = abs(o["cx"] - cx) + abs(o["cy"] - cy)
                if dd < bd: best, bd = o, dd
            vx = vy = 0.0
            if best is not None and now - best["t"] > 0.02:
                dt = now - best["t"]
                vx = 0.6 * (cx - best["cx"]) / dt + 0.4 * best["vx"]       # smoothed speed (screen fractions / s)
                vy = 0.6 * (cy - best["cy"]) / dt + 0.4 * best["vy"]
                if abs(vx) > 0.6 or abs(vy) > 0.6: vx = vy = 0.0             # a jump, not a walk
            new.append({"n": b.get("n"), "m": b.get("m"), "l": b.get("l", 1.0), "cx": cx, "cy": cy,
                        "w": x1 - x0, "h": y1 - y0, "vx": vx, "vy": vy, "t": now})
        self._boxes = new

    def set_data(self, d, img_path, *, allow_snapshot=True):
        if (d or {}).get("t") != self.d.get("t"): self._track(d or {})
        self.d = d or {}
        self.img_path = img_path
        if allow_snapshot:
            self.use_snapshot()
        self.update()

    def use_snapshot(self):
        if time.monotonic() - self.live_t <= (1.5 if getattr(self, "preview", False) else 0.5):
            return
        ft = float(self.d.get("frame_t") or 0)
        if self.d.get("phase") != "battle" or not ft or time.time() - ft > 8:
            if self.img is not None:
                self.img, self.img_t, self.snapshot = None, 0.0, None
                self.update()
            return
        snapshot = self.d.get("snapshot")
        if (self.img_path, ft) == getattr(self, "_snapshot_key", None) and getattr(self, "snapshot", None) is not None:
            return
        slot = (snapshot or {}).get("slot")
        path = self.img_path.with_suffix(f".{slot}.jpg") if slot in (0, 1) else self.img_path
        im = QImage(str(path))
        if not im.isNull():
            self.img, self.img_t = im, ft
            self._snapshot_key = (self.img_path, ft)
            self.snapshot = snapshot or {"boxes": [], "seen_t": ft}
            self.frame_ts = self.snapshot["seen_t"]
            self.frame_boxes = None
            self.capture_age = None
            self.update()

    @staticmethod
    def _paint_motion(p, point, track, color):
        import math
        trail = track.get("trail") or ()
        if len(trail) < 2:
            return
        origin = point(*track["origin"])
        faded = QColor(color)
        faded.setAlpha(160)
        p.setPen(QPen(faded, 1.5)); p.setBrush(Qt.NoBrush)
        p.drawEllipse(origin, 3.5, 3.5)
        p.drawPolyline(QPolygonF([point(*sample) for sample in trail]))
        vx, vy = track["vx"], track["vy"]
        start = point(track["cx"], track["cy"])
        end = point(track["cx"] + vx * 0.35, track["cy"] + vy * 0.35)
        length = math.hypot(end.x() - start.x(), end.y() - start.y())
        if length < 5:
            return
        ux, uy = (end.x() - start.x()) / length, (end.y() - start.y()) / length
        tail = end - QPointF(ux * 7, uy * 7)
        wing = QPointF(-uy * 3, ux * 3)
        p.setPen(QPen(color, 2))
        p.drawLine(start, end)
        p.setBrush(color)
        p.drawPolygon(QPolygonF([end, tail + wing, tail - wing]))

    def _paint_local_detections(self, p, P, now):
        """Draw names, team evidence and motion when the viewer is tracking its own video."""
        trk = getattr(self, "tracker", None)
        if trk is None or trk.local_state != "ready" or now - trk._local_t > 0.75:
            return
        p.setFont(ui_font(8, QFont.Bold))
        frame_time = getattr(self, "frame_ts", None) or now
        colors = {True: "#3fa9ff", False: "#ff4d4d", None: "#ffd166"}
        for item in trk.local_tracker.visible_rich(frame_time):
            x, y = item["cx"], item["cy"]
            hw, hh = item["w"] / 2, item["h"] / 2
            rect = QRectF(P(x - hw, y - hh), P(x + hw, y + hh))
            color = QColor(colors[item["m"]])
            fill = QColor(color); fill.setAlpha(35)
            p.setPen(QPen(color, 2)); p.setBrush(fill)
            p.drawRect(rect)
            self._paint_motion(p, P, item, color)
            text = f"#{item['id']} {_nice(item['n'])} {item['c']:.0%}"
            tag = QRectF(rect.left(), max(2, rect.top() - 17),
                         max(rect.width(), p.fontMetrics().horizontalAdvance(text) + 8), 16)
            p.fillRect(tag, color)
            p.setPen(QColor("#111820")); p.drawText(tag, Qt.AlignCenter, text)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)  # the sharpest scaling (done by the graphics card)
        p.fillRect(self.rect(), QColor(TOKENS["void"]))
        if self.mirror is None:
            self.paint_picture(p)

    def paint_picture(self, p):
        """The picture and all that is drawn on it; in a mirror (live_mirror.Overlay) only what is drawn on it."""
        if self.mirror is None and (self.img is None or (
                self.capture_age is not None and time.monotonic() - self.live_t + self.capture_age > .65)):
            p.setPen(QColor(TOKENS["text"])); p.setFont(ui_font(11))
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, tr("ra_none"))
            return
        iw, ih = self.mirror or (self.img.width(), self.img.height())
        sc = min(self.width() / iw, self.height() / ih)
        w, h = iw * sc, ih * sc
        ox, oy = (self.width() - w) / 2, (self.height() - h) / 2
        P = lambda x, y: QPointF(ox + x * w, oy + y * h)
        if self.mirror is None:
            p.drawImage(QRectF(ox, oy, w, h), self.img)
        self._paint_layers(p, P, ox, oy, w, h, iw, ih)
        if self.move and getattr(self, "snapshot", None) is None and not getattr(self, "preview", False):
            live_moves.paint(p, self.move, ox, oy, w, h, iw, ih)

    def _paint_layers(self, p, P, ox, oy, w, h, iw, ih):
        if self.frame_boxes is not None:
            p.setFont(ui_font(8, QFont.Bold))
            for box in self.smooth.step(self.frame_boxes, time.perf_counter()):
                a, b, c, d = box["b"]
                color = QColor({True: "#3fa9ff", False: "#ff4d4d", None: "#ffd166"}[box["m"]])
                rect = QRectF(P(a, b), P(c, d))
                if "fade" in box:
                    color.setAlphaF(max(0.0, box["fade"]))
                    pen = QPen(color, 2)
                elif box.get("pred"):                    # 6.9.58: predicted, not seen on this frame: dashed, faded
                    color.setAlpha(150)
                    pen = QPen(color, 1.5, Qt.DashLine)
                else:
                    pen = QPen(color, 2)
                p.setPen(pen)
                p.drawRect(rect)
                label = _nice(box["n"])
                if box.get("id"):
                    label = f"#{box['id']} {label}"
                p.drawText(rect.topLeft() - QPointF(0, 3), label)
            for card_at, target, dry in getattr(self, "tap_marks", ()):     # 6.9.61: CR-Bot plays (dry = not sent)
                color = QColor("#ffd166" if dry else "#4ade80")
                p.setPen(QPen(color, 2, Qt.DashLine if dry else Qt.SolidLine))
                a, b = P(*card_at), P(*target)
                p.drawLine(a, b)
                for point, radius in ((a, 9), (b, 12)):
                    p.drawEllipse(point, radius, radius)
            self._badge(p, ox, oy, w, h, iw, ih)
            return
        if getattr(self, "preview", False):
            self._badge(p, ox, oy, w, h, iw, ih)
            return
        battle = self.d.get("phase") == "battle" and time.time() - float(self.d.get("t", 0)) < 8
        if not battle:                                   # the game as it is (lobby, menus): the picture alone
            self._paint_local_detections(p, P, time.time())
            self._badge(p, ox, oy, w, h, iw, ih)
            return
        f = ui_font(8, QFont.Bold)
        p.setFont(f)
        fm = p.fontMetrics()
        snapshot = getattr(self, "snapshot", None)
        # the engine's moves: green better than waiting, red worse
        for x, y, v, _c in ([] if snapshot else self.d.get("cands_at") or []):
            col = QColor(61, 214, 140) if v > 0 else QColor(240, 85, 90)
            col.setAlpha(170)
            p.setPen(Qt.NoPen); p.setBrush(col)
            p.drawEllipse(P(x, y), 6, 6)
            p.setPen(QColor("#ffffff"))
            p.drawText(P(x, y) + QPointF(8, 4), f"{v:+.1f}")
        # the AI model's own tiles: white rings
        for c in ([] if snapshot else (self.d.get("model") or {}).get("tiles") or []):
            p.setPen(QPen(QColor(255, 255, 255, 200), 2)); p.setBrush(Qt.NoBrush)
            p.drawEllipse(P(*c["at"]), 9, 9)
        # what the eyes see
        now = time.time()
        fts = getattr(self, "frame_ts", None)
        if fts and now - fts < 1.0: now = fts            # 6.9.17: the moment of the picture shown (synced)
        tracker = getattr(self, "tracker", None)
        if snapshot is not None:
            shown = []
            for box in snapshot["boxes"]:
                x0, y0, x1, y1 = box["b"]
                shown.append(dict(box, cx=(x0 + x1) / 2, cy=(y0 + y1) / 2, w=x1 - x0, h=y1 - y0,
                                  vx=0.0, vy=0.0, t=now))
        elif tracker is not None and tracker.active():               # every unit placed for the picture's own moment + preserve HP
            raw_boxes = self.d.get("boxes") or []
            shown = tracker.visible_rich(now) if hasattr(tracker, "visible_rich") else [
                {"n": n, "m": m, "l": 1.0, "cx": x, "cy": y, "w": bw, "h": bh, "vx": 0.0, "vy": 0.0, "t": now}
                for n, m, x, y, bw, bh in tracker.visible(now)
            ]
            for b in shown:
                best_l, best_d = 1.0, 0.07
                for rb in raw_boxes:
                    if bool(rb.get("m")) != bool(b.get("m")): continue
                    rx0, ry0, rx1, ry1 = rb["b"]
                    dd = abs((rx0 + rx1) / 2 - b["cx"]) + abs((ry0 + ry1) / 2 - b["cy"])
                    if rb.get("n") == b.get("n") and dd < best_d:
                        best_d, best_l = dd, float(rb.get("l", 1.0))
                b["l"] = best_l
        else:
            shown = getattr(self, "_boxes", [])
        if snapshot is None and shown and all(b.get("id") is not None for b in shown):
            steady = self.smooth.step([dict(b, b=[b["cx"] - b["w"] / 2, b["cy"] - b["h"] / 2, b["cx"] + b["w"] / 2,
                                                  b["cy"] + b["h"] / 2]) for b in shown], time.perf_counter())
            shown = [dict(b, cx=(b["b"][0] + b["b"][2]) / 2, cy=(b["b"][1] + b["b"][3]) / 2, w=b["b"][2] - b["b"][0],
                          h=b["b"][3] - b["b"][1], t=now) for b in steady]
        for b in shown:
            k = min(0.25, now - b["t"])                  # where the unit is now (its speed since the update)
            cx, cy = b["cx"] + b["vx"] * k, b["cy"] + b["vy"] * k
            x0, y0, x1, y1 = cx - b["w"] / 2, cy - b["h"] / 2, cx + b["w"] / 2, cy + b["h"] / 2
            col = QColor("#3fa9ff") if b.get("m") else QColor("#ff4d4d")
            r = QRectF(P(x0, y0), P(x1, y1))
            fill = QColor(col); fill.setAlpha(45)
            p.setPen(QPen(col, 3)); p.setBrush(fill)  # 6.9.24: visible fill + thicker border
            p.drawRect(r)
            self._paint_motion(p, P, b, col)
            name = _nice(b.get("n"))
            if b.get("id") is not None:
                name = f"#{b['id']} {name}"
            lab = QRectF(r.left(), r.top() - 14, max(fm.horizontalAdvance(name) + 6, r.width()), 14)
            p.fillRect(lab, col)
            p.setPen(QColor("#ffffff"))
            p.drawText(lab, Qt.AlignCenter, name)
            life = float(b.get("l", 1.0))
            if not b.get("m") and life < 0.999:
                bar = QRectF(r.left(), r.bottom() + 1, r.width(), 3)
                p.fillRect(bar, QColor(0, 0, 0, 160))
                p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * max(0.0, life), 3), QColor("#ffd24d"))
        if snapshot is not None:
            p.setFont(ui_font(8, QFont.Bold))
            text = tr("ra_snapshot")
            badge = QRectF(ox + 6, oy + 6, p.fontMetrics().horizontalAdvance(text) + 12, 20)
            p.fillRect(badge, QColor(0, 0, 0, 180))
            p.setPen(QColor("#ffd166"))
            p.drawText(badge, Qt.AlignCenter, text)
            return
        if not shown:
            self._paint_local_detections(p, P, time.time())
        # 6.6: every tracked unit — its id, an arrow for where it walks (1 s ahead), and the spell's predicted impact
        import math
        for t in ([] if any(b.get("id") is not None for b in shown) else self.d.get("tracks") or []):
            col = QColor("#3fa9ff") if t.get("m") else QColor("#ff4d4d")
            a = P(t["x"], t["y"])
            p.setPen(QColor("#ffffff"))
            p.drawText(a + QPointF(-6, 14), f"#{t['id']}" + ("🔒" if t.get("lock") else ""))
            vx, vy = float(t.get("vx") or 0), float(t.get("vy") or 0)
            if abs(vx) + abs(vy) > 0.004:
                bpt = P(t["x"] + vx, t["y"] + vy)
                p.setPen(QPen(col, 2)); p.drawLine(a, bpt)
                ang = math.atan2(bpt.y() - a.y(), bpt.x() - a.x())
                p.setBrush(col)
                p.drawPolygon(QPolygonF([bpt, bpt - QPointF(7 * math.cos(ang - 0.5), 7 * math.sin(ang - 0.5)),
                                         bpt - QPointF(7 * math.cos(ang + 0.5), 7 * math.sin(ang + 0.5))]))
            if t.get("eta") is not None and not t.get("m") and t["eta"] < 6:
                p.setPen(QColor("#ffd24d")); p.drawText(a + QPointF(10, 2), f"{t['eta']:.1f}s")
        ld = self.d.get("lead")
        if ld:
            a, bpt = P(*ld["from"]), P(*ld["to"])
            pen = QPen(QColor("#ffd24d"), 2, Qt.DashLine)
            p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawLine(a, bpt)
            p.drawEllipse(bpt, 10, 10)
            p.drawLine(bpt + QPointF(-14, 0), bpt + QPointF(14, 0)); p.drawLine(bpt + QPointF(0, -14), bpt + QPointF(0, 14))
        self._badge(p, ox, oy, w, h, iw, ih)


class RoyaleAiScreen(Screen):
    key, title_key, icon_name = "royale_ai", "ra_title", "bolt"

    def __init__(self, ctx):
        super().__init__(ctx)
        # 6.9.86: the page scrolls when it needs more height than the window has. Unscrolled, a maximised laptop
        # window squeezed the picture row up over the model card, hiding Advanced (vision source, Dry run).
        body = QWidget()
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(self.root.spacing())
        self.root.addWidget(scroll(body))
        self.root = inner
        top = QHBoxLayout()
        pop = IconButton("expand", "rl_popout", kind="go", size=14)
        pop.clicked.connect(self.pop_out)
        top.addWidget(pop)
        # 6.9.64: nothing watches the game until Start. This shows the emulator picture only (no AI) on request.
        self.preview = IconButton("eye", "ra_preview", size=14, tip_key="ra_preview_tip")
        self.preview.setCheckable(True)
        top.addWidget(self.preview)
        top.addStretch(1)
        self.root.addLayout(top)
        self.model_manager = RoyaleModelManager(self.store)
        self.model_manager.native_device_ready.connect(self._native_on_emulator)
        self.root.addWidget(self.model_manager)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.pic = AiPicture()
        card = GlassCard("ra_picture", "eye", "ra_picture_sub")
        card.add(self.pic, 1)
        row.addWidget(card, 3)
        self.panel = label("", wrap=True)
        self.panel.setTextFormat(Qt.RichText)
        self.panel.setAlignment(Qt.AlignTop)
        side = GlassCard("ra_mind", "bolt", glow=True)
        side.add(self.panel, 1)
        side.setMinimumWidth(330)
        row.addWidget(side, 2)
        hold = QWidget(); hold.setLayout(row)
        self.root.addWidget(hold, 1)
        self._mtime = 0.0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(40)                         # every look of the bot (its tracker data)
        from ..live_video import LiveVideo, MuMuLiveVideo
        from ..live_tracker import LiveTracker
        self.video = LiveVideo()                    # the app's own copy of the game screen (5.91)
        self.tracker = LiveTracker(self.video)      # its own eyes + tracker on the pictures it shows (5.96)
        self.pic.tracker = self.tracker
        self.mumu_video = MuMuLiveVideo()
        self.model_manager.feed_source = self._feed
        self.mumu_tracker = LiveTracker(self.mumu_video, exact_frames=True)
        self._mumu_seq = 0
        self._showing_mumu = False
        from ..live_mirror import EmulatorWindow, Mirror
        self.emulator_window = EmulatorWindow()
        self._mirrors = {"page": Mirror(self.pic)}
        self._moves_t, self._bot_move = None, None
        self._txt = ""
        self.ftimer = QTimer(self)
        self.ftimer.setTimerType(Qt.PreciseTimer)
        self.ftimer.timeout.connect(self.frame_tick)
        self.ftimer.start(16)                        # Display at most about 60 pictures a second.
        self._seq = 0
        self._live_on = True                        # the first idle tick clears the picture once
        self._preview_only = False
        self._vision_panel_t = 0.0
        self._preview_pending = False
        self._preview_at = 0.0

    def _private_source(self):
        app = self.store.APP
        selection = app.get("royale_model_selection") or {}
        imported = isinstance(selection, dict) and selection.get("model", "original") != "original"
        # 6.9.63: LDPlayer / BlueStacks get the same private stream when an imported model plays; the Original bot
        # keeps its own view there
        return (app.get("royale_emulator") == "mumu" or app.get("royale_live_source") in {"usb", "wifi"}
                or (imported and app.get("royale_emulator") in ("ldplayer", "bluestacks")))

    def session_active(self):
        """True only while something the user started is running: a model session (analysis, auto play being
        prepared or running, Native Training Camp) or the Original bot (its look file is fresh). Idle = no video, no
        YOLO, no CPU/GPU spent on a game nobody asked to watch."""
        manager = self.model_manager
        if manager.analyzing or manager._auto_pending or getattr(self, "_native_training", None) is not None:
            return True
        if manager.autoplay is not None and manager.autoplay.running:
            return True
        seen = self.pic.d.get("t") if isinstance(self.pic.d, dict) else None
        return isinstance(seen, (int, float)) and 0 <= time.time() - seen <= 8

    def _panes(self, popped):
        return ([self.pic] if self.isVisible() else []) + ([self._pop._pic] if popped else [])

    def _mirror_tick(self, popped, wanted):
        """Puts the emulator's own picture on the page and the pop-out -> True when every visible one has it."""
        top, render = self.emulator_window.get(self.store.APP, self.store.account) if wanted else (0, 0)
        if popped and (getattr(self._mirrors.get("pop"), "picture", None) is not self._pop._pic):
            from ..live_mirror import Mirror
            if "pop" in self._mirrors:
                self._mirrors["pop"].off()
            self._mirrors["pop"] = Mirror(self._pop._pic)
        panes = self._panes(popped)
        shown = []
        for m in self._mirrors.values():
            if m.picture in panes:
                shown.append(m.show(top, render))
            else:
                m.off()
        return bool(shown) and all(shown)

    def _move(self):
        """The last move really made by whatever is playing, or None."""
        job = getattr(self, "_native_training", None)
        if job is not None:
            return job.move
        if self.model_manager.phone_feed:
            return self.model_manager.player.move
        path = self._path().with_suffix(".move.json")
        try:
            stamp = path, path.stat().st_mtime_ns
            if stamp != self._moves_t:
                self._bot_move, self._moves_t = json.loads(path.read_text(encoding="utf-8")), stamp
        except (OSError, ValueError):
            return None
        told = self.pic.d.get("move") or {}                # the bot's later looks say whether the game took the card
        return told if told.get("t") == self._bot_move["t"] else self._bot_move

    def frame_tick(self):
        training = getattr(self, "_native_training", None)
        if training is not None:
            if self.model_manager.live_context() != self.model_manager.feed_context:
                training.cancel.set()
            if self._native_thread.is_alive():
                if self.model_manager.analyzing and not self.model_manager.stopping:
                    self.model_manager.status.setText(training.status)
            else:
                self.model_manager.training_event.disconnect(training.accept)
                self.model_manager.training_cancelled.disconnect(training.cancel.set)
                self._native_training = None
                self.model_manager.stop_analysis()
                if training.result:
                    self.model_manager.info.setText(training.result)
                self.panel.setText(tr("ra_none"))
        popped = getattr(self, "_pop", None) is not None and self._pop.isVisible()
        if (self.model_manager.phone_feed and not self.model_manager.stopping
                and self.model_manager.live_context() != self.model_manager.feed_context):
            self.model_manager.stop_analysis()
        # A stopping worker still owns its feed until QProcess finishes. Do
        # not restart capture while the toolbar is returning to Royale Home.
        active = self.session_active()
        self._preview_only = not active and self.preview.isChecked()
        if not active and not self._preview_only:
            if self._live_on:                            # went idle: stop everything once, show the idle hint
                self._live_on = False
                self.pic.clear_live()
                if popped:
                    self._pop._pic.clear_live()
                self._txt = tr("ra_idle")
                self.panel.setText(self._txt)
            self.video.stop()
            self.tracker.stop()
            self.mumu_video.stop()
            self.mumu_tracker.stop()
            self._mirror_tick(popped, False)
            return
        self._live_on = True
        if ((self.model_manager.stopping and self.model_manager.analyzing)
                or (not self.isVisible() and not popped and not self.model_manager.phone_feed)):
            self.video.stop()
            self.tracker.stop()
            self.mumu_video.stop()
            self.mumu_tracker.stop()
            self._mirror_tick(popped, False)
            return
        mirrored = self._mirror_tick(popped, True)
        move = None if self._preview_only else self._move()
        for pane in self._panes(popped):
            pane.move = move
        if mirrored and self._preview_only:              # the picture alone, and it needs no stream
            for source in (self.video, self.tracker, self.mumu_video, self.mumu_tracker):
                source.stop()
            for pane in self._panes(popped):
                pane.set_mirror(())
            return
        mumu = self._private_source()
        if mumu != self._showing_mumu:
            self._showing_mumu = mumu
            self.pic.clear_live()
            if popped:
                self._pop._pic.clear_live()
        if mumu:
            self.video.stop()
            self.tracker.stop()
            self._mumu_tick(popped, mirrored)
            return
        self.mumu_video.stop()
        self.mumu_tracker.stop()
        self.video.start()
        if self.model_manager.analyzing or self._preview_only:
            self.tracker.stop()
        else:
            self.tracker.start()
        if mirrored:
            for pane in self._panes(popped):
                pane.tracker = self.tracker
                pane.set_mirror()
            self._panel_tick()
            return
        ts = None
        delay = self.tracker.sync_delay()
        if delay and self.video.buf and not self.video.hw and self.video.is_fresh():
            # 6.9.17: the picture of the moment the bot's eyes looked at (the screen runs `delay` behind, the boxes sit
            # on their units instead of chasing them)
            r = self.video.take_at(time.time() - delay, getattr(self, "_skey", None))
            if not r:
                self._use_snapshots(popped)
                return
            self._skey, img, ts = r
        else:
            r = self.video.take(self._seq)
            if not r:
                self._use_snapshots(popped)
                return
            self._seq, img = r
            ts = time.time() - max(0.0, time.monotonic() - self.video.arr_t)
        self.pic.tracker = self.tracker
        self.pic.stream_fps = self.video.fps
        if self.isVisible(): self.pic.set_frame(img, ts)
        if popped:
            self._pop._pic.tracker = self.tracker
            self._pop._pic.stream_fps = self.video.fps
            self._pop._pic.set_frame(img, ts)
        self._panel_tick()

    def _panel_tick(self):
        if self.isVisible() and time.monotonic() - self._vision_panel_t > 0.5:
            self._vision_panel_t = time.monotonic()
            txt = self.text(self.pic.d)
            if txt != self._txt:
                self._txt = txt
                self.panel.setText(txt)

    def _feed(self):
        return self.mumu_video.latest_array(), self.mumu_video.source_identity, self.mumu_video.phone_info

    def _mumu_tick(self, popped, mirrored=False):
        panes = ([self.pic] if self.isVisible() else []) + ([self._pop._pic] if popped else [])
        if self.mumu_video.start(self.store.APP, self.store.account):
            self._mumu_seq = 0
            for pane in panes:
                pane.clear_live()
        # The model worker or the bot already provides vision when active.
        if self.model_manager.phone_feed and not self.model_manager.feeds_itself:
            self.model_manager.offer_phone_frame(*self._feed())
        bot_seen = float(self.pic.d.get("seen_t") or 0)
        # 6.9.66: the app's own YOLO + tracker draws the boxes on Live during every session, also while a model
        # plays (before, a model session switched it off and relied on the model worker's boxes, which only come for
        # frames that worker accepts as battle - so the boxes vanished). Off only for the picture-only preview and
        # while the Original bot's own look is fresh.
        use_eyes = not self._preview_only and (
            self.pic.d.get("phase") != "battle" or not 0 <= time.time() - bot_seen < 1)
        phone = self.mumu_video.phone_capture
        overlays = not phone or self.store.APP.get("royale_phone_overlays", True)
        if use_eyes and overlays:
            self.mumu_tracker.start()
        else:
            self.mumu_tracker.stop()
        if self.isVisible() and time.monotonic() - self._vision_panel_t > .5:
            self._vision_panel_t = time.monotonic()
            txt = self.text(self.pic.d if not self.mumu_video.phone_capture else {})
            if txt != self._txt:
                self._txt = txt
                self.panel.setText(txt)
        marks = self.model_manager.player.recent_marks() if self.model_manager.phone_feed else ()
        marks = [m for m in marks if m[0] == m[1]]           # the menus' touches: a play is drawn by live_moves
        if mirrored:
            boxes = self.mumu_tracker.boxes_for(0, time.monotonic()) if overlays and use_eyes else ()
            for pane in panes:
                pane.tracker, pane.tap_marks = self.mumu_tracker, marks
                pane.set_mirror(boxes)
            return
        if not self.mumu_video.is_fresh():
            for pane in panes:
                pane.clear_live()
            return
        # The newest picture, always: it no longer waits for YOLO. The tracker places the boxes for its moment.
        sample = self.mumu_video.picture(self._mumu_seq, 0)
        if sample is None:
            return
        self._mumu_seq, image, age = sample
        frame_t = time.monotonic() - age            # when this frame was received (the trackers' clock)
        boxes = self.mumu_tracker.boxes_for(self._mumu_seq, frame_t) if overlays and use_eyes else ()
        for pane in panes:
            pane.tracker = self.mumu_tracker
            pane.stream_fps = self.mumu_video.fps
            info = self.mumu_video.phone_info
            transport = "USB" if info.get("transport") == "usb" else "Wi-Fi"
            if info:
                rate = self.model_manager.inference_fps if self.model_manager.phone_feed else (
                    self.mumu_tracker.local_fps if use_eyes and overlays else 0)
                pane.source_label = f"{transport} {info['model']} / {info['orientation']}"
                if rate:
                    pane.source_label += f" · AI {rate:.1f} fps"
            else:
                rate = self.model_manager.inference_fps if self.model_manager.phone_feed else self.mumu_tracker.local_fps
                pane.source_label = f"MuMu · AI {rate:.1f} fps" if rate else "MuMu"
            pane.tap_marks = marks
            pane.set_frame(image, time.time() - age, frame_boxes=boxes, frame_age=age)

    def _use_snapshots(self, popped):
        now = time.monotonic()
        account = self.store.account
        if (account and not self.video.is_fresh()
                and not self._preview_pending and now >= self._preview_at):
            self._preview_pending = True
            self._preview_at = now + 0.5
            requested_at = time.time()

            def display(data):
                self._preview_pending = False
                if (not data or account != self.store.account
                        or self._private_source() or self.video.is_fresh()):
                    return
                image = QImage.fromData(data, "PNG")
                if image.isNull():
                    return
                if self.isVisible():
                    self.pic.set_frame(image, requested_at, preview=True)
                pop = getattr(self, "_pop", None)
                if pop is not None and pop.isVisible():
                    pop._pic.set_frame(image, requested_at, preview=True)

            self.api.get(f"/api/live-preview/{account}", display, raw=True, timeout=5)
        if hasattr(self.pic, "img_path"):
            self.pic.use_snapshot()
        if popped and hasattr(self._pop._pic, "img_path"):
            self._pop._pic.use_snapshot()

    def _path(self):
        acc = self.store.account or "main"
        return Path.home() / ".CoC_Bot" / "learn" / \
            f"royale_live_{''.join(c for c in str(acc) if c.isalnum() or c in '-_') or 'main'}.json"

    def pop_out(self):
        """The live AI in its own window, kept on top beside LDPlayer."""
        if getattr(self, "_pop", None) is not None and self._pop.isVisible():
            self._pop.raise_(); self._pop.activateWindow(); return
        w = QWidget(None, Qt.Window | Qt.WindowStaysOnTopHint)
        w.setWindowTitle(tr("ra_title"))
        w.setStyleSheet(f"background: {TOKENS['void']};")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        pic = AiPicture()                            # only the game, live (the user's wish: no map, no panel)
        pic.tracker = self.tracker
        lay.addWidget(pic, 1)
        from PySide6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen().availableGeometry()
        hh = int(scr.height() * 0.92)
        w.resize(int(hh * 9 / 16), hh)                # the whole game, tall, no black bars

        def _resized(e, w=w):                        # keeps the game's shape when resized
            if w.isFullScreen() or getattr(w, "_fixing", False): return
            want = int(w.width() * 16 / 9)
            if abs(want - w.height()) > 2:
                w._fixing = True; w.resize(w.width(), want); w._fixing = False
        w.resizeEvent = _resized

        def _dbl(e, w=w):                            # double-click: full screen / back
            w.showNormal() if w.isFullScreen() else w.showFullScreen()
        pic.mouseDoubleClickEvent = _dbl
        w._pic, w._info = pic, None
        self._pop = w
        w.show()
        self.refresh(force=True)

    def on_show(self):
        self.model_manager.sync_configured_source()
        self.refresh(force=True)

    def _native_on_emulator(self, info, limit):
        """6.9.64: the emulator copy is ready - run Native Brain's Training Camp session on it."""
        try:
            if not self.start_native_training(info, limit):
                self.model_manager.auto_status.setText(self.model_manager.status.text() or tr("rm_live_unavailable"))
        except (OSError, ValueError, RuntimeError) as error:
            self.model_manager.auto_status.setText(str(error)[:200])

    def start_native_training(self, info, limit):
        from royale.model_manager import CLASH_AI
        from royale.native_training import NativeTraining

        if getattr(self, "_native_training", None) is not None:
            return False
        manager = self.model_manager
        job = NativeTraining(self.mumu_video, info, manager.deck.currentData() or (),
                             CLASH_AI / "assets/card_templates.npz", limit)
        manager.training_event.connect(job.accept)
        manager.training_cancelled.connect(job.cancel.set)
        if not manager.start_selected_live("native"):
            manager.training_event.disconnect(job.accept)
            manager.training_cancelled.disconnect(job.cancel.set)
            return False
        self._native_training = job
        self._native_thread = Thread(target=job.run, daemon=True, name="royale-native-training")
        self._native_thread.start()
        return True

    def stop_live_session(self):
        training = getattr(self, "_native_training", None)
        if training is not None:
            training.cancel.set()
        self.model_manager.stop_analysis()
        if getattr(self, "_pop", None) is not None:
            self._pop.close()
        self.video.stop()
        self.tracker.stop()
        self.mumu_video.stop()
        self.mumu_tracker.stop()
        for m in self._mirrors.values():
            m.off()

    def refresh(self, force=False):
        popped = getattr(self, "_pop", None) is not None and self._pop.isVisible()
        if not self.isVisible() and not popped and not force: return
        p = self._path()
        allow_snapshot = not self._private_source()
        try: mt = p.stat().st_mtime
        except OSError:
            self.pic.set_data({"phase": "none"}, p.with_suffix(".jpg"), allow_snapshot=allow_snapshot)
            if allow_snapshot:
                self.panel.setText(tr("ra_none"))
            return
        stamp = (p, mt)
        if stamp == self._mtime and not force: return
        try: d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError): return
        self._mtime = stamp
        if d.get("phase") == "battle" and time.time() - d.get("t", 0) > 8: d["phase"] = "stale"
        if allow_snapshot:
            self.tracker.feed(d.get("dets"), d.get("seen_t"))   # every unit the bot's eyes found, timed (5.97)
        self.pic.set_data(d, p.with_suffix(".jpg"), allow_snapshot=allow_snapshot)
        if self.isVisible() and time.monotonic() - getattr(self, "_txt_t", 0) > 0.25:
            self._txt_t = time.monotonic()
            txt = self.text(d)
            if txt != self._txt:                      # re-laying out the text held the picture up a moment
                self._txt = txt
                self.panel.setText(txt)
        if popped:
            self._pop._pic.set_data(d, p.with_suffix(".jpg"), allow_snapshot=allow_snapshot)

    def text(self, d):
        live = getattr(getattr(self, "model_manager", None), "live", None)
        if live is not None and live.active:
            return model_text(live)            # 6.9.70: a model is playing - show what it sees and does
        if d.get("phase") != "battle" or time.time() - float(d.get("t", 0)) > 8:
            trk = self.mumu_tracker if self._showing_mumu else self.tracker
            state = getattr(trk, "local_state", "waiting")
            boxes = getattr(trk, "local_boxes", [])
            out = [f"<b>{tr('ra_live_vision')}</b>"]
            if self._private_source():
                info = self.mumu_video.phone_info
                status = self.mumu_video.error or tr("ra_live_waiting")
                if not self.mumu_video.is_fresh() and info and not self.mumu_video.error:
                    status = f"{info['model']} · {tr('ra_live_waiting')}"
                from html import escape
                out.append(escape(status))
                if info.get("density"):
                    out.append(f"{info['density']} DPI")
            if state == "ready":
                names = []
                for b in boxes:
                    name = _nice(b["n"])
                    if name not in names: names.append(name)
                summary = ", ".join(names[:8]) or tr("ra_live_no_units")
                out.append(f"{len(boxes)} {tr('ra_live_detections')} · {trk.local_fps:.1f} fps · {trk.local_ms:.0f} ms")
                out.append(f"<small>{summary}</small>")
            elif state == "loading":
                out.append(tr("ra_live_loading"))
            elif state == "error":
                out.append(f"{tr('ra_live_error')}: {_nice(getattr(trk, 'local_error', ''))}")
            else:
                out.append(tr("ra_live_waiting"))
            out.append(f"<br><small>{tr('ra_live_bot_note')}</small>")
            return "<br>".join(out)
        g, r, crimson = TOKENS["ok"], TOKENS["bad"], TOKENS["crimson"]
        out = []
        t = d.get("time_s", 0)
        double_icon = icons.img_tag("bolt", 10, TOKENS["crimson"])
        out.append(f"<b>{int(t // 60)}:{int(t % 60):02d}</b>" + (f" · {double_icon}x2" if d.get("double") else "") +
                   f" · {tr('rl_elixir')} <b>{d.get('elixir')}</b> · {tr('rl_their_elixir')} <b>{d.get('their_elixir')}</b>")
        m = d.get("model") or {}
        if m:
            pl = float(m.get("play", 0))
            out.append(f"<br><b style='color:{crimson}'>{tr('ra_model')}</b><br>"
                       f"{tr('ra_play_now')}: <b style='color:{g if pl >= 0.5 else r}'>{int(pl * 100)}%</b>"
                       + (f" · {tr('ra_alone')}" if m.get("ai_only") else ""))
            for n, v in (m.get("cards") or {}).items():
                bar = "█" * max(1, int(v * 20))
                out.append(f"<span style='font-family:monospace'>{_nice(n):<14}</span> "
                           f"<span style='color:{crimson}'>{bar}</span> {int(v * 100)}%")
        dec = d.get("decision")
        out.append(f"<br><b style='color:{crimson}'>{tr('ra_decision')}</b>")
        play_icon = icons.img_tag("play", 12, TOKENS["crimson"])
        out.append(f"{play_icon} <b>{_nice(dec['card'])}</b> → {tuple(dec['tile'])}<br><small>{dec.get('why', '')}</small>"
                   if dec else tr("rl_waiting"))
        th = d.get("think") or {}
        summary = decision_projection(dec, th)
        if summary:
            out.append(f"<small>{summary}</small>")
        age = (d.get("vision") or {}).get("decision_age_ms")
        if age is not None:
            out.append(f"<small>{tr('rl_decision_age')} {age} ms</small>")
        if th.get("tried"):
            out.append(f"<small>{tr('rl_thought')}: {th.get('tried')} · {th.get('ms')} ms</small>")
        hand = d.get("hand") or []
        if hand:
            ready_dot = icons.img_tag("dot", 10, TOKENS["crimson"])
            idle_dot = icons.img_tag("dot", 10, TOKENS["dim"])
            lightning = icons.img_tag("bolt", 10, TOKENS["crimson"])
            crown = icons.img_tag("crown", 10, TOKENS["crimson"])
            out.append(f"<br><b>{tr('rl_hand')}</b><br>" + " · ".join(
                (f"{ready_dot} " if h.get("ready") else f"{idle_dot} ") + _nice(h.get("card")) + (f" {lightning}" if h.get("evo") else "") +
                (f" {crown}" if h.get("hero") else "") for h in hand) + (f"<br>{tr('rl_next')}: {_nice(d.get('next'))}"
                                                                    if d.get("next") else ""))
        if d.get("their_hand"):
            out.append(f"<br><b>{tr('rl_their_hand')}</b>: " + ", ".join(_nice(c) for c in d["their_hand"]))
        ev = (d.get("events") or [])[-6:]
        if ev:
            out.append(f"<br><b>{tr('rl_events')}</b>")
            for e in reversed(ev):
                col = "#3fa9ff" if e.get("who") == "us" else r
                out.append(f"<span style='color:{col}'>{tr('rl_us') if e.get('who') == 'us' else tr('rl_them_short')}</span>"
                           f" {_nice(e.get('card'))} {tuple(e['tile']) if e.get('tile') else ''}")
        return "<br>".join(out)
