"""Sustained startup, animation, memory, resizing, and endurance test for standalone Obsidian UI."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import psutil

OBS_ROOT = Path(__file__).resolve().parent
APP_ROOT = OBS_ROOT / "obsidian_native_08"
OUT = OBS_ROOT / "results" / "endurance_report.json"
sys.path.insert(0, str(OBS_ROOT))

from PySide6.QtCore import QTimer, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from standalone_launcher import _build_bridge, create_standalone_context  # noqa: E402


def main():
    proc = psutil.Process(os.getpid())
    rss_init_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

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
    frame_times = []
    last_swap = [None]
    active = [False]

    def on_swap():
        now = time.perf_counter()
        if first_frame_ms[0] is None:
            first_frame_ms[0] = round((now - t0) * 1000.0, 2)
        if active[0]:
            if last_swap[0] is not None:
                frame_times.append((now - last_swap[0]) * 1000.0)
            last_swap[0] = now

    win.frameSwapped.connect(on_swap)

    pages = ["Overview", "Collection", "Research", "Activity", "Settings", "Help"]
    sizes = [(1440, 900), (1280, 720), (960, 640), (1600, 900)]
    rarities = ["All", "Common", "Rare", "Epic", "Legendary", "Champion"]
    queries = ["", "knight", "dragon", "goblin", "spell", "zap"]
    rss_samples = []
    cycles_done = [0]
    total_cycles = 240
    t_start_endurance = [None]

    def start():
        bridge.workspace("royale")
        active[0] = True
        t_start_endurance[0] = time.perf_counter()
        rss_samples.append({"cycle": 0, "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2)})
        QTimer.singleShot(25, step)

    def step():
        i = cycles_done[0]
        if i >= total_cycles:
            finish()
            return
        if i % 24 == 0:
            w, h = sizes[(i // 24) % len(sizes)]
            win.resize(w, h)
        if i % 12 == 0:
            bridge.preference("reduced_motion", (i // 12) % 2 == 1)
            bridge.preference("large_text", (i // 24) % 2 == 1)
        bridge.navigate(pages[i % len(pages)])
        if pages[i % len(pages)] == "Collection":
            bridge.filter(queries[i % len(queries)], rarities[i % len(rarities)], (i % 5) == 0)
            if ctx["presentation"].cards:
                bridge.select(ctx["presentation"].cards[0]["id"])
                bridge.toggleSaved()
        if i in (60, 120, 180, 239):
            rss_samples.append({"cycle": i + 1, "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2)})
        cycles_done[0] = i + 1
        QTimer.singleShot(25, step)

    def finish():
        elapsed_s = round(time.perf_counter() - t_start_endurance[0], 2)
        rss_end_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
        s = sorted(frame_times)
        mid_rss = rss_samples[2]["rss_mb"] if len(rss_samples) > 2 else rss_end_mb
        growth_after_warmup_mb = round(rss_end_mb - mid_rss, 2)
        report = {
            "status": "PASS" if (not warnings and cycles_done[0] == total_cycles) else "FAIL",
            "cycles": cycles_done[0],
            "elapsed_seconds": elapsed_s,
            "graphics_api": str(win.rendererInterface().graphicsApi()),
            "first_frame_ms": first_frame_ms[0],
            "rss_init_mb": rss_init_mb,
            "rss_end_mb": rss_end_mb,
            "rss_samples": rss_samples,
            "rss_growth_second_half_mb": growth_after_warmup_mb,
            "frames_sampled": len(s),
            "frame_ms": {
                "min": round(s[0], 2),
                "median": round(s[len(s) // 2], 2),
                "p95": round(s[int(len(s) * 0.95)], 2),
                "max": round(s[-1], 2),
                "over_16_67ms": sum(1 for x in s if x > 16.67),
            } if s else {},
            "warnings": warnings,
        }
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        app.exit(0 if report["status"] == "PASS" else 1)

    QTimer.singleShot(350, start)
    QTimer.singleShot(35000, lambda: app.exit(2))
    rc = app.exec()
    ctx["temp_dir"].cleanup()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
