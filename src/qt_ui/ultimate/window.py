"""Clash Farmer Ultimate: the Clash Royale window with a new face.

``UltimateWindow`` IS the classic ``MainWindow`` (same api, store, poller, Start / Stop / F9, emulator choice, model
manager, autoplay, tray, close handling): it builds everything the classic window builds, then replaces the chrome
(sidebar, header, glow canvas) with its own and arranges the Clash Royale screens into eight pages. Nothing that
starts, stops or plays is written twice. The classic window stays one click away (Device & Settings).
"""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QHBoxLayout, QLabel, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import i18n, icons
from ..theme import TOKENS
from ..window import MainWindow
from . import style
from .pages import DecksPage, DevicePage, HistoryPage, HostPage, ModelsPage, PlayPage
from .pages2 import CardsPage, DashboardPage, KnowledgePage, PerformancePage, ReplayPage
from .widgets import StatusRow, text

NAV = (("dashboard", "Dashboard", "home"), ("play", "Play", "play"), ("decks", "Deck Library", "layers"),
       ("cards", "Card Database", "image"), ("models", "AI Models", "bot"), ("training", "Training Lab", "school"),
       ("simulation", "CRForge && Simulation", "swords"), ("live", "Live Intelligence", "eye"),
       ("history", "Match History", "chart"), ("replays", "Replay Analysis", "film"),
       ("knowledge", "Knowledge Center", "lightbulb"), ("performance", "Performance Monitor", "pulse"),
       ("device", "Device && Settings", "sliders"))
SUBTITLES = {
    "dashboard": "Where everything stands: the model, the decks, the cards, the sessions and what is verified.",
    "cards": "Every card the game shows, with its forms, numbers and where each number comes from.",
    "replays": "Problems that repeat across sessions, turned into test cases for review.",
    "knowledge": "Every measured result with its label: verified, recorded, experimental, not run or rejected.",
    "performance": "Inference, decisions, CPU, RAM and GPU of this app, live and per recorded session.",
    "play": "Choose a model and a deck, then Start. Nothing starts by itself.",
    "decks": "Every deck the app knows, how well it is supported, the evidence, and your own decks.",
    "models": "The local AI models, their weights and the decks they play.",
    "training": "Train and resume models; checkpoints and metrics.",
    "simulation": "CRForge and FirstLight: model against model, deck against deck.",
    "live": "What the model sees and does: vision, units, elixir, decisions, timing.",
    "history": "Sessions played from this app, with results where a result screen was read.",
    "device": "Emulators, ADB, the game, preferences and diagnostics.",
}
# classic screen keys -> the page that now holds them
CLASSIC = {"royale_ai": "live", "royale_live": "live", "royale_home": "play", "royale_training": "training",
           "royale_firstlight": "simulation", "royale_crforge": "simulation", "royale": "device", "log": "device",
           "set": "device", "acc": "device", "dash": "play"}


def theme_setting(app):
    return "dark" if (app or {}).get("ultimate_theme") == "dark" else "light"


