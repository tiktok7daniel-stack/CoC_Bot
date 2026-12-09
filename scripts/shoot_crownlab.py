"""Crownlab 8.0 in the REAL app window: every section's screenshot, the window buttons, and a real CRForge battle run
from the CRForge section (through the bridge, the way the page starts it), with the Game Observer on.

  python scripts/shoot_crownlab.py OUT_DIR [--src APP_SRC] [--theme light|dark] [--battle] [--window]

Prints one JSON line "RESULT {...}" with what it checked. Never presses Start / Watch / the emulator chooser, never
connects to a device. The window's saved place is not touched (a temporary file is used).
"""
import argparse
import ctypes
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--src", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
ap.add_argument("--theme", default="light")
ap.add_argument("--battle", action="store_true")
ap.add_argument("--window", action="store_true")
ap.add_argument("--crforge", action="store_true", help="CRForge's own window inside the CRForge section")
ap.add_argument("--only", action="store_true", help="skip the page-by-page screenshots")
ap.add_argument("--decks", action="store_true", help="the Decks page: editor, card picker, best decks")
ap.add_argument("--setup", action="store_true", help="Play, Setup (its read-only checks run by themselves) and Match history")
ap.add_argument("--size", default="1440x900")
a = ap.parse_args()
a.out = os.path.abspath(a.out)
os.makedirs(a.out, exist_ok=True)
sys.path.insert(0, a.src)
os.chdir(a.src)

from qt_ui.web import window as web_window  # noqa: E402  (Qt WebEngine before the QApplication)
web_window.GEOMETRY = Path(tempfile.mkdtemp()) / "crownlab_window.json"
from qt_ui.web.window import WebWindow  # noqa: E402
from qt_ui.ultimate import style  # noqa: E402
from qt_ui.app import create_app  # noqa: E402
from qt_ui.i18n import set_lang  # noqa: E402
from qt_ui.api import Api  # noqa: E402

style.apply(a.theme)
app = create_app()
set_lang("en")
t0 = time.perf_counter()
w = WebWindow(Api(59999), theme=a.theme)
W, H = (int(x) for x in a.size.split("x"))
w.resize(W, H)
w.show()
out = {"ready_s": w.wait_ready(90), "build_s": round(time.perf_counter() - t0, 2), "theme": a.theme}


def pump(sec, cond=lambda: False):
    end = time.perf_counter() + sec
    while time.perf_counter() < end and not cond():
        app.processEvents()
        time.sleep(0.01)
    return cond()


def js(code, timeout=10):
    box = {}
    w.view.page().runJavaScript(code, 0, lambda v: box.setdefault("v", v))
    pump(timeout, lambda: "v" in box)
    return box.get("v")


def shot(name, settle=0.8):
    pump(settle)
    path = os.path.join(a.out, f"{a.theme}-{name}.png")
    w.grab().save(path)
    return path


def click_tab(name):
    return js("""(() => { const b = [...document.querySelectorAll('[role=radio]')].find(x => x.textContent.trim() === %r);
                 if (!b) return false; b.click(); return true })()""" % name)


def busy_gone(timeout=30):
    return pump(timeout, lambda: js("document.querySelectorAll('[aria-busy=true]').length", 3) == 0)


out["title"] = js("document.title")
out["titlebar"] = js("document.querySelector('[data-testid=titlebar]')?.innerText")
out["sidebar"] = json.loads(js("JSON.stringify([...document.querySelectorAll('[data-sidebar=menu-button]')].map(b => b.innerText.trim()))") or "[]")
out["pages_ms"] = {}
if not a.only:
    for page in ("dashboard", "play", "live", "decks", "cards", "models", "firstlight", "crforge", "history", "device", "settings"):
        out["pages_ms"][page] = w.go_and_wait(page, 20)
        busy_gone()
        shot(page, 1.2)
    for tab in ("Battles & evaluation", "Training", "Checkpoints & results", "Replays"):
        w.go_and_wait("firstlight", 10)
        click_tab(tab)
        busy_gone()
        shot("firstlight-" + tab.split()[0].lower(), 1.5)
    w.go_and_wait("crforge", 10)
    for tab in ("Engine", "Visualizer", "Game state", "Decks", "Diagnostics"):
        click_tab(tab)
        busy_gone()
        shot("crforge-" + tab.split()[0].lower(), 1.5)
    w.go_and_wait("history", 10)
    for tab in ("Replay analysis", "Evidence", "Performance"):
        click_tab(tab)
        busy_gone()
        shot("history-" + tab.split()[0].lower(), 1.5)

if a.window:
    states = {}
    w.bridge.win_max()
    pump(1.0)
    states["maximized"] = w.window_state()
    shot("window-maximized", 1.0)
    w.bridge.win_max()
    pump(1.0)
    states["restored"] = w.window_state()
    w.bridge.win_fullscreen()
    pump(1.2)
    states["fullscreen"] = w.window_state()
    shot("window-fullscreen", 1.0)
    w.leave_fullscreen()                                   # what Escape does
    pump(1.0)
    states["after_escape"] = w.window_state()
    out["buttons"] = json.loads(js("JSON.stringify([...document.querySelectorAll('[aria-label=Window] button')].map(b => b.getAttribute('aria-label')))") or "[]")
    out["window"] = states
    w.save_place()
    out["saved_place"] = json.loads(web_window.GEOMETRY.read_text(encoding="utf-8"))["state"]

