"""
The emulator's own picture on the Live page, put there by the Windows compositor (a DWM thumbnail).

Nothing is captured, encoded, decoded or copied: the card that draws the emulator's window draws the same surface inside
ours, in the same composition. Measured on the user's PC (2026-12-07): 0 ms behind the emulator's window at its full rate
(57 pictures a second), against 40 ms and 30 a second for the video stream (16 ms at 60).

The compositor draws it over everything in our window, so what is painted on the picture (boxes, the model's moves) is in
a second window above it, see-through and deaf to the mouse. The models do not use this: they keep the video stream.
Not possible (and then the stream is shown): the emulator minimised or hanging off the edge of the screen, on another desktop, a phone, another emulator.
"""
import ctypes
import sys
import threading
import time

from royale import fine_clock
from ctypes import wintypes as w

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

CLOAKED = 14


class _Props(ctypes.Structure):
    _fields_ = [("flags", w.DWORD), ("dest", w.RECT), ("source", w.RECT), ("opacity", ctypes.c_ubyte),
                ("visible", w.BOOL), ("client_only", w.BOOL)]


def _rect(hwnd):
    r = w.RECT()
    ctypes.windll.user32.GetWindowRect(w.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def usable(top):
    u = ctypes.windll.user32
    if not top or not u.IsWindow(w.HWND(top)) or u.IsIconic(w.HWND(top)) or not u.IsWindowVisible(w.HWND(top)):
        return False
    cloaked = w.DWORD()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(w.HWND(top), CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return not cloaked.value


def on_screen(rect):
    """Is all of it on a monitor? LDPlayer does not redraw what hangs off the edge of the screen: seen 2026-12-07, the
    part past the edge stayed as it was minutes before."""
    u = ctypes.windll.user32
    u.MonitorFromPoint.restype, u.MonitorFromPoint.argtypes = ctypes.c_void_p, [w.POINT, w.DWORD]
    x0, y0, x1, y1 = rect
    return all(u.MonitorFromPoint(w.POINT(x, y), 0) for x in (x0, x1 - 1) for y in (y0, y1 - 1))


class EmulatorWindow:
    """(main window, the game's picture in it) of the account's emulator copy. Looked for on its own thread."""

    EVERY = 3.0

    def __init__(self):
        self.key, self.found, self._at, self._thread = None, (0, 0), -1e9, None

    def get(self, app, account):
        if sys.platform != "win32" or not account or app.get("royale_emulator") != "ldplayer" \
                or app.get("royale_live_source") in {"usb", "wifi"}:
            return 0, 0
        from settings import emulator_links_for
        key = account, str(app.get("ldplayer_path")), emulator_links_for(app, True).get(account)
        if key != self.key:
            self.key, self.found, self._at = key, (0, 0), -1e9
        u = ctypes.windll.user32
        if not all(h and u.IsWindow(w.HWND(h)) for h in self.found):
            self.found = 0, 0
            now = fine_clock.now()
            if now - self._at >= self.EVERY and (self._thread is None or not self._thread.is_alive()):
                self._at = now
                self._thread = threading.Thread(target=self._look, args=(key, dict(app), account), daemon=True,
                                                name="emulator-window")
                self._thread.start()
        return self.found

    def _look(self, key, app, account):
        from gui_server.emu_setup import account_copy
        try:
            _profile, _console, copy = account_copy(app, account, royale=True)
        except (OSError, RuntimeError, ValueError, KeyError):
            return
        if copy and copy.get("running") and key == self.key:
            self.found = int(copy.get("top") or 0), int(copy.get("render") or 0)


def fit(width, height, iw, ih):
    """Where a picture of iw x ih is shown in a widget: x, y, width, height."""
    k = min(width / iw, height / ih)
    return (width - iw * k) / 2, (height - ih * k) / 2, iw * k, ih * k


def crop(place, shown, source):
    """The part of the picture that can be seen (the page scrolls): -> (its place, its part of the source), or None.

    place, shown: x0, y0, x1, y1 in the window. source: x0, y0, x1, y1 in the emulator's window.
    """
    x0, y0, x1, y1 = (max(place[0], shown[0]), max(place[1], shown[1]), min(place[2], shown[2]), min(place[3], shown[3]))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    kx = (source[2] - source[0]) / (place[2] - place[0])
    ky = (source[3] - source[1]) / (place[3] - place[1])
    part = (source[0] + (x0 - place[0]) * kx, source[1] + (y0 - place[1]) * ky,
            source[2] - (place[2] - x1) * kx, source[3] - (place[3] - y1) * ky)
    return (round(x0), round(y0), round(x1), round(y1)), tuple(round(v) for v in part)


class Overlay(QWidget):
    """What is painted on the picture, above it."""

    def __init__(self, picture):
        super().__init__(picture.window(), Qt.Tool | Qt.FramelessWindowHint | Qt.WindowTransparentForInput
                         | Qt.NoDropShadowWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.picture, self.corner = picture, QPoint()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(-self.corner)
        self.picture.paint_picture(p)


class Mirror:
    """One picture (the page's or the pop-out's) and its mirror."""

    def __init__(self, picture):
        self.picture, self.owner, self.top, self.handle = picture, 0, 0, None
        self.overlay, self._props = None, None

    @property
    def on(self):
        return self.handle is not None

    def off(self):
        if self.handle is not None:
            ctypes.windll.dwmapi.DwmUnregisterThumbnail(self.handle)
            self.handle, self._props = None, None
        if self.overlay is not None:
            self.overlay.close()
            self.overlay.deleteLater()
            self.overlay = None
        if self.picture.mirror is not None:
            self.picture.mirror = None
            self.picture.update()

    def show(self, top, render):
        """One tick -> True while the emulator is mirrored."""
        pic = self.picture
        window = pic.window()
        if not render or not usable(top) or not pic.isVisible() or window.isMinimized():
            self.off()
            return False
        outer, inner = _rect(top), _rect(render)
        source = (inner[0] - outer[0], inner[1] - outer[1], inner[2] - outer[0], inner[3] - outer[1])
        iw, ih = source[2] - source[0], source[3] - source[1]
        inside = on_screen(inner)
        pic.mirror_note = "" if inside else "ra_mirror_edge"
        if not inside or not 100 < iw < ih:               # past the edge, or not the game's portrait picture
            self.off()
            return False
        scale, at = window.devicePixelRatioF(), pic.mapTo(window, QPoint(0, 0))
        x, y, ww, hh = fit(pic.width(), pic.height(), iw, ih)
        seen = pic.visibleRegion().boundingRect()
        place = [v * scale for v in (at.x() + x, at.y() + y, at.x() + x + ww, at.y() + y + hh)]
        shown = [v * scale for v in (at.x() + seen.x(), at.y() + seen.y(),
                                     at.x() + seen.x() + seen.width(), at.y() + seen.y() + seen.height())]
        got = crop(place, shown, source)
        if got is None:
            self.off()
            return False
        owner = int(window.winId())
        if self.handle is None or owner != self.owner or top != self.top:
            self.off()
            handle = ctypes.c_void_p()
            if ctypes.windll.dwmapi.DwmRegisterThumbnail(w.HWND(owner), w.HWND(top), ctypes.byref(handle)):
                return False
            self.handle, self.owner, self.top = handle, owner, top
        if got != self._props:
            p = _Props(1 | 2 | 4 | 8 | 16, w.RECT(*got[0]), w.RECT(*got[1]), 255, True, False)
            if ctypes.windll.dwmapi.DwmUpdateThumbnailProperties(self.handle, ctypes.byref(p)):
                self.off()
                return False
            self._props = got
        if pic.mirror is None:
            pic.update()                                  # what it showed itself is cleared
        pic.mirror = iw, ih
        if self.overlay is None:
            self.overlay = Overlay(pic)
        area = QRect(pic.mapToGlobal(seen.topLeft()), seen.size())
        self.overlay.corner = seen.topLeft()
        if self.overlay.geometry() != area:
            self.overlay.setGeometry(area)
        if not self.overlay.isVisible():
            self.overlay.show()
        self.overlay.update()
        return True