class UltimateWindow(MainWindow):
    def __init__(self, api, pipe=None, theme="light"):
        self.theme = theme
        self.started_at = time.perf_counter()
        self._u_ready = False
        super().__init__(api, pipe)
        self.setWindowTitle("Clash Farmer Ultimate")
        self.setWindowFlags(Qt.Window)                     # a normal Windows frame: snap, resize, keyboard
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.manager = self.screens["royale_ai"].model_manager
        self._build_shell()
        self._u_ready = True
        self.go("dashboard")
        self.build_seconds = time.perf_counter() - self.started_at

    # ----------------------------------------------------------------- the classic window's hooks, kept on Royale
    def ui_game(self):
        return "royale"

    def choose_game(self, force=True):
        return False

    def apply_language(self, lang):                     # this window is in English; the saved language is untouched
        i18n.set_lang("en")
        QApplication.instance().setLayoutDirection(Qt.LeftToRight)
        self.retitle()

    def show_screen(self, key, sub=None):
        if not self._u_ready:
            return super().show_screen(key, sub)
        page = CLASSIC.get(key, key)
        if page in self.pages:
            self.go(page)
            host = self.pages[page]
            screen = self.screens.get(key)
            if isinstance(host, HostPage) and screen in host.screens:
                i = host.screens.index(screen)
                host.stack.setCurrentIndex(i)
                if getattr(host, "tabs", None):
                    host.tabs.select(i, emit=False)
                if sub:
                    screen.select_sub(sub)
                screen.on_show()

    def round_corners(self):
        pass

    def showEvent(self, e):
        QWidget.showEvent(self, e)

    def mousePressEvent(self, e):
        QWidget.mousePressEvent(self, e)

    def mouseMoveEvent(self, e):
        QWidget.mouseMoveEvent(self, e)

    # ----------------------------------------------------------------- the new face
    def _take(self, key):
        s = self.screens[key]
        self.stack.removeWidget(s)
        return s

    def _build_shell(self):
        p = style.PALETTES[self.theme]
        old = self.takeCentralWidget()
        keep = QWidget()                                   # the classic chrome stays alive (its methods are used), unseen
        keep.setVisible(False)
        old.setParent(keep)
        self._classic_chrome = keep

        root = QWidget()
        root.setObjectName("uRoot")
        root.setStyleSheet(style.shell_qss(p))
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QWidget()
        side.setObjectName("uSide")
        side.setFixedWidth(248)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(16, 18, 16, 14)
        sv.setSpacing(4)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        crest = QLabel()
        crest.setPixmap(icons.pixmap("crest", 38, p["accent"]))
        brand.addWidget(crest)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(text("Clash Farmer", "uBrand"))
        names.addWidget(text("Ultimate · local AI", "uBrandSub"))
        brand.addLayout(names, 1)
        sv.addLayout(brand)
        sv.addSpacing(10)
        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_buttons = {}
        for i, (key, name, icon_name) in enumerate(NAV):
            b = QPushButton("  " + name)
            b.setObjectName("uNav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setIcon(icons.icon(icon_name, p["muted"], 18))
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            self.nav.addButton(b)
            self.nav_buttons[key] = b
            sv.addWidget(b)
            if i < 9:
                QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda k=key: self.go(k))
        QShortcut(QKeySequence("Ctrl+T"), self, activated=lambda: self.set_theme(
            "dark" if self.theme == "light" else "light"))
        sv.addStretch(1)
        sv.addWidget(text("STATUS", "uSection"))
        self.st_model = StatusRow("AI model")
        self.st_device = StatusRow("Device")
        self.st_game = StatusRow("Game")
        self.st_server = StatusRow("Bot service")
        for r in (self.st_model, self.st_device, self.st_game, self.st_server):
            sv.addWidget(r)
        sv.addSpacing(8)
        foot = QHBoxLayout()
        self.version_label = text(self._version_text(), "uDim")
        foot.addWidget(self.version_label, 1)
        mode = QPushButton()
        mode.setObjectName("uGhost")
        mode.setToolTip("Light / dark (Ctrl+T)")
        mode.setIcon(icons.icon("moon" if self.theme == "light" else "sparkle", p["text"], 16))
        mode.setFixedSize(34, 30)
        mode.clicked.connect(lambda: self.set_theme("dark" if self.theme == "light" else "light"))
        foot.addWidget(mode)
        sv.addLayout(foot)
        h.addWidget(side)

        main = QWidget()
        main.setObjectName("uMain")
        mv = QVBoxLayout(main)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(0)
        header = QVBoxLayout()
        header.setContentsMargins(28, 20, 28, 10)
        header.setSpacing(2)
        self.crumb = text("Clash Farmer", "uCrumb")
        self.page_title = text("", "uTitle")
        self.page_sub = text("", "uSub", wrap=True)
        header.addWidget(self.crumb)
        header.addWidget(self.page_title)
        header.addWidget(self.page_sub)
        mv.addLayout(header)
        self.u_stack = QStackedWidget()
        mv.addWidget(self.u_stack, 1)
        h.addWidget(main, 1)

        live = self._take("royale_ai")
        self.pages = {
            "dashboard": DashboardPage(self),
            "cards": CardsPage(self),
            "replays": ReplayPage(self),
            "knowledge": KnowledgePage(self),
            "performance": PerformancePage(self),
            "play": PlayPage(self),
            "decks": DecksPage(self),
            "models": ModelsPage(self),
            "training": HostPage(self, [self._take("royale_training")]),
            "simulation": HostPage(self, [self._take("royale_crforge"), self._take("royale_firstlight")],
                                   ["CRForge", "FirstLight"]),
            "live": HostPage(self, [live]),
            "history": HistoryPage(self),
            "device": DevicePage(self, diagnostics=self._take("log"), settings_screen=self._take("royale")),
        }
        for key, _, _ in NAV:
            self.u_stack.addWidget(self.pages[key])
        self.setCentralWidget(root)
        # toast and banner of the classic window, on the new face
        for w in (self.toast, self.banner):
            w.setParent(root)
            w.hide()

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(1000)
        self._status_timer.timeout.connect(self.refresh_status)
        self._status_timer.start()
        self.refresh_status()

    def _version_text(self):
        try:
            from version import __version__ as v
        except Exception:
            try:
                import version
                v = getattr(version, "VERSION", "") or getattr(version, "version", "")
            except Exception:
                v = ""
        return f"v{v} Ultimate" if v else "Ultimate"

    def go(self, key):
        if key not in self.pages:
            return
        page = self.pages[key]
        self.current_page = key
        self.u_stack.setCurrentWidget(page)
        self.nav_buttons[key].setChecked(True)
        name = dict((k, n) for k, n, _ in NAV)[key].replace("&&", "&")
        self.crumb.setText(f"Clash Farmer  /  {name}")
        self.page_title.setText(name)
        self.page_sub.setText(SUBTITLES.get(key, ""))
        page.on_show()

    def refresh_status(self):
        m = self.manager
        try:
            model = m.engine.value()
            fps = m.inference_fps
            if m.analyzing:
                self.st_model.set(f"{fps:.1f}/s" if fps else "loading", "ok" if fps else "warn",
                                  model.name if model else "")
            else:
                problem = m.start_problem() if model else "no model"
                self.st_model.set("ready" if not problem else "not ready", "idle" if not problem else "warn",
                                  (model.name if model else "") + (f": {problem}" if problem else ""))
            from ..components.emulator_picker import configured, remembered
            row = remembered(self.store.APP, self.store.account) or configured(self.store.APP, self.store.account)
            self.st_device.set(str(row.get("emulator") or "chosen") if row else "not chosen",
                               "ok" if row else "warn")
            running = bool(m.autoplay is not None and getattr(m.autoplay, "running", False))
            self.st_game.set("playing" if running else "watching" if m.analyzing else "waiting",
                             "ok" if running or m.analyzing else "idle")
            online = getattr(self.api, "online", None)
            self.st_server.set("online" if online is not False else "offline", "ok" if online is not False else "bad")
        except Exception as e:                            # a status line never takes the window down
            self.st_model.set("?", "warn", str(e))

    # ----------------------------------------------------------------- preferences
    def set_theme(self, mode):
        """Light / dark: the new pages change at once; the hosted classic screens on the next start."""
        if mode == self.theme:
            return
        self.theme = mode
        p = style.apply(mode)
        self.centralWidget().setStyleSheet(style.shell_qss(p))
        try:
            from .. import theme
            QApplication.instance().setStyleSheet(theme.qss())
        except Exception:
            pass
        self.store.APP["ultimate_theme"] = mode
        try:
            import settings
            data = settings.load_app()
            data["ultimate_theme"] = mode
            settings.save_app(data)
        except Exception as e:
            self.toast.show_msg(f"Theme not saved: {e}", "warn")
            return
        self.toast.show_msg(f"{mode.title()} theme saved", "ok")