if a.battle:
    from royale import jobs, game_state
    w.go_and_wait("crforge", 10)
    click_tab("Game state")
    busy_gone()
    js("""(() => { const b = [...document.querySelectorAll('main button')].find(x => x.textContent.trim() === 'Run observer battle'); if (b) b.click(); return !!b })()""")
    started = pump(30, lambda: bool(jobs.JOBS.list()))
    j = jobs.JOBS.list()[0] if started else None
    out["battle_job"] = j and {k: j[k] for k in ("id", "status", "argv")}
    if j:
        pump(240, lambda: (jobs.JOBS.poll(j["id"])["state"] or {}).get("truth", {}).get("t", 0) > 20)
        shot("crforge-battle-running", 1.0)
        jobs.JOBS.command(j["id"], "speed", 0)
        pump(400, lambda: jobs.JOBS.poll(j["id"])["status"] not in ("running", "starting"))
        v = jobs.JOBS.poll(j["id"])
        shot("crforge-battle-finished", 1.5)
        out["battle"] = {"status": v["status"], "result": v["result"] and {k: v["result"].get(k) for k in ("winner", "seconds", "towers")},
                         "fidelity": (v["state"] or {}).get("fidelity"), "decisions": len(v["decisions"]),
                         "error": v["error"]}
        out["hub"] = {s["key"]: s["states"] for s in game_state.HUB.snapshot()["sources"]}
        click_tab("Game state")
        busy_gone()
        shot("crforge-state-after-battle", 1.5)
