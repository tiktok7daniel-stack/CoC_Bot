"""Long-duration stability soak test (~35s, 1,000+ cycles) for standalone Obsidian UI."""
import gc
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import psutil

OBS_ROOT = Path(__file__).resolve().parent
APP_ROOT = OBS_ROOT / "obsidian_native_08"
OUT = OBS_ROOT / "results" / "long_soak_report.json"
sys.path.insert(0, str(OBS_ROOT))

from PySide6.QtCore import QTimer, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from standalone_launcher import _build_bridge, create_standalone_context  # noqa: E402


def _qstats(arr):
    if not arr:
        return {}
    s = sorted(arr)
    return {
        "frames": len(s),
        "min_ms": round(s[0], 2),
        "median_ms": round(s[len(s) // 2], 2),
        "p95_ms": round(s[int(len(s) * 0.95)], 2),
        "p99_ms": round(s[int(len(s) * 0.99)], 2),
        "max_ms": round(s[-1], 2),
        "over_16_67ms": sum(1 for x in s if x > 16.67),
    }


def main():
    proc = psutil.Process(os.getpid())
    rss_pre_qt_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

    t0 = time.perf_counter()
    app = QGuiApplication(sys.argv[:1])
    QQuickStyle.setStyle("Basic")

    ctx = create_standalone_context(ephemeral=True)
    bridge = _build_bridge(ctx)
    engine = QQmlApplicationEngine()
    warnings = []
    engine.warnings.connect(lambda errs: warnings.extend(e.toString() for e in errs))
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(QUrl.fromLocalFile(str(APP_ROOT / "qml" / "Main.qml")))
    win = engine.rootObjects()[0]

    first_frame_ms = [None]
    epochs = {"early": [], "middle": [], "late": []}
    cur_epoch = ["warmup"]
    last_swap = [None]

    def on_swap():
        now = time.perf_counter()
        if first_frame_ms[0] is None:
            first_frame_ms[0] = round((now - t0) * 1000.0, 2)
        if cur_epoch[0] in epochs:
            if last_swap[0] is not None:
                epochs[cur_epoch[0]].append((now - last_swap[0]) * 1000.0)
            last_swap[0] = now

    win.frameSwapped.connect(on_swap)

    pages = ["Overview", "Collection", "Research", "Activity", "Settings", "Help"]
    sizes = [(1440, 900), (1280, 720), (960, 640), (1600, 900), (1120, 700)]
    rarities = ["All", "Common", "Rare", "Epic", "Legendary", "Champion"]
    queries = ["", "knight", "dragon", "goblin", "spell", "zap", "archer"]
    total_cycles = 1000
    interval_ms = 30
    cycle = [0]
    samples = []
    t_soak0 = [None]
    export_dir = Path(ctx["temp_dir"].name) / "exports"
    export_dir.mkdir(exist_ok=True)
    exports_ok = [0]

    def start():
        bridge.workspace("royale")
        t_soak0[0] = time.perf_counter()
        cur_epoch[0] = "early"
        samples.append({
            "cycle": 0,
            "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
            "gc_objects": len(gc.get_objects()),
        })
        QTimer.singleShot(interval_ms, step)

    def step():
        i = cycle[0]
        if i >= total_cycles:
            finish()
            return
        if i == 333:
            cur_epoch[0] = "middle"
            last_swap[0] = None
        elif i == 666:
            cur_epoch[0] = "late"
            last_swap[0] = None

        if i % 50 == 0 and i > 0:
            w, h = sizes[(i // 50) % len(sizes)]
            win.resize(w, h)
        if i % 40 == 0 and i > 0:
            bridge.preference("reduced_motion", (i // 40) % 2 == 1)
            bridge.preference("large_text", (i // 80) % 2 == 1)

        page = pages[i % len(pages)]
        bridge.navigate(page)
        if page == "Collection":
            bridge.filter(queries[i % len(queries)], rarities[i % len(rarities)], (i % 7) == 0)
            cards = ctx["presentation"].cards
            if cards:
                bridge.select(cards[0]["id"])
                bridge.toggleSaved()
        elif page == "Research" and i % 60 == 2:
            bridge.refreshEvidence()
            if ctx["state"].export(export_dir / f"soak_{i}.json"):
                exports_ok[0] += 1
        elif page == "Activity" and i % 120 == 3:
            bridge.clearActivity()

        if (i + 1) in (200, 400, 600, 800, 1000):
            gc.collect()
            samples.append({
                "cycle": i + 1,
                "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
                "gc_objects": len(gc.get_objects()),
            })
        cycle[0] = i + 1
        QTimer.singleShot(interval_ms, step)

    def finish():
        elapsed_s = round(time.perf_counter() - t_soak0[0], 2)
        rss_end_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
        mid_rss = samples[3]["rss_mb"] if len(samples) > 3 else rss_end_mb
        growth_late_mb = round(rss_end_mb - mid_rss, 2)
        report = {
            "status": "PASS" if (not warnings and cycle[0] == total_cycles and exports_ok[0] > 0) else "FAIL",
            "cycles": cycle[0],
            "elapsed_seconds": elapsed_s,
            "graphics_api": str(win.rendererInterface().graphicsApi()),
            "first_frame_ms": first_frame_ms[0],
            "exports_succeeded": exports_ok[0],
            "rss_pre_qt_mb": rss_pre_qt_mb,
            "rss_end_mb": rss_end_mb,
            "rss_growth_after_600_cycles_mb": growth_late_mb,
            "samples": samples,
            "epoch_frame_pacing": {k: _qstats(v) for k, v in epochs.items()},
            "warnings": warnings,
        }
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        app.exit(0 if report["status"] == "PASS" else 1)

    QTimer.singleShot(400, start)
    QTimer.singleShot(90000, lambda: app.exit(2))
    rc = app.exec()
    ctx["temp_dir"].cleanup()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
