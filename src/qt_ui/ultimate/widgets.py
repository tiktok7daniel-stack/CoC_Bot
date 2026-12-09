"""Small building blocks of the Clash Farmer Ultimate shell."""
from functools import lru_cache

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from .. import icons
from ..theme import TOKENS


def text(value="", role="uText", wrap=False):
    lab = QLabel(str(value))
    lab.setObjectName(role)
    lab.setWordWrap(wrap)
    lab.setTextFormat(Qt.PlainText)
    return lab


def button(caption, role="uGhost", icon_name=None, tip=""):
    b = QPushButton(caption)
    b.setObjectName(role)
    b.setCursor(Qt.PointingHandCursor)
    if icon_name:
        color = TOKENS["on_accent"] if role == "uPrimary" else "#FFFFFF" if role == "uDanger" else TOKENS["text"]
        b.setIcon(icons.icon(icon_name, color, 16))
        b.setIconSize(QSize(16, 16))
    if tip:
        b.setToolTip(tip)
    return b


def combo():
    c = QComboBox()
    c.setObjectName("uCombo")
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(14)
    return c


def spin(lo, hi, value, suffix=""):
    s = QSpinBox()
    s.setObjectName("uSpin")
    s.setRange(lo, hi)
    s.setValue(value)
    if suffix:
        s.setSuffix(suffix)
    return s


def search(placeholder):
    e = QLineEdit()
    e.setObjectName("uSearch")
    e.setPlaceholderText(placeholder)
    e.setClearButtonEnabled(True)
    return e


def pill(value, kind="ok"):
    lab = QLabel(str(value))
    lab.setObjectName({"ok": "uPill", "warn": "uPillWarn", "bad": "uPillBad"}.get(kind, "uPillMute"))
    return lab


def set_pill(lab, value, kind):
    lab.setText(str(value))
    lab.setObjectName({"ok": "uPill", "warn": "uPillWarn", "bad": "uPillBad"}.get(kind, "uPillMute"))
    lab.style().unpolish(lab)
    lab.style().polish(lab)


class Card(QFrame):
    """A rounded panel with an optional title row."""

    def __init__(self, title=None, icon_name=None, inset=False, spacing=10, margins=18):
        super().__init__()
        self.setObjectName("uInset" if inset else "uCard")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(margins, margins - 2, margins, margins)
        self.v.setSpacing(spacing)
        self.head = None
        if title:
            self.head = QHBoxLayout()
            self.head.setSpacing(8)
            if icon_name:
                ic = QLabel()
                ic.setPixmap(icons.pixmap(icon_name, 18, TOKENS["accent"]))
                self.head.addWidget(ic)
            self.head.addWidget(text(title, "uH2"))
            self.head.addStretch(1)
            self.v.addLayout(self.head)


def scroll_page(margins=(28, 8, 28, 28), spacing=16):
    """(scroll area, its body layout)."""
    body = QWidget()
    body.setObjectName("uScrollBody")
    v = QVBoxLayout(body)
    v.setContentsMargins(*margins)
    v.setSpacing(spacing)
    sa = QScrollArea()
    sa.setObjectName("uScroll")
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    sa.setWidget(body)
    return sa, v


class StatusDot(QWidget):
    def __init__(self, color="#9AA8B6"):
        super().__init__()
        self.setFixedSize(10, 10)
        self.color = QColor(color)

    def set_color(self, color):
        self.color = QColor(color)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawEllipse(QRectF(1, 1, 8, 8))


STATUS_COLORS = {"ok": "#22C55E", "warn": "#F59E0B", "bad": "#EF4444", "idle": "#9AA8B6"}


class StatusRow(QWidget):
    """'● AI model           18 ms' — one line of the sidebar's live status."""

    def __init__(self, name):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(4, 3, 4, 3)
        h.setSpacing(9)
        self.dot = StatusDot()
        h.addWidget(self.dot)
        h.addWidget(text(name, "uStatusName"))
        h.addStretch(1)
        self.value = text("", "uStatusValue")
        h.addWidget(self.value)

    def set(self, value, state="idle", tip=""):
        self.value.setText(value)
        self.dot.set_color(STATUS_COLORS.get(state, STATUS_COLORS["idle"]))
        self.setToolTip(tip)


@lru_cache(maxsize=512)
def _card_pixmap(path, w, h):
    src = QPixmap(path)
    if src.isNull():
        return None
    return src.scaled(w * 2, h * 2, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)


