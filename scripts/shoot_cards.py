"""Screenshots of the card pictures and forms from the REAL app window (WebWindow in Qt WebEngine, not a browser).

  python scripts/shoot_cards.py OUT_DIR [--src APP_SRC] [--theme light|dark] [--cards key,key] [--deck]

Builds the real WebWindow (no bot server: the page's card data comes through the bridge), opens Cards, opens each
card's detail panel and grabs the window. With --deck it also opens Decks and grabs the first deck rows. --src points at
another copy's src folder (e.g. an installed package) to shoot its interface the same way. Never presses Start,
Watch or the emulator chooser.
"""
import argparse
import os
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--src", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
ap.add_argument("--theme", default="light")
ap.add_argument("--cards", default="Minion Giant,Minion Horde,Giant,Mirror,Berserker,Knight,Cannon,Bats,Valkyrie,Ronin")
ap.add_argument("--deck", action="store_true")
ap.add_argument("--size", default="1440x900")
a = ap.parse_args()
a.out = os.path.abspath(a.out)
os.makedirs(a.out, exist_ok=True)
sys.path.insert(0, a.src)
os.chdir(a.src)

from qt_ui.web.window import WebWindow  # noqa: E402  (Qt WebEngine before the QApplication)
from qt_ui.ultimate import style  # noqa: E402
from qt_ui.app import create_app  # noqa: E402
from qt_ui.i18n import set_lang  # noqa: E402
from qt_ui.api import Api  # noqa: E402

style.apply(a.theme)
app = create_app()
set_lang("en")
w = WebWindow(Api(59999), theme=a.theme)
W, H = (int(x) for x in a.size.split("x"))
w.resize(W, H)
w.show()
ready = w.wait_ready(60)


def pump(sec, cond=lambda: False):
    end = time.perf_counter() + sec
    while time.perf_counter() < end and not cond():
        app.processEvents()
        time.sleep(0.01)


def js(code, timeout=10):
    box = {}
    w.view.page().runJavaScript(code, 0, lambda v: box.setdefault("v", v))
    pump(timeout, lambda: "v" in box)
    return box.get("v")


def shot(name):
    pump(0.6)
    path = os.path.join(a.out, f"{name}-{a.theme}.png")
    if not w.grab().save(path):
        raise SystemExit(f"could not save {path}")


print("ready", ready, "viewport", js("JSON.stringify([innerWidth, innerHeight])"))
w.go_and_wait("cards")
pump(2.5)
shot("cards-grid")
for name in [c.strip() for c in a.cards.split(",") if c.strip()]:
    found = js("""(() => { const b = [...document.querySelectorAll('main button')].find(x => [...x.querySelectorAll('span')].some(s => s.textContent.trim() === %r));
                  if (!b) return false; b.scrollIntoView({block: 'center'}); b.click(); return true })()""" % name)
    if not found:
        print("not found", name, js("JSON.stringify([...document.querySelectorAll('main button')].slice(0, 12).map(x => x.textContent.trim()))"))
        continue
    pump(1.2)
    shot("card-" + name.lower().replace(" ", "-"))
    js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    js("document.activeElement && document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    pump(0.6)
if a.deck:
    w.go_and_wait("decks")
    pump(3)
    shot("decks")
print("done")
sys.stdout.flush()
os._exit(0)
