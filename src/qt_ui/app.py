"""
Entry point of the v4 window: high-DPI + RTL setup, fonts, style sheet, animated splash with the
crest, then the main window connected to the bot's local server on `port`.
run_qt(port, pipe) is what gui.py starts in its window process.
"""
import os, sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication

from . import icons, theme
from .api import Api
from .i18n import set_lang, tr


def splash_pixmap(text):
    w, h = 560, 320
    pm = QPixmap(w * 2, h * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.TOKENS["void"]))
    p.drawRoundedRect(QRectF(0, 0, w, h), 22, 22)
    g = QRadialGradient(w / 2, 110, 260)
    g.setColorAt(0, QColor(theme.TOKENS["crimson"], 120))
    g.setColorAt(1, QColor(theme.TOKENS["crimson"], 0))
    p.setBrush(g)
    p.drawRoundedRect(QRectF(0, 0, w, h), 22, 22)
    p.drawPixmap(int(w / 2 - 56), 34, icons.pixmap("crest", 112))
    p.setPen(QColor(theme.TOKENS["text"]))
    p.setFont(theme.ui_font(24, QFont.Bold))
    p.drawText(QRectF(0, 160, w, 44), Qt.AlignCenter, "Clash Farmer")
    p.setPen(QColor(theme.TOKENS["muted"]))
    p.setFont(theme.ui_font(11))
    p.drawText(QRectF(0, 204, w, 26), Qt.AlignCenter, tr("app_sub"))
    bar = QLinearGradient(140, 0, 420, 0)
    bar.setColorAt(0, QColor(theme.TOKENS["crimson"]))
    bar.setColorAt(1, QColor(theme.TOKENS["crimson_hi"]))
    p.setPen(Qt.NoPen)
    p.setBrush(bar)
    p.drawRoundedRect(QRectF(140, 250, 280, 4), 2, 2)
    p.setPen(QColor(theme.TOKENS["dim"]))
    p.setFont(theme.ui_font(9))
    p.drawText(QRectF(0, 266, w, 24), Qt.AlignCenter, text)
    p.end()
    return pm


def create_app(argv=None):
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName("Clash Farmer")
    app.setOrganizationName("CoC_Bot")
    theme.load_fonts()
    app.setFont(theme.ui_font(10))
    app.setStyleSheet(theme.qss())
    if not theme.LIGHT:                      # light UI: no ripples / hover halos
        from . import fx
        fx.install(app)
    app.setWindowIcon(QIcon(icons.pixmap("crest", 64)))
    lang = _saved_language()
    set_lang(lang)
    app.setLayoutDirection(Qt.RightToLeft if lang == "ar" else Qt.LeftToRight)
    return app


def _saved_language():
    try:
        import settings
        return settings.load_app().get("language", "ar")
    except Exception:
        return "ar"


def ultimate_shell():
    """The Clash Farmer Ultimate window: CF_UI=ultimate, or an ULTIMATE marker beside src/ (the Ultimate folder).
    CF_UI=classic always opens the classic window."""
    choice = os.environ.get("CF_UI", "").strip().lower()
    if choice in ("classic", "ultimate"):
        return choice == "ultimate"
    return (Path(__file__).resolve().parents[2] / "ULTIMATE").exists()


def web_face():
    """The Ultimate window shows the web face (web/dist in Qt WebEngine) unless CF_WEB=0, the page is not built or
    Qt WebEngine cannot load; then the Qt Ultimate face opens as before. Returns the WebWindow class or None.
    Must run before the QApplication exists: Qt WebEngine has to be imported first."""
    if os.environ.get("CF_WEB", "").strip() == "0":
        return None
    try:
        from .web.window import WebWindow, available
    except ImportError as e:                       # QtWebEngine missing from this PySide6: keep the Qt face
        from gui import start_log
        start_log(f"web face off: {e}")
        return None
    return WebWindow if available() else None


def run_qt(port, pipe=None, debug=False):
    import traceback
    from gui import start_log

    def failed(kind, error, trace):
        path = start_log("".join(traceback.format_exception(kind, error, trace)))
        import startup_status
        startup_status.failed(f"{kind.__name__}: {error}", path)   # only while starting; later it does nothing
        sys.__excepthook__(kind, error, trace)
    sys.excepthook = failed             # an error in a button's code: written down, the window stays
    import startup_status
    startup_status.stage("Loading services…")
    ultimate = ultimate_shell()
    if ultimate:                                   # palette before any widget reads TOKENS
        from .ultimate import style as ultimate_style
        from .ultimate.window import theme_setting
        try:
            import settings
            mode = theme_setting(settings.load_app())
        except Exception:
            mode = "light"
        ultimate_style.apply(mode)
        web_window = web_face()
    app = create_app()
    if ultimate:
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon())                 # Crownlab: name in text only, no logo
        set_lang("en")
        app.setLayoutDirection(Qt.LeftToRight)
        from .ultimate.window import UltimateWindow
        from functools import partial
        MainWindow = partial(web_window or UltimateWindow, theme=mode)
    else:
        from .window import MainWindow
    startup_status.stage("Loading card database…")
    try:
        from royale import card_intel
        card_intel.cards()
    except Exception as e:                         # the Cards page says what is wrong; the window still opens
        start_log(f"card database: {type(e).__name__}: {e}")
    api = Api(port)
    try:
        import settings
        show_intro = (not ultimate) and settings.load_app().get("intro", not theme.LIGHT) is not False
    except Exception:
        show_intro = True
    if not show_intro:
        startup_status.stage("Initializing AI engines…")
        try:
            win = MainWindow(api, pipe)
        except Exception as e:
            path = start_log(traceback.format_exc())
            startup_status.failed(f"The window could not be built: {type(e).__name__}: {e}", path)
            raise
        startup_status.stage("Preparing workspace…")
        win.show()
        win.start()
        if not hasattr(win, "bridge"):              # the Qt face is drawn now; the web face says ready from its page
            startup_status.ready()
    else:
        from PySide6.QtCore import QPropertyAnimation
        from .components.intro import Intro
        intro = Intro()
        intro.start()
        holder = {}

        def build():
            try:
                holder["win"] = MainWindow(api, pipe)
            except Exception:           # without this the intro would play forever, with no word why
                path = start_log(traceback.format_exc())
                from PySide6.QtWidgets import QMessageBox
                intro.hide()
                QMessageBox.critical(None, "Clash Farmer", f"{traceback.format_exc(limit=-1)}\n{path}")
                app.exit(1)
                return
            intro.mark_ready()

        def reveal():
            win = holder["win"]
            win.setWindowOpacity(0.0)
            win.show()
            win.raise_()
            win.activateWindow()
            fade = QPropertyAnimation(win, b"windowOpacity", win)
            fade.setDuration(420)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.start()
            win._fade_in = fade
            intro.deleteLater()
            win.start()
        intro.finished.connect(reveal)
        QTimer.singleShot(120, build)   # let the first intro frames render before the heavy build
    code = app.exec()
    if pipe is not None:
        try: pipe.send(-1)
        except (OSError, EOFError): pass
    return code


if __name__ == "__main__":
    # standalone: python -m qt_ui.app <port>  (connect to an already running bot server)
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    run_qt(int(sys.argv[1]) if len(sys.argv) > 1 else 5077)
