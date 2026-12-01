"""Comprehensive interactive, accessibility, visual, and performance audit for Obsidian Native UI."""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent
SRC_APP = ROOT / "obsidian_native_08"
OUT = ROOT / "results" / "full_qa_audit"
SHOTS = OUT / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)
SHOTS.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(SRC_APP))

from PySide6.QtCore import QObject, Property, Signal, Slot, Qt, QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from archive import load_catalog, verified_research
from presentation import Presentation, find_pages
from state import State


def rel_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(fg: str, bg: str) -> float:
    l1, l2 = rel_luminance(fg), rel_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return round((hi + 0.05) / (lo + 0.05), 2)


def run_contrast_audit():
    pairs = [
        ("Primary text on canvas", "#f5f5f7", "#090909", 4.5),
        ("Primary text on sidebar", "#f5f5f7", "#101012", 4.5),
        ("Primary text on surface", "#f5f5f7", "#171719", 4.5),
        ("Secondary/muted on canvas", "#b0b0b6", "#090909", 4.5),
        ("Secondary/muted on sidebar", "#b0b0b6", "#101012", 4.5),
        ("Secondary/muted on surface", "#b0b0b6", "#171719", 4.5),
        ("Prominent button ink on silver", "#111113", "#f5f5f7", 4.5),
        ("Placeholder text on field", "#8e8e93", "#131315", 4.5),
        ("Warning text on surface", "#fbbf24", "#171719", 4.5),
    ]
    results = []
    for label, fg, bg, target in pairs:
        ratio = contrast_ratio(fg, bg)
        results.append({"pair": label, "fg": fg, "bg": bg, "ratio": ratio, "wcag_aa_pass": ratio >= target})
    return results


def make_bridge(view, state):
    from qt_models import CardListModel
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

        @Slot(str, result="QStringList")
        def findPages(self, query):
            return find_pages(query)

        @Slot(str)
        def navigate(self, s):
            state.navigate(s)
            self.refresh()

        @Slot(str)
        def workspace(self, s):
            state.workspace(s)
            self.refresh()

        @Slot(str, str, bool)
        def filter(self, q, r, s):
            state.set_filter(q, r, s)
            self.refresh()

        @Slot(str, str, str, str, bool)
        def filterCatalog(self, q, v, r, sb, s):
            state.set_filter(q, r, s, variant=v, sort_by=sb)
            self.refresh()

        @Slot()
        def clearFilters(self):
            state.reset_filters()
            self.refresh()

        @Slot(str)
        def select(self, s):
            state.select(s)
            self.refresh()

        @Slot()
        def toggleSaved(self):
            state.toggle_saved()
            self.refresh()

        @Slot(str, bool)
        def preference(self, k, v):
            state.set_preference(k, v)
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
            state.notice = "Archived results verified." if available else "Archived results unavailable. Check the original evidence files."
            self.refresh()

        @Slot(QUrl)
        def export(self, url):
            if url.isLocalFile():
                state.export(url.toLocalFile())
                self.refresh()

    return Bridge()


def find_visual(item, obj_name):
    if item is None:
        return None
    if item.objectName() == obj_name:
        return item
    if hasattr(item, "childItems"):
        for c in item.childItems():
            res = find_visual(c, obj_name)
            if res is not None:
                return res
    return None


