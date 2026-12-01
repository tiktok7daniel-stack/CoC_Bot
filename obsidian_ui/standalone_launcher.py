"""Optional standalone Obsidian launcher with read-only research data and mocked service interfaces.

Preserves the existing PySide6 Widgets application (src/qt_ui/) as the repository default.
Never connects to ADB, emulators, live gameplay, or production bot configs/QSettings.
"""
import argparse
import hashlib
import json
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = Path(__file__).resolve().parent / "obsidian_native_08"
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from archive import load_catalog, verified_research  # noqa: E402
from presentation import Presentation, find_pages  # noqa: E402
from state import State  # noqa: E402


class LiveAutomationDisabledError(RuntimeError):
    """Raised if any caller attempts live bot or emulator control in standalone mode."""


class MockBotService:
    """Read-only mocked bot service interface for standalone Obsidian UI."""

    def status(self) -> Dict[str, Any]:
        return {
            "mode": "OFFLINE_MOCK",
            "connected": False,
            "live_automation": False,
            "emulator": "none",
            "message": "Standalone read-only mode; live bot services mocked.",
        }

    def start_bot(self, *_args: Any, **_kwargs: Any) -> None:
        raise LiveAutomationDisabledError("Live gameplay automation is disabled in standalone Obsidian mode.")

    def connect_adb(self, *_args: Any, **_kwargs: Any) -> None:
        raise LiveAutomationDisabledError("ADB/emulator connections are disabled in standalone Obsidian mode.")

    def send_input(self, *_args: Any, **_kwargs: Any) -> None:
        raise LiveAutomationDisabledError("Input injection is disabled in standalone Obsidian mode.")


class MockCatalogService:
    """Read-only catalog provider backed by verified local placeholder catalog.json."""

    def __init__(self, app_root: Path = APP_ROOT):
        self.app_root = Path(app_root)
        self._catalog = load_catalog(self.app_root)

    def get_catalog(self) -> Dict[str, Any]:
        return deepcopy(self._catalog)


class MockResearchService:
    """Read-only SHA-256-verified historical evidence provider."""

    def __init__(self, app_root: Path = APP_ROOT):
        self.app_root = Path(app_root)

    def load_verified(self):
        return verified_research(self.app_root)


def create_standalone_context(
    settings_path: Optional[Path] = None,
    *,
    ephemeral: bool = False,
    app_root: Path = APP_ROOT,
):
    """Build isolated read-only service mocks, State, and Presentation without touching production."""
    temp_dir = tempfile.TemporaryDirectory(prefix="obsidian-standalone-") if ephemeral else None
    if temp_dir is not None:
        resolved_settings = Path(temp_dir.name) / "preferences.json"
    elif settings_path is not None:
        resolved_settings = Path(settings_path)
    else:
        from PySide6.QtCore import QStandardPaths
        base = Path(QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))
        resolved_settings = base / "preferences.json"

    bot_service = MockBotService()
    catalog_service = MockCatalogService(app_root)
    research_service = MockResearchService(app_root)

    data = catalog_service.get_catalog()
    state = State(data, resolved_settings, evidence_loader=research_service.load_verified)
    presentation = Presentation(state)
    presentation.refresh()
    return {
        "temp_dir": temp_dir,
        "settings_path": resolved_settings,
        "bot_service": bot_service,
        "catalog_service": catalog_service,
        "research_service": research_service,
        "state": state,
        "presentation": presentation,
    }


