"""Crownlab (formerly Clash Farmer Ultimate), web face: the React interface (web/dist) in Qt WebEngine, on the same window.

``WebWindow`` IS the Qt Ultimate window (which IS the classic MainWindow): everything that starts, stops, plays and
trains is built exactly as before. The web page becomes the face; the Qt Ultimate face stays inside the window as
the "workbench" for the full tools (Training Lab, CRForge / FirstLight, Live view, Settings and logs) and comes back
with one click. The page is loaded from disk (no server, no network): ``web/dist/index.html``.
"""
import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QFile, QIODevice, QRect, Qt, QUrl, QUrlQuery
from PySide6.QtGui import QCursor, QGuiApplication, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QProgressBar, QPushButton, QStackedLayout, QStackedWidget, QVBoxLayout, QWidget

from ..ultimate.window import UltimateWindow
from .bridge import Bridge

# The workbench's Live view is a QOpenGLWidget, and Qt draws all GPU widgets of one window with one graphics API.
# The web view's default on Windows is Direct3D 11: next to OpenGL its page got a 0x0 viewport (a black window on
# the desktop; offscreen hid it). One API for both: OpenGL, set before any window exists (this module is imported
# before the QApplication).
QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGLRhi)

DIST = Path(__file__).resolve().parents[3] / "web" / "dist" / "index.html"
NAME = "Crownlab"
GEOMETRY = Path.home() / ".CoC_Bot" / "crownlab_window.json"     # size, place, maximized / full screen (kept data folder)
EDGES = {"left": Qt.LeftEdge, "right": Qt.RightEdge, "top": Qt.TopEdge, "bottom": Qt.BottomEdge}