def screen_shot(name, settle=0.8):
    """Crownlab's window as Windows composes it, its child windows included (CRForge's is another program's, so
    grab() of ours misses it): PrintWindow with PW_RENDERFULLCONTENT, whatever window is in front of it."""
    from ctypes import wintypes as wt
    from PySide6.QtGui import QImage
    pump(settle)
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    hwnd = int(w.winId())
    r = wt.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    W_, H_ = r.right - r.left, r.bottom - r.top
    g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = wt.HDC, [wt.HDC]
    g.CreateCompatibleBitmap.restype, g.CreateCompatibleBitmap.argtypes = wt.HBITMAP, [wt.HDC, ctypes.c_int, ctypes.c_int]
    g.SelectObject.restype, g.SelectObject.argtypes = wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]
    g.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
    g.DeleteObject.argtypes, g.DeleteDC.argtypes = [wt.HGDIOBJ], [wt.HDC]
    u.GetDC.restype, u.GetDC.argtypes = wt.HDC, [wt.HWND]
    u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
    u.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
    screen = u.GetDC(None)
    dc = g.CreateCompatibleDC(screen)
    bmp = g.CreateCompatibleBitmap(screen, W_, H_)
    g.SelectObject(dc, bmp)
    u.PrintWindow(wt.HWND(hwnd), dc, 2)

    class BMI(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                    ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]
    bi = BMI(ctypes.sizeof(BMI), W_, -H_, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(W_ * H_ * 4)
    g.GetDIBits(dc, bmp, 0, H_, buf, ctypes.byref(bi), 0)
    g.DeleteObject(bmp)
    g.DeleteDC(dc)
    u.ReleaseDC(None, screen)
    path = os.path.join(a.out, f"{a.theme}-{name}.png")
    QImage(buf.raw, W_, H_, W_ * 4, QImage.Format_RGB32).copy().save(path)
    return path


if a.decks:
    # the Decks page: a meta deck loaded from Best decks, the slots with their Evo / Hero labels, the card picker and
    # the Best decks list (nothing is saved: the draft lives in the page's storage only)
    for _ in range(3):
        js("[...document.querySelectorAll('[data-sidebar=menu-button]')].find(b => b.innerText.trim() === 'Decks')?.click()")
        if pump(10, lambda: js("document.querySelector('main h1')?.innerText", 2) == "Decks"):
            break
    busy_gone()
    pump(60, lambda: bool(js("!!document.querySelector('.crown-best-deck')", 2)))
    out["best_decks"] = js("document.querySelectorAll('.crown-best-deck').length")
    out["best_first"] = js("document.querySelector('.crown-best-deck')?.innerText.replace(/\\n+/g, ' | ')")
    js("window.confirm = () => true; document.querySelector('.crown-best-deck')?.click()")
    pump(3)
    shot("decks-editor", 1.5)
    js("document.getElementById('main').scrollTop = document.querySelector('[aria-label=\"Card filters\"]').getBoundingClientRect().top + document.getElementById('main').scrollTop - 160")
    shot("decks-cards", 1.5)
    js("document.getElementById('main').scrollTop = document.querySelector('.crown-best-deck').getBoundingClientRect().top + document.getElementById('main').scrollTop - 140")
    shot("decks-best", 2.0)
    out["broken_pictures"] = js("[...document.querySelectorAll('main img')].filter(i => i.complete && i.naturalWidth === 0).map(i => i.alt).slice(0, 10)")
    out["minion_giant_picture"] = js("[...document.querySelectorAll('main img')].find(i => i.alt.startsWith('Minion Giant'))?.src.split('/').pop()")

def nav(name, title=None):
    for _ in range(3):
        js("[...document.querySelectorAll('[data-sidebar=menu-button]')].find(b => b.innerText.trim().split('\\n')[0] === %r)?.click()" % name)
        if pump(10, lambda: js("document.querySelector('main h1')?.innerText", 2) == (title or name)):
            return True
    return False


if a.setup:
    # only navigation and reading: Start, Watch and Choose emulator are never pressed
    nav("Play")
    busy_gone()
    shot("play", 1.5)
    nav("Setup & settings")
    started = time.time()
    pump(120, lambda: js("!!document.querySelector('[aria-label=\"Checks passed\"]') && !document.querySelector('.crown-step[data-state=busy]') && /Checked/.test(document.querySelector('main')?.innerText || '')", 3))
    pump(1.5)
    out["setup_s"] = round(time.time() - started, 1)
    out["setup"] = js("[...document.querySelectorAll('.crown-step')].map(b => b.dataset.state + ': ' + b.innerText.replace(/\\n+/g, ' | ')).join(' || ')")
    shot("setup", 1.0)
    js("[...document.querySelectorAll('.crown-step')][1]?.click()")
    shot("setup-device", 1.0)
    nav("Match history")
    busy_gone()
    shot("matches", 1.2)

if a.crforge:
    emb = w.crforge

    def to_visualizer():
        """As a user does it: the sidebar's CRForge, then its Visualizer tab (checked by the page's own heading)."""
        for _ in range(3):
            js("[...document.querySelectorAll('[data-sidebar=menu-button]')].find(b => b.innerText.trim() === 'CRForge')?.click()")
            if pump(10, lambda: js("document.querySelector('main h1')?.innerText", 2) == "CRForge"):
                break
        click_tab("Visualizer")
        busy_gone()
        return js("document.querySelector('main h1')?.innerText", 2) == "CRForge" and             bool(js("!!document.querySelector('[data-testid=crforge-slot]')", 2))

    pump(3)                                             # the page settles on its start page first
    out["visualizer_reached"] = to_visualizer()
    for mode, opts in (("battle", {"mode": "battle", "seat0": "board", "seat1": "random",
                                   "deck0": None, "deck1": None}), ("plain", {"mode": "plain"})):
        if mode == "battle":
            from royale import bridge as rb
            hog = [str(c) for c in rb.decks()["hog"]]
            opts["deck0"] = opts["deck1"] = hog
        t1 = time.perf_counter()
        emb.open(opts)
        opened = pump(120, lambda: emb.status()["state"] in ("open", "error"))
        row = {"state": emb.status()["state"], "note": emb.status()["note"], "open_s": round(time.perf_counter() - t1, 2)}
        if opened and emb.status()["state"] == "open":
            pump(12 if mode == "battle" else 5)
            g = emb.dock.geometry()
            row["slot"] = [g.x(), g.y(), g.width(), g.height()]
            row["dock_visible"] = emb.dock.isVisible()
            screen_shot(f"crforge-own-window-{mode}", 1.0)
            if mode == "battle":
                row["decisions"] = emb.status()["decision_count"]
                emb.command("speed 4")
                click_tab("Engine")                       # another tab: the window hides, it is not closed
                pump(1.5)
                row["hidden_on_other_tab"] = not emb.dock.isVisible()
                screen_shot("crforge-other-tab", 0.5)
                to_visualizer()
                pump(4.0, lambda: emb.dock.isVisible())
                row["back_visible"] = emb.dock.isVisible()
                row["back_state"] = {"shown": emb.shown, "slot": emb.slot and [emb.slot.x(), emb.slot.y(), emb.slot.width(), emb.slot.height()], "hwnd": bool(emb.dock.hwnd)}
                row["is_child"] = bool(emb.dock.hwnd) and ctypes.windll.user32.GetParent(emb.dock.hwnd) == int(emb.dock.winId())
                w.move(w.x() + 40, w.y() + 30)             # it moves with Crownlab: it is a part of its window
                pump(1.0)
                screen_shot("crforge-moved-with-crownlab", 0.5)
                js("document.getElementById('main').scrollTop = 400")   # scrolled: clipped under the header
                pump(1.5)
                row["scrolled_clip"] = [emb.dock.geometry().y(), emb.dock.inner]
                screen_shot("crforge-scrolled", 0.3)
                js("document.getElementById('main').scrollTop = 0")
                pump(60, lambda: emb.status()["score"] != [0, 0, 0])
                row["score"] = emb.status()["score"]
                row["battles"] = emb.status()["battles"]
                screen_shot("crforge-own-window-battle-later", 0.5)
        emb.close()
        pump(2)
        row["closed"] = not emb.processes
        out[f"crforge_{mode}"] = row
print("RESULT " + json.dumps(out, default=str), flush=True)
w.close()
pump(1.0)
os._exit(0)