def _build_bridge(ctx: Dict[str, Any]):
    from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl
    from qt_models import CardListModel

    state: State = ctx["state"]
    view: Presentation = ctx["presentation"]
    bot_service: MockBotService = ctx["bot_service"]
    card_model = CardListModel()
    card_model.sync(view.cards)

    class Bridge(QObject):
        changed = Signal()
        cardsChanged = Signal()

        def refresh(self):
            a, b = view.refresh()
            if a:
                self.changed.emit()
            if b:
                card_model.sync(view.cards)
                self.cardsChanged.emit()

        @Property("QVariantMap", notify=changed)
        def snapshot(self):
            return view.snapshot

        @Property("QVariantList", notify=cardsChanged)
        def cards(self):
            return view.cards

        @Property(QObject, constant=True)
        def cardModel(self):
            return card_model

        @Property("QStringList", constant=True)
        def rarities(self):
            return view.rarities

        @Property("QStringList", constant=True)
        def variants(self):
            return view.variants

        @Property("QStringList", constant=True)
        def sorts(self):
            return view.sorts

        @Slot(int, result=str)
        def cardIdAt(self, row):
            return card_model.card_id_at(row)

        @Property("QVariantMap", constant=True)
        def serviceStatus(self):
            return bot_service.status()

        @Slot(str, result="QStringList")
        def findPages(self, query):
            return find_pages(query)

        @Slot(str)
        def navigate(self, page):
            state.navigate(page)
            self.refresh()

        @Slot(str)
        def workspace(self, key):
            state.workspace(key)
            self.refresh()

        @Slot(str, str, bool)
        def filter(self, query, rarity, saved):
            state.set_filter(query, rarity, saved)
            self.refresh()

        @Slot(str, str, str, str, bool)
        def filterCatalog(self, query, variant, rarity, sort_by, saved):
            state.set_filter(query, rarity, saved, variant=variant, sort_by=sort_by)
            self.refresh()

        @Slot()
        def clearFilters(self):
            state.reset_filters()
            self.refresh()

        @Slot(str)
        def select(self, card_id):
            state.select(card_id)
            self.refresh()

        @Slot()
        def toggleSaved(self):
            state.toggle_saved()
            self.refresh()

        @Slot(str, bool)
        def preference(self, key, value):
            state.set_preference(key, value)
            self.refresh()

        @Slot()
        def reset(self):
            state.reset()
            self.refresh()

        @Slot()
        def clearActivity(self):
            state.events.clear()
            self.refresh()

        @Slot()
        def refreshEvidence(self):
            available = state.refresh_evidence()
            state.notice = (
                "Archived results verified."
                if available
                else "Archived results unavailable. Check the original evidence files."
            )
            self.refresh()

        @Slot(QUrl)
        def export(self, url):
            if url.isLocalFile():
                state.export(url.toLocalFile())
                self.refresh()

    return Bridge()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Launch the optional standalone Obsidian QML workspace (read-only research & mocked services)."
    )
    parser.add_argument("--ephemeral", action="store_true", help="Store preferences in a temporary directory")
    parser.add_argument("--settings", type=Path, help="Custom preferences JSON path")
    parser.add_argument("--smoke", action="store_true", help="Run non-interactive smoke self-check and exit")
    parser.add_argument("--report", type=Path, help="Write JSON smoke report")
    parser.add_argument("--width", type=int, default=1440, help="Initial window width (default: 1440)")
    parser.add_argument("--height", type=int, default=900, help="Initial window height (default: 900)")
    args = parser.parse_args(argv)

    try:
        from PySide6.QtCore import QTimer, QUrl
        from PySide6.QtGui import QGuiApplication, QIcon
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuickControls2 import QQuickStyle
    except ImportError as exc:
        print(f"Qt runtime unavailable: {exc}", file=sys.stderr)
        return 2

    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("Clash Farmer Obsidian")
    app.setOrganizationName("Clash Farmer Research")
    icon_path = Path(__file__).resolve().parent / "Clash_Farmer.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    QQuickStyle.setStyle("Basic")

    ctx = create_standalone_context(args.settings, ephemeral=args.ephemeral or args.smoke)
    bridge = _build_bridge(ctx)
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda errs: warnings.extend(e.toString() for e in errs))
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(QUrl.fromLocalFile(str(APP_ROOT / "qml" / "Main.qml")))

    if not engine.rootObjects():
        if ctx["temp_dir"] is not None:
            ctx["temp_dir"].cleanup()
        return 1

    win = engine.rootObjects()[0]
    win.resize(max(960, args.width), max(640, args.height))

    report = {
        "status": "FAIL",
        "service": ctx["bot_service"].status(),
        "graphics_api": str(win.rendererInterface().graphicsApi()),
        "device_pixel_ratio": win.devicePixelRatio(),
        "warnings": warnings,
    }

    if args.smoke:
        def run_smoke():
            bridge.workspace("royale")
            bridge.navigate("Collection")
            bridge.select("knight")
            bridge.navigate("Research")
            bridge.navigate("Settings")
            bridge.navigate("Overview")
            report["workspace"] = ctx["state"].settings["workspace"]
            report["cards_loaded"] = len(ctx["presentation"].cards)
            report["expected_cards"] = len(ctx["state"].cards)
            report["research_available"] = ctx["state"].research.get("available", False)
            report["status"] = "PASS" if (not warnings and report["cards_loaded"] == report["expected_cards"] and report["cards_loaded"] > 0 and report["research_available"]) else "FAIL"
            if args.report:
                args.report.parent.mkdir(parents=True, exist_ok=True)
                args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            app.exit(0 if report["status"] == "PASS" else 1)

        QTimer.singleShot(350, run_smoke)
        QTimer.singleShot(15000, lambda: app.exit(1))

    rc = app.exec()
    if ctx["temp_dir"] is not None:
        ctx["temp_dir"].cleanup()
    if warnings:
        print("\n".join(warnings), file=sys.stderr)
        return 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
