"""Measures an Ultimate window: build time, memory (this process + its children, e.g. Chromium), idle CPU and the
time to switch to every page. Same script for the Qt face and the web face, so the numbers can be compared.

  python scripts/ui_perf.py qt|web OUT.json [--idle 10]
Run from the repository root with PYTHONPATH=src. Offscreen works for both (QT_QPA_PLATFORM=offscreen).
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))


def rss_mb(proc):
    total = proc.memory_info().rss
    for c in proc.children(recursive=True):
        try:
            total += c.memory_info().rss
        except Exception:
            pass
    return round(total / 2 ** 20, 1)


def cpu_seconds(proc):
    t = proc.cpu_times()
    s = t.user + t.system
    for c in proc.children(recursive=True):
        try:
            ct = c.cpu_times()
            s += ct.user + ct.system
        except Exception:
            pass
    return s


def cpu_parts(proc):
    """CPU seconds per process: this one (Python + Qt) and each child (QtWebEngineProcess: renderer, GPU, ...)."""
    out = {}
    for p in [proc, *proc.children(recursive=True)]:
        try:
            t = p.cpu_times()
            name = "python (Qt, bridge)" if p.pid == proc.pid else f"{p.name()} {p.pid}"
            out[name] = t.user + t.system
        except Exception:
            pass
    return out


def pump(app, seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.01)


def main():
    face, out = sys.argv[1], os.path.abspath(sys.argv[2])
    idle = float(sys.argv[sys.argv.index("--idle") + 1]) if "--idle" in sys.argv else 10.0
    import psutil
    proc = psutil.Process()
    os.chdir(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
    if face == "web":                            # Qt WebEngine must be imported before the QApplication exists
        import qt_ui.web.window  # noqa: F401
    from qt_ui.ultimate import style
    style.apply("dark")
    from qt_ui.app import create_app
    from qt_ui.i18n import set_lang
    app = create_app()
    set_lang("en")
    from qt_ui.api import Api
    rss0 = rss_mb(proc)
    t = time.perf_counter()
    if face == "web":
        from qt_ui.web.window import WebWindow as W, PAGES
        keys = [*PAGES[1:], PAGES[0]]           # the page opens on the first one
    else:
        from qt_ui.ultimate.window import UltimateWindow as W, NAV
        keys = [k for k, _, _ in NAV]
    w = W(Api(59999), theme="dark")
    w.resize(1440, 900)
    w.show()
    build = time.perf_counter() - t
    ready = None
    if face == "web":
        ready = w.wait_ready(30)                 # seconds until the page said it is drawn
    pump(app, 2)
    switch = {}
    for k in keys:
        t = time.perf_counter()
        if face == "web":
            switch[k] = w.go_and_wait(k, 10)
        else:
            w.go(k)
            app.processEvents()
            switch[k] = round((time.perf_counter() - t) * 1000, 1)
    pump(app, 8)                                 # settle: page code prefetch, picture decoding, first data
    rss_after = rss_mb(proc)
    c0 = cpu_seconds(proc)
    parts0 = cpu_parts(proc)
    pump(app, idle)
    cpu_pct = round((cpu_seconds(proc) - c0) / idle * 100, 1)
    parts1 = cpu_parts(proc)
    cpu_by_process = {k: round((parts1[k] - parts0.get(k, 0)) / idle * 100, 1) for k in parts1}
    res = {"face": face, "build_s": round(build, 2), "first_paint_s": ready, "rss_before_mb": rss0,
           "rss_mb": rss_after, "idle_cpu_pct_one_core": cpu_pct, "idle_cpu_by_process": cpu_by_process, "idle_s": idle, "settle_s": 8, "switch_ms": switch,
           "switch_ms_max": max(v for v in switch.values() if v is not None) if switch else None,
           "platform": os.environ.get("QT_QPA_PLATFORM", "windows")}
    w.close()
    json.dump(res, open(out, "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
