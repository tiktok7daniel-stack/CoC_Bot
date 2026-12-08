"""Clash Farmer Ultimate, web face: the React interface (web/dist) in Qt WebEngine, on the same window.

``WebWindow`` IS the Qt Ultimate window (which IS the classic MainWindow): everything that starts, stops, plays and
trains is built exactly as before. The web page becomes the face; the Qt Ultimate face stays inside the window as
the "workbench" for the full tools (Training Lab, CRForge / FirstLight, Live view, Settings and logs) and comes back
with one click. The page is loaded from disk (no server, no network): ``web/dist/index.html``.
"""
import time
from pathlib import Path

from PySide6.QtCore import QFile, QIODevice, Qt, QUrl, QUrlQuery
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from ..ultimate.window import UltimateWindow
from .bridge import Bridge

# The workbench's Live view is a QOpenGLWidget, and Qt draws all GPU widgets of one window with one graphics API.
# The web view's default on Windows is Direct3D 11: next to OpenGL its page got a 0x0 viewport (a black window on
# the desktop; offscreen hid it). One API for both: OpenGL, set before any window exists (this module is imported
# before the QApplication).
QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGLRhi)

DIST = Path(__file__).resolve().parents[3] / "web" / "dist" / "index.html"
PAGES = ("dashboard", "play", "decks", "cards", "models", "training", "simulation", "live", "history", "replays",
         "knowledge", "performance", "device", "settings")
WORKBENCH = {"training": "training", "simulation": "simulation", "live": "live", "device": "device",
             "settings": "device", "play": "play"}


def available():
    """The web face can start: its built page exists and Qt WebEngine imports (it did, to load this module)."""
    return DIST.is_file()


class WebWindow(UltimateWindow):
    def __init__(self, api, pipe=None, theme="light"):
        super().__init__(api, pipe, theme)
        self.setWindowTitle("Clash Farmer Ultimate")
        self._build_web()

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
        back = QPushButton("  Back to Clash Farmer Ultimate")
        back.setObjectName("uPrimary")
        back.setCursor(Qt.PointingHandCursor)
        back.clicked.connect(self.show_web)
        bar.addWidget(back)
        bar.addStretch(1)
        bv.addLayout(bar)
        bv.addWidget(qt_face, 1)
        self.faces = QStackedWidget()
        self.faces.addWidget(self.view)
        self.faces.addWidget(bench)
        self.setCentralWidget(self.faces)
        for w in (self.toast, self.banner):
            w.setParent(self.faces)
            w.hide()

        url = QUrl.fromLocalFile(str(DIST))
        q = QUrlQuery()
        q.addQueryItem("theme", self.theme)
        url.setQuery(q)
        self.view.load(url)

    # ------------------------------------------------------------------ faces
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