class CardTile(QWidget):
    """One card: its picture (or its name on a plain tile when the app has no picture), cost and form badges."""

    def __init__(self, w=86, h=104, caption=True):
        super().__init__()
        self.w, self.h, self.caption = w, h, caption
        self.setFixedSize(w, h + (22 if caption else 0))
        self.name, self.cost, self.form, self.path = "", None, "", None

    def set_card(self, name):
        from royale import deck_library as L
        info = L.card(name) or {}
        path, shown_form = L.picture(name)
        self.name = info.get("name") or str(name)
        self.cost = info.get("cost")
        self.form = L.form_of(name)
        self.path = str(path) if path else None
        self.shown_form = shown_form
        tip = self.name + (f" ({self.form})" if self.form else "")
        if self.form and shown_form != self.form:
            tip += " - no picture of this form, base card shown"
        if not path:
            tip += " - no picture in the app"
        self.setToolTip(tip)
        self.update()

    def clear(self):
        self.name, self.cost, self.form, self.path = "", None, "", None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        box = QRectF(1, 1, self.w - 2, self.h - 2)
        path = QPainterPath()
        path.addRoundedRect(box, 10, 10)
        ring = {"evo": QColor("#B455F0"), "hero": QColor("#E0A526")}.get(self.form, QColor(TOKENS["border_solid"]))
        if not self.name:
            p.setPen(QColor(TOKENS["border_solid"]))
            p.setBrush(QColor(TOKENS["glass2"]))
            p.drawPath(path)
            return
        pm = _card_pixmap(self.path, self.w, self.h) if self.path else None
        p.save()
        p.setClipPath(path)
        if pm:
            x = (pm.width() / 2 - self.w) / 2
            y = (pm.height() / 2 - self.h) / 2
            p.drawPixmap(QRectF(1 - x, 1 - y, pm.width() / 2, pm.height() / 2), pm, QRectF(pm.rect()))
        else:
            p.fillPath(path, QColor(TOKENS["glass3"]))
            p.setPen(QColor(TOKENS["muted"]))
            f = QFont(self.font())
            f.setPointSizeF(8.5)
            p.setFont(f)
            p.drawText(box.adjusted(6, 6, -6, -6), Qt.AlignCenter | Qt.TextWordWrap, self.name)
        p.restore()
        pen_w = 2.5 if self.form else 1
        p.setPen(QColor(ring)) if pen_w == 1 else p.setPen(Qt.NoPen)
        p.setBrush(Qt.NoBrush)
        if self.form:
            from PySide6.QtGui import QPen
            p.setPen(QPen(ring, pen_w))
        p.drawPath(path)
        if self.cost is not None:                   # elixir drop
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#C026D3"))
            p.drawEllipse(QRectF(4, 4, 22, 22))
            p.setPen(QColor("white"))
            f = QFont(self.font())
            f.setBold(True)
            f.setPointSizeF(9)
            p.setFont(f)
            p.drawText(QRectF(4, 4, 22, 22), Qt.AlignCenter, str(self.cost))
        if self.form:
            label = "EVO" if self.form == "evo" else "HERO"
            r = QRectF(self.w / 2 - 20, self.h - 18, 40, 15)
            p.setPen(Qt.NoPen)
            p.setBrush(ring)
            p.drawRoundedRect(r, 7, 7)
            p.setPen(QColor("white"))
            f = QFont(self.font())
            f.setBold(True)
            f.setPointSizeF(7)
            p.setFont(f)
            p.drawText(r, Qt.AlignCenter, label)
        if self.caption:
            p.setPen(QColor(TOKENS["text"]))
            f = QFont(self.font())
            f.setPointSizeF(8.5)
            p.setFont(f)
            p.drawText(QRectF(0, self.h + 2, self.w, 18), Qt.AlignHCenter | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(self.name, Qt.ElideRight, self.w))


class DeckRow(QWidget):
    """Eight card tiles in a row."""

    def __init__(self, w=86, h=104, caption=True, spacing=10):
        super().__init__()
        h_ = QHBoxLayout(self)
        h_.setContentsMargins(0, 0, 0, 0)
        h_.setSpacing(spacing)
        self.tiles = [CardTile(w, h, caption) for _ in range(8)]
        for t in self.tiles:
            h_.addWidget(t)
        h_.addStretch(1)

    def set_cards(self, cards):
        cards = list(cards or ())
        for i, t in enumerate(self.tiles):
            if i < len(cards):
                t.set_card(cards[i])
            else:
                t.clear()


class Tabs(QFrame):
    """A segmented control: tabs(["All", "Favourites"]) -> .changed(index)."""
    changed = Signal(int)

    def __init__(self, names):
        super().__init__()
        self.setObjectName("uTabs")
        h = QHBoxLayout(self)
        h.setContentsMargins(4, 4, 4, 4)
        h.setSpacing(2)
        self.buttons = []
        for i, n in enumerate(names):
            b = QPushButton(n)
            b.setObjectName("uTab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=i: self.select(k))
            h.addWidget(b)
            self.buttons.append(b)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.select(0, emit=False)

    def select(self, index, emit=True):
        for i, b in enumerate(self.buttons):
            b.setChecked(i == index)
        self.index = index
        if emit:
            self.changed.emit(index)