class MonitorInfo(ctypes.Structure):
    _fields_ = (("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD))


if sys.platform == "win32":
    user32 = ctypes.windll.user32
    user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(MonitorInfo))
    user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
PAGES = ("play", "dashboard", "live", "decks", "cards", "models", "firstlight", "crforge", "history", "device",
         "settings")
WORKBENCH = {"firstlight": "simulation", "crforge": "simulation", "live": "live", "device": "device",
             "settings": "device", "play": "play"}


def available():
    """The web face can start: its built page exists and Qt WebEngine imports (it did, to load this module)."""
    return DIST.is_file()


class WebWindow(UltimateWindow):
    def __init__(self, api, pipe=None, theme="light"):
        super().__init__(api, pipe, theme)
        self.setWindowTitle(NAME)
        self.setWindowIcon(QIcon(str(Path(__file__).resolve().parents[1] / "assets" / "crownlab.ico")))
        # Retain the native resize and maximize styles for Snap. On Windows,
        # nativeEvent extends the client area across the caption.
        self.setWindowFlags(Qt.Window)
        self._normal = None                         # the size before full screen, to come back to
        self._build_web()
        self.setMinimumSize(380, 360)
        for key, fn in (("F11", self.toggle_fullscreen), ("Escape", self.leave_fullscreen)):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.ApplicationShortcut)
            sc.activated.connect(fn)
        self.restore_place()

    def _build_web(self):
        qt_face = self.takeCentralWidget()
        self.view = QWebEngineView()
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        s = self.view.settings()
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        page = self.view.page()
        page.setBackgroundColor(Qt.black if self.theme == "dark" else Qt.white)
        self.channel = QWebChannel(page)
        self.bridge = Bridge(self)
        from qt_ui.web.crforge_embed import CRForgeEmbed
        self.crforge = CRForgeEmbed(self)
        self.channel.registerObject("cf", self.bridge)
        page.setWebChannel(self.channel)
        js = QFile(":/qtwebchannel/qwebchannel.js")
        if js.open(QIODevice.ReadOnly):
            script = QWebEngineScript()
            script.setName("qwebchannel")
            script.setSourceCode(bytes(js.readAll()).decode("utf-8"))
            script.setInjectionPoint(QWebEngineScript.DocumentCreation)
            script.setWorldId(QWebEngineScript.MainWorld)
            page.scripts().insert(script)
            js.close()

        # the workbench: the Qt Ultimate face with a way back
        bench = QWidget()
        bv = QVBoxLayout(bench)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(12, 8, 12, 8)
        back = QPushButton(f"  Back to {NAME}")
        back.setObjectName("uPrimary")
        back.setCursor(Qt.PointingHandCursor)
        back.clicked.connect(self.show_web)
        bar.addWidget(back)
        bar.addStretch(1)
        bv.addLayout(bar)
        bv.addWidget(qt_face, 1)
        self.web_surface = QWidget()
        layers = QStackedLayout(self.web_surface)
        layers.setContentsMargins(0, 0, 0, 0)
        layers.setStackingMode(QStackedLayout.StackAll)
        layers.addWidget(self.view)
        self.loading_face = self._loading_face()
        layers.addWidget(self.loading_face)
        layers.setCurrentWidget(self.loading_face)
        self.faces = QStackedWidget()
        self.faces.addWidget(self.web_surface)
        self.faces.addWidget(bench)
        self.setCentralWidget(self.faces)
        for w in (self.toast, self.banner):
            w.setParent(self.faces)
            w.hide()
        native_toast, native_banner = self.toast.show_msg, self.banner.show_msg

        def show_toast(text, kind="info"):
            if self.faces.currentWidget() is self.web_surface:
                self.bridge.notify(text, kind)
            else:
                native_toast(text, kind)

        def show_banner(text, kind="ok", icon_name="check"):
            if self.faces.currentWidget() is self.web_surface:
                self.bridge.notify(text, kind, persistent=True)
            else:
                native_banner(text, kind, icon_name)

        self.toast.show_msg, self.banner.show_msg = show_toast, show_banner

        url = QUrl.fromLocalFile(str(DIST))
        q = QUrlQuery()
        q.addQueryItem("theme", self.theme)
        url.setQuery(q)
        self.view.loadFinished.connect(self._web_loaded)
        self.view.load(url)

    def _loading_face(self):
        surface = QWidget()
        surface.setObjectName("crownStartup")
        bg, track, accent = ("#0e1522", "#27354b", "#78ddff") if self.theme == "dark" else ("#f0f4f9", "#dce5ef", "#2866b5")
        surface.setStyleSheet(f"#crownStartup {{ background: {bg}; }} "
                              f"QProgressBar {{ border: 0; border-radius: 2px; background: {track}; }} "
                              f"QProgressBar::chunk {{ border-radius: 2px; background: {accent}; }}")
        layout = QVBoxLayout(surface)
        layout.setSpacing(12)
        layout.addStretch()
        logo = QLabel()
        image = QPixmap(str(Path(__file__).resolve().parents[1] / "assets" / "crownlab.png"))
        if image.isNull():
            image = self.windowIcon().pixmap(64, 64)
        else:
            dpr = max(1.0, surface.devicePixelRatioF())
            image = image.scaledToWidth(round(64 * dpr), Qt.SmoothTransformation)
            image.setDevicePixelRatio(dpr)
        logo.setPixmap(image)
        layout.addWidget(logo, 0, Qt.AlignHCenter)
        indicator = QProgressBar()
        indicator.setRange(0, 0)
        indicator.setTextVisible(False)
        indicator.setAccessibleName("Loading Crownlab")
        indicator.setFixedSize(72, 4)
        layout.addWidget(indicator, 0, Qt.AlignHCenter)
        layout.addStretch()
        return surface

    def _web_loaded(self, ok):
        if not ok and not self.loading_face.isHidden():
            import startup_status
            startup_status.failed("Could not load the Crownlab interface.")
            self.close()

    def finish_startup(self):
        self.loading_face.hide()

    # ------------------------------------------------------------------ the window (our title bar's buttons)
    def nativeEvent(self, event_type, message):
        if sys.platform != "win32" or event_type != b"windows_generic_MSG":
            return super().nativeEvent(event_type, message)
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == 0x0083:  # WM_NCCALCSIZE: no system caption or visible border.
            if msg.wParam and self.isMaximized() and not self.isFullScreen():
                monitor = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
                if user32.GetMonitorInfoW(user32.MonitorFromWindow(msg.hWnd, 2), ctypes.byref(monitor)):
                    ctypes.memmove(msg.lParam, ctypes.byref(monitor.work), ctypes.sizeof(wintypes.RECT))
            return True, 0
        if msg.message == 0x0084 and not (self.isMaximized() or self.isFullScreen()):  # WM_NCHITTEST
            rect = wintypes.RECT()
            user32.GetWindowRect(msg.hWnd, ctypes.byref(rect))
            x = ctypes.c_short(msg.lParam & 0xFFFF).value
            y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
            border = max(5, round(self.devicePixelRatio() * 6))
            col = -1 if x < rect.left + border else 1 if x >= rect.right - border else 0
            row = -1 if y < rect.top + border else 1 if y >= rect.bottom - border else 0
            hit = {(0, -1): 12, (0, 1): 15, (-1, 0): 10, (1, 0): 11,
                   (-1, -1): 13, (1, -1): 14, (-1, 1): 16, (1, 1): 17}.get((col, row))
            return True, hit if hit is not None else 1  # HTCLIENT, including the HTML title bar.
        if msg.message == 0x0084:
            return True, 1
        return super().nativeEvent(event_type, message)

    def window_state(self):
        return {"maximized": self.isMaximized(), "fullscreen": self.isFullScreen(), "minimized": self.isMinimized(),
                "active": self.isActiveWindow(), "title": NAME}

    def toggle_maximized(self):
        if self.isFullScreen():
            self.leave_fullscreen()
        self.showNormal() if self.isMaximized() else self.showMaximized()
        return self.window_state()

    def toggle_fullscreen(self):
        if self.isFullScreen():
            return self.leave_fullscreen()
        self._normal = "maximized" if self.isMaximized() else "normal"
        self.showFullScreen()
        return self.window_state()

    def leave_fullscreen(self):
        if self.isFullScreen():
            self.showMaximized() if self._normal == "maximized" else self.showNormal()
        return self.window_state()

    def start_move(self):
        h = self.windowHandle()
        if self.isFullScreen() or h is None:
            return False
        return bool(h.startSystemMove())            # Windows moves it (and snaps it, or restores it when maximized)

    def start_resize(self, edges):
        h = self.windowHandle()
        if self.isMaximized() or self.isFullScreen() or h is None:
            return False
        flags = Qt.Edges()
        for e in edges or ():
            flags |= EDGES[e]
        return bool(h.startSystemResize(flags)) if flags else False

    def save_place(self):
        try:
            GEOMETRY.parent.mkdir(parents=True, exist_ok=True)
            state = "fullscreen" if self.isFullScreen() else "maximized" if self.isMaximized() else "normal"
            GEOMETRY.write_text(json.dumps({"geometry": bytes(self.saveGeometry().toBase64()).decode("ascii"),
                                            "state": state, "before_fullscreen": self._normal}), encoding="utf-8")
        except OSError:
            pass

    def restore_place(self):
        """Size, place and state of the last run, on a screen that still exists (else centred on the main one)."""
        try:
            row = json.loads(GEOMETRY.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            row = {}
        ok = False
        if row.get("geometry"):
            ok = self.restoreGeometry(QByteArray.fromBase64(row["geometry"].encode("ascii")))
        frame = self.frameGeometry()
        if not ok or not any(sc.availableGeometry().intersects(frame) for sc in QGuiApplication.screens()):
            sc = QGuiApplication.primaryScreen().availableGeometry()
            w, h = min(1440, int(sc.width() * 0.86)), min(900, int(sc.height() * 0.88))
            self.setGeometry(QRect(sc.x() + (sc.width() - w) // 2, sc.y() + (sc.height() - h) // 2, w, h))
        self._normal = row.get("before_fullscreen")
        self._start_state = row.get("state", "normal")

    def show(self):
        state = getattr(self, "_start_state", "normal")
        if os.environ.get("CF_START_MAXIMIZED") == "1":
            screen = QGuiApplication.screenAt(QCursor.pos())
            if screen:
                self.setGeometry(screen.availableGeometry())
            self.showMaximized()
        elif state == "fullscreen":
            self.showFullScreen()
        elif state == "maximized":
            self.showMaximized()
        else:
            super().show()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange and hasattr(self, "bridge"):
            self.bridge.push_window()

    def closeEvent(self, e):
        self.save_place()
        from royale import jobs
        jobs.JOBS.stop_all()                        # our own CRForge / FirstLight children, and only them
        self.crforge.close()                        # CRForge's window and its models' process
        super().closeEvent(e)

    # ------------------------------------------------------------------ faces
    def _offer_gpu(self):
        """GPU details are requested from Settings, without an unsolicited startup banner."""

    def show_web(self):
        self.faces.setCurrentIndex(0)

    def show_workbench(self, page):
        self.go(WORKBENCH.get(page, page) if WORKBENCH.get(page, page) in self.pages else "dashboard")
        self.faces.setCurrentIndex(1)

    def save_theme(self, mode):
        """The web page switched itself; the Qt workbench follows and the choice is kept."""
        self.set_theme(mode)

    # ------------------------------------------------------------------ for scripts/ui_perf.py and tests
    def wait_ready(self, timeout=30):
        t0 = self.started_at
        end = time.perf_counter() + timeout
        app = QApplication.instance()
        while self.bridge.ready_at is None and time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.005)
        return round(self.bridge.ready_at - t0, 2) if self.bridge.ready_at else None

    def go_and_wait(self, page, timeout=10):
        app = QApplication.instance()
        before = self.bridge.shown.get(page)
        t = time.perf_counter()
        self.view.page().runJavaScript(f"window.cfGo && window.cfGo({page!r})")
        end = t + timeout
        while self.bridge.shown.get(page) == before and time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.002)
        got = self.bridge.shown.get(page)
        return round((got - t) * 1000, 1) if got and got != before else None
