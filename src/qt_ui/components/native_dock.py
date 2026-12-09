"""Another program's own window, kept inside a page of this one.

The window stays a window of its program (its menus, mouse and keys work as it made them): it loses its frame, belongs
to our window, and follows the place kept for it on the page. Set free, it is an ordinary window again.
"""
import ctypes
import sys

from PySide6.QtCore import QPoint, QTimer, Signal
from PySide6.QtWidgets import QSizePolicy, QWidget

STYLE, OWNER = -16, -8
FRAME = 0x00CF0000                                    # WS_OVERLAPPEDWINDOW: caption, border, system menu, buttons
HIDE, SHOW = 0, 4                                     # 4: shown without taking the keyboard
NOZORDER, NOACTIVATE, FRAMECHANGED, NOMOVE, NOSIZE = 0x4, 0x10, 0x20, 0x2, 0x1
CLOSE = 0x10


def _user32():
    u = ctypes.windll.user32
    from ctypes import wintypes as w
    for name, result, args in (
            ("GetWindowLongPtrW", ctypes.c_ssize_t, [w.HWND, ctypes.c_int]),
            ("SetWindowLongPtrW", ctypes.c_ssize_t, [w.HWND, ctypes.c_int, ctypes.c_ssize_t]),
            ("SetWindowPos", w.BOOL, [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]),
            ("ClientToScreen", w.BOOL, [w.HWND, ctypes.POINTER(w.POINT)]),
            ("PostMessageW", w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
            ("GetWindowThreadProcessId", w.DWORD, [w.HWND, ctypes.POINTER(w.DWORD)]),
            ("ShowWindow", w.BOOL, [w.HWND, ctypes.c_int]), ("IsWindow", w.BOOL, [w.HWND]),
            ("IsWindowVisible", w.BOOL, [w.HWND]), ("IsIconic", w.BOOL, [w.HWND])):
        f = getattr(u, name)
        f.restype, f.argtypes = result, args
    return u


def window_of(pid):
    """The window a process shows, or 0."""
    from ctypes import wintypes as w
    u, found = _user32(), []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd, _):
        owner = w.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and u.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True
    u.EnumWindows(each, 0)
    return found[0] if found else 0


class NativeDock(QWidget):
    closed = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(420)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.hwnd, self.free, self._at, self._visible = 0, False, None, True
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self.follow)
        self.u = _user32() if sys.platform == "win32" else None

    def take(self, hwnd):
        if self.u is None or not hwnd:
            return
        self.hwnd, self._at, self._visible = hwnd, None, True
        self.style = self.u.GetWindowLongPtrW(hwnd, STYLE)
        self._dress()
        self._timer.start()

    def _dress(self):
        u, h = self.u, self.hwnd
        u.SetWindowLongPtrW(h, STYLE, self.style if self.free else self.style & ~FRAME)
        u.SetWindowLongPtrW(h, OWNER, 0 if self.free else int(self.window().winId()))
        u.SetWindowPos(h, None, 0, 0, 0, 0, NOMOVE | NOSIZE | NOZORDER | NOACTIVATE | FRAMECHANGED)
        self._at = None

    def set_free(self, free):
        """Out into a window of its own, or back onto the page."""
        self.free = bool(free)
        if not self.hwnd:
            return
        self._dress()
        if self.free:
            self.u.ShowWindow(self.hwnd, SHOW)
            self.u.SetWindowPos(self.hwnd, None, 80, 60, 1120, 900, NOZORDER)
            self._visible = True
        self.follow()

    def follow(self):
        from ctypes import wintypes as w
        if not self.hwnd:
            return
        if not self.u.IsWindow(self.hwnd):
            self.hwnd = 0
            self._timer.stop()
            self.closed.emit()
            return
        if self.free:
            return
        visible = self.isVisible() and not self.window().isMinimized()
        if visible != self._visible:
            self._visible = visible
            self.u.ShowWindow(self.hwnd, SHOW if visible else HIDE)
        if not visible:
            return
        top, scale, o = self.window(), self.devicePixelRatioF(), w.POINT()
        self.u.ClientToScreen(int(top.winId()), ctypes.byref(o))
        place = self.mapTo(top, QPoint(0, 0))
        at = (o.x + round(place.x() * scale), o.y + round(place.y() * scale),
              round(self.width() * scale), round(self.height() * scale))
        if at != self._at and at[2] > 0 and at[3] > 0:
            self._at = at
            self.u.SetWindowPos(self.hwnd, None, *at, NOZORDER | NOACTIVATE)

    def close_window(self):
        """Asks the program to close, as its own X would."""
        if self.hwnd and self.u.IsWindow(self.hwnd):
            self.u.PostMessageW(self.hwnd, CLOSE, 0, 0)
