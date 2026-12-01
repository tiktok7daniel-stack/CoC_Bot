"""Compare Direct3D11 hardware vs Software Offscreen startup, frame pacing, memory, and workload speed."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = ROOT / "obsidian_native_08"
OUT = ROOT / "results" / "perf_compare.json"


def _worker(mode: str):
    import psutil
    sys.path.insert(0, str(APP))
    from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from archive import load_catalog, verified_research
    from presentation import Presentation, find_pages
    from state import State

    proc = psutil.Process(os.getpid())
    rss_before_qt_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    t0 = time.perf_counter()
    app = QGuiApplication(sys.argv[:1])
    QQuickStyle.setStyle("Basic")
    td = tempfile.TemporaryDirectory(prefix="obsidian-perf-")
    data = load_catalog(APP)
    state = State(data, Path(td.name) / "preferences.json", evidence_loader=lambda: verified_research(APP))
    view = Presentation(state)
    view.refresh()

    class Bridge(QObject):
        changed = Signal()
        cardsChanged = Signal()
        def refresh(self):
            a, b = view.refresh()
            if a: self.changed.emit()
            if b: self.cardsChanged.emit()
        @Property("QVariantMap", notify=changed)
        def snapshot(self): return view.snapshot
        @Property("QVariantList", notify=cardsChanged)
        def cards(self): return view.cards
        @Slot(str, result="QStringList")
        def findPages(self, query): return find_pages(query)
        @Slot(str)
        def navigate(self, s): state.navigate(s); self.refresh()
        @Slot(str)
        def workspace(self, s): state.workspace(s); self.refresh()
        @Slot(str, str, bool)
        def filter(self, q, r, s): state.set_filter(q, r, s); self.refresh()
        @Slot()
        def clearFilters(self): state.reset_filters(); self.refresh()
        @Slot(str)
        def select(self, s): state.select(s); self.refresh()
        @Slot()
        def toggleSaved(self): state.toggle_saved(); self.refresh()

    bridge = Bridge()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(QUrl.fromLocalFile(str(APP / "qml" / "Main.qml")))
    win = engine.rootObjects()[0]

    first_frame_ms = [None]
    frame_times = []
    last_swap = [None]
    animating = [False]

    def on_swap():
        now = time.perf_counter()
        if first_frame_ms[0] is None:
            first_frame_ms[0] = round((now - t0) * 1000.0, 2)
        if animating[0]:
            if last_swap[0] is not None:
                frame_times.append((now - last_swap[0]) * 1000.0)
            last_swap[0] = now

    win.frameSwapped.connect(on_swap)

    def run_workload():
        rss_loaded_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
        bridge.workspace("royale")
        animating[0] = True
        pages = ["Overview", "Collection", "Research", "Activity", "Settings", "Help"]
        queries = ["", "knight", "dragon", "goblin", "spell", "archer", ""]
        rarities = ["All", "Common", "Rare", "Epic", "Legendary", "Champion", "All"]

        t_w0 = time.perf_counter()
        ops = 0
        for p in pages * 2:
            bridge.navigate(p)
            ops += 1
        bridge.navigate("Collection")
        for q in queries:
            for r in rarities:
                bridge.filter(q, r, False)
                ops += 1
        bridge.clearFilters()
        for cid in ("knight", "archers", "arrows", "balloon", "knight"):
            bridge.select(cid)
            bridge.toggleSaved()
            ops += 2
        bridge.workspace("clans")
        bridge.workspace("royale")
        state.export(Path(td.name) / "export.json")
        ops += 3
        workload_ms = round((time.perf_counter() - t_w0) * 1000.0, 2)

        # Drive smooth page transitions for 1.2s to collect steady frame pacing
        seq = iter(["Collection", "Research", "Activity", "Settings", "Help", "Overview"])
        def next_nav():
            try:
                bridge.navigate(next(seq))
                QTimer.singleShot(200, next_nav)
            except StopIteration:
                QTimer.singleShot(250, finish)

        def finish():
            rss_end_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
            s = sorted(frame_times)
            res = {
                "mode": mode,
                "graphics_api": str(win.rendererInterface().graphicsApi()),
                "device_pixel_ratio": win.devicePixelRatio(),
                "first_frame_ms": first_frame_ms[0],
                "rss_before_qt_mb": rss_before_qt_mb,
                "rss_loaded_mb": rss_loaded_mb,
                "rss_after_workload_mb": rss_end_mb,
                "workload_ops": ops,
                "workload_ms": workload_ms,
                "ops_per_sec": round(ops / (workload_ms / 1000.0), 1) if workload_ms > 0 else None,
                "frames_sampled": len(s),
                "frame_ms": {
                    "min": round(s[0], 2),
                    "median": round(s[len(s) // 2], 2),
                    "p95": round(s[int(len(s) * 0.95)], 2),
                    "max": round(s[-1], 2),
                    "over_16_67ms": sum(1 for x in s if x > 16.67),
                } if s else {},
            }
            print("RESULT_JSON:" + json.dumps(res))
            app.quit()

        QTimer.singleShot(150, next_nav)

    QTimer.singleShot(350, run_workload)
    QTimer.singleShot(15000, app.quit)
    rc = app.exec()
    td.cleanup()
    return rc


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        return _worker(sys.argv[2])

    results = {}
    for mode, extra_env in [
        ("desktop-d3d11", {}),
        ("offscreen-software", {"QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"}),
    ]:
        env = dict(os.environ)
        env.update(extra_env)
        proc = subprocess.run([sys.executable, __file__, "--worker", mode], capture_output=True, text=True, env=env, timeout=30)
        parsed = None
        for line in proc.stdout.splitlines():
            if line.startswith("RESULT_JSON:"):
                parsed = json.loads(line.split("RESULT_JSON:", 1)[1])
        results[mode] = parsed or {"returncode": proc.returncode, "stderr": proc.stderr[-400:]}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