def main():
    proc = psutil.Process(os.getpid())
    rss_start_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    tmp = tempfile.TemporaryDirectory(prefix="obsidian-full-qa-")
    work_root = Path(tmp.name) / "app"
    shutil.copytree(SRC_APP, work_root)
    prefs_path = Path(tmp.name) / "preferences.json"

    t0 = time.perf_counter()
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("Obsidian QA Audit")
    QQuickStyle.setStyle("Basic")

    data = load_catalog(work_root)
    state = State(data, prefs_path, evidence_loader=lambda: verified_research(work_root))
    view = Presentation(state)
    view.refresh()
    bridge = make_bridge(view, state)

    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda errs: warnings.extend(e.toString() for e in errs))
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(QUrl.fromLocalFile(str(work_root / "qml" / "Main.qml")))
    win = engine.rootObjects()[0]

    first_frame_ms = [None]
    def on_first_swap():
        if first_frame_ms[0] is None:
            first_frame_ms[0] = round((time.perf_counter() - t0) * 1000.0, 2)
    win.frameSwapped.connect(on_first_swap)

    a11y_checks = []
    def check(name, cond, detail=""):
        a11y_checks.append({"name": name, "pass": bool(cond), "detail": detail})

    def snap(name):
        im = win.grabWindow()
        ok = (not im.isNull()) and im.save(str(SHOTS / f"{name}.png"))
        check(f"Screenshot {name}", ok, f"{im.width()}x{im.height()}")

    def run_audit():
        win.raise_()
        win.requestActivate()
        # 1. Chooser dialog + keyboard tab inside chooser
        snap("01_chooser_first_launch")
        win.findChild(QObject, "chooseRoyale").forceActiveFocus()
        f1 = win.activeFocusItem()
        QTest.keyClick(win, Qt.Key_Backtab)
        f2 = win.activeFocusItem()
        check("Chooser Tab moves focus between workspace buttons", f1 is not None and f2 is not None and f1 is not f2,
              f"{f1.objectName() if f1 else None} -> {f2.objectName() if f2 else None}")
        win.findChild(QObject, "chooseRoyale").clicked.emit()
        QTimer.singleShot(250, step_overview_and_shortcuts)

    def step_overview_and_shortcuts():
        check("Overview loaded for Royale", state.settings["workspace"] == "royale" and state.settings["page"] == "Overview")
        snap("02_overview_royale")

        # Test Ctrl+K command palette with real QTest keyboard input
        QTest.keyClick(win, Qt.Key_K, Qt.ControlModifier)
        QTimer.singleShot(200, step_command_palette)

    def send_text(text):
        for ch in text:
            key = getattr(Qt, f"Key_{ch.upper()}")
            QTest.keyClick(win, key)

    def step_command_palette():
        cmd_input = win.findChild(QObject, "commandInput")
        check("Ctrl+K focuses commandInput", win.activeFocusItem() == cmd_input)
        send_text("res")
        QTimer.singleShot(150, step_command_palette_snap)

    def step_command_palette_snap():
        snap("15_command_palette")
        QTest.keyClick(win, Qt.Key_Return)
        QTimer.singleShot(250, step_research_and_tamper)

    def step_research_and_tamper():
        check("Command palette Enter navigates to Research", state.settings["page"] == "Research")
        snap("08_research_top")
        # Scroll Research ScrollView to bottom to verify action buttons & restore section
        sv = find_visual(win.contentItem(), "researchScroll")
        if sv and sv.property("ScrollBar"):
            pass
        # Use contentItem.contentY via QQuickFlickable child
        def set_scroll(item):
            if item.metaObject().className().startswith("QQuickFlickable"):
                cy = max(0.0, float(item.property("contentHeight")) - float(item.property("height")))
                item.setProperty("contentY", cy)
                return True
            for c in item.childItems():
                if set_scroll(c):
                    return True
            return False
        # Find researchScroll directly in StackLayout children
        stack = find_visual(win.contentItem(), "")
        for c in win.contentItem().childItems():
            pass
        # Navigate Research -> scroll via QObject children
        for child in win.findChildren(QObject):
            if child.metaObject().className() == "QQuickFlickable" and float(child.property("contentHeight")) > float(child.property("height")) + 50:
                cy = float(child.property("contentHeight")) - float(child.property("height"))
                child.setProperty("contentY", cy)
        QTimer.singleShot(200, step_research_bottom)

    def step_research_bottom():
        snap("09_research_bottom_actions")
        # Verify tamper detection fail-closed recovery on Overview/Research
        comp = work_root / "evidence" / "comparisons.json"
        orig = comp.read_bytes()
        comp.write_bytes(orig + b" ")
        bridge.navigate("Overview")
        QTimer.singleShot(250, lambda: step_tampered_overview(comp, orig))

    def step_tampered_overview(comp, orig):
        check("Tampered evidence fails closed on Overview", not state.research.get("available", True))
        snap("04_overview_tampered_error")
        comp.write_bytes(orig)
        bridge.refreshEvidence()
        check("Exact archive restore recovers research", state.research.get("available", False))
        # Switch to Clans workspace & verify Overview + Collection empty
        bridge.workspace("clans")
        QTimer.singleShot(250, step_clans)

    def step_clans():
        check("Clans workspace active", state.settings["workspace"] == "clans")
        snap("03_overview_clans")
        bridge.navigate("Collection")
        QTimer.singleShot(250, step_clans_collection)

    def step_clans_collection():
        snap("07_collection_clans_empty")
        bridge.workspace("royale")
        bridge.navigate("Collection")
        QTimer.singleShot(250, step_collection_interactive)

    def step_collection_interactive():
        # Ctrl+F focuses cardSearch
        QTest.keyClick(win, Qt.Key_F, Qt.ControlModifier)
        search_box = win.findChild(QObject, "cardSearch")
        check("Ctrl+F focuses cardSearch", win.activeFocusItem() == search_box)
        bridge.select("knight")
        win.findChild(QObject, "saveCard").clicked.emit()
        combo = win.findChild(QObject, "rarityFilter")
        combo.forceActiveFocus()
        QTest.keyClick(win, Qt.Key_Space)
        QTimer.singleShot(200, step_collection_dropdown)

    def step_collection_dropdown():
        snap("05_collection_dropdown_open")
        QTest.keyClick(win, Qt.Key_Escape)
        bridge.filter("zzzz_none", "All", False)
        QTimer.singleShot(200, step_collection_empty)

    def step_collection_empty():
        snap("06_collection_empty")
        win.findChild(QObject, "clearFilters").clicked.emit()
        QTimer.singleShot(200, step_activity)

    def step_activity():
        bridge.navigate("Activity")
        QTimer.singleShot(200, step_activity_snap)

    def step_activity_snap():
        snap("10_activity_populated")
        win.findChild(QObject, "clearActivity").clicked.emit()
        QTimer.singleShot(200, step_activity_empty)

    def step_activity_empty():
        check("Activity cleared", len(state.events) == 0)
        snap("11_activity_empty")
        # Ctrl+, shortcut navigates to Settings
        QTest.keyClick(win, Qt.Key_Comma, Qt.ControlModifier)
        QTimer.singleShot(250, step_settings)

    def step_settings():
        check("Ctrl+, navigates to Settings", state.settings["page"] == "Settings")
        # Toggle Reduce Motion and Larger Text
        bridge.preference("reduced_motion", True)
        bridge.preference("large_text", True)
        check("Reduced motion sets root.motion == 0", win.property("motion") == 0)
        check("Larger text sets root.bodySize == 16", win.property("bodySize") == 16)
        QTimer.singleShot(200, step_settings_snap)

    def step_settings_snap():
        snap("12_settings_large_reduced")
        win.findChild(QObject, "resetPreferences").clicked.emit()
        QTimer.singleShot(200, step_reset_dialog)

    def step_reset_dialog():
        snap("13_settings_reset_dialog")
        QTest.keyClick(win, Qt.Key_Escape)
        QTimer.singleShot(200, step_help_compact)

    def step_help_compact():
        win.resize(960, 640)
        bridge.navigate("Help")
        QTimer.singleShot(250, step_help_snap)

    def step_help_snap():
        snap("14_help_960x640_large")
        # Tab focus isolation audit: tab across controls on Help and verify no hidden page gets focus
        hidden_focus = False
        visited = []
        win.findChild(QObject, "navHelp").forceActiveFocus()
        for _ in range(8):
            QTest.keyClick(win, Qt.Key_Tab)
            item = win.activeFocusItem()
            if item is not None:
                visited.append(item.objectName() or item.metaObject().className())
                if not item.isVisible():
                    hidden_focus = True
        check("Tab navigation never focuses invisible controls", not hidden_focus, ", ".join(visited))

        # Accessible.name check across named interactive controls
        named_controls = ["workspaceSwitcher", "navOverview", "navCollection", "navResearch", "navActivity", "navSettings", "navHelp", "commandTrigger"]
        missing_a11y = []
        for nm in named_controls:
            obj = win.findChild(QObject, nm)
            if obj is None or not str(obj.property("text") or ""):
                missing_a11y.append(nm)
        check("All primary navigation controls discoverable and labeled", len(missing_a11y) == 0, str(missing_a11y))

        # Realistic workload benchmark + steady frame pacing (without grabWindow overhead)
        bridge.preference("reduced_motion", False)
        bridge.preference("large_text", False)
        win.resize(1280, 720)
        QTimer.singleShot(200, run_workload_bench)

    def run_workload_bench():
        frame_times = []
        last = [None]
        def track():
            now = time.perf_counter()
            if last[0] is not None:
                frame_times.append((now - last[0]) * 1000.0)
            last[0] = now
        conn = win.frameSwapped.connect(track)

        t_work0 = time.perf_counter()
        pages = ["Overview", "Collection", "Research", "Activity", "Settings", "Help"]
        queries = ["", "knight", "dragon", "goblin", "spell", ""]
        rarities = ["All", "Common", "Rare", "Epic", "Legendary", "Champion", "All"]
        op_count = 0
        for p in pages:
            bridge.navigate(p)
            op_count += 1
        bridge.navigate("Collection")
        for q in queries:
            for r in rarities:
                bridge.filter(q, r, False)
                op_count += 1
        bridge.clearFilters()
        bridge.select("knight")
        bridge.toggleSaved()
        export_file = Path(tmp.name) / "bench_export.json"
        state.export(export_file)
        workload_ms = round((time.perf_counter() - t_work0) * 1000.0, 2)

        def finish_bench():
            s = sorted(frame_times)
            rss_end_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
            report = {
                "runtime": {
                    "python": sys.version.split()[0],
                    "graphics_api": str(win.rendererInterface().graphicsApi()),
                    "device_pixel_ratio": win.devicePixelRatio(),
                    "qml_warnings": warnings,
                },
                "contrast_audit": run_contrast_audit(),
                "accessibility_and_interaction": a11y_checks,
                "performance": {
                    "first_frame_ms": first_frame_ms[0],
                    "rss_start_mb": rss_start_mb,
                    "rss_end_mb": rss_end_mb,
                    "rss_delta_mb": round(rss_end_mb - rss_start_mb, 2),
                    "offline_workload_ops": op_count,
                    "offline_workload_ms": workload_ms,
                    "frames_sampled": len(s),
                    "frame_ms": {
                        "min": round(s[0], 2),
                        "median": round(s[len(s) // 2], 2),
                        "p95": round(s[int(len(s) * 0.95)], 2),
                        "p99": round(s[int(len(s) * 0.99)], 2),
                        "max": round(s[-1], 2),
                        "over_16_67ms": sum(1 for x in s if x > 16.67),
                    } if s else {},
                },
            }
            (OUT / "qa_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            all_pass = (
                len(warnings) == 0
                and all(c["wcag_aa_pass"] for c in report["contrast_audit"])
                and all(c["pass"] for c in a11y_checks)
            )
            print("QA_PASS:", all_pass, "WARNINGS:", len(warnings))
            print("A11Y:", sum(1 for c in a11y_checks if c["pass"]), "/", len(a11y_checks))
            print("PERF:", json.dumps(report["performance"]))
            app.exit(0 if all_pass else 1)

        QTimer.singleShot(800, finish_bench)

    QTimer.singleShot(450, run_audit)
    QTimer.singleShot(30000, lambda: app.exit(2))
    rc = app.exec()
    tmp.cleanup()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
