"""Builds the real WebWindow offscreen and checks the web face end to end; prints one JSON line.
Run by tests/test_web_face.py in its own process: Qt WebEngine must be imported before any QApplication exists."""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(os.path.join(ROOT, "src"))

from qt_ui.web.window import WebWindow, PAGES  # noqa: E402  (before the QApplication)
from qt_ui.ultimate import style  # noqa: E402
from qt_ui.app import create_app  # noqa: E402
from qt_ui.i18n import set_lang  # noqa: E402
from qt_ui.api import Api  # noqa: E402

out = {}
style.apply("light")
app = create_app()
set_lang("en")
w = WebWindow(Api(59999), theme="light")
w.resize(1280, 800)
w.show()
out["ready_s"] = w.wait_ready(60)


def pump(cond, timeout):
    end = time.perf_counter() + timeout
    while not cond() and time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.005)
    return cond()


def js(code, timeout=10):
    box = {}
    w.view.page().runJavaScript(code, 0, lambda v: box.setdefault("v", v))
    pump(lambda: "v" in box, timeout)
    return box.get("v")


out["title"] = js("document.title")
out["viewport"] = json.loads(js("JSON.stringify([innerWidth, innerHeight])") or "[0, 0]")
from PySide6.QtQuick import QQuickWindow  # noqa: E402
out["graphics_api"] = QQuickWindow.graphicsApi().name
# data calls through the bridge slot the page calls. Never Start/Watch/pick_device here: they open the real
# emulator chooser (a modal dialog that scans MuMu/LDPlayer).
answers = {}
w.bridge.answered.connect(lambda rid, body: answers.__setitem__(rid, json.loads(body)) if rid.startswith("probe-") else None)
# (the page itself already used the channel: page_ready and every page_shown arrive through it)
for rid, name in (("probe-info", "info"), ("probe-cards", "builder_cards"),  ("probe-nope", "no_such_call")):
    w.bridge.request(rid, name, "[]")
pump(lambda: len(answers) == 3, 60)
probe = {k[6:]: v for k, v in answers.items()}
out["info_version"] = (probe.get("info", {}).get("data") or {}).get("version")
cards = (probe.get("cards", {}).get("data") or {}).get("cards") or []
out["builder_cards"] = len(cards)
out["builder_keys_unique"] = len({c["key"] for c in cards}) == len(cards)
out["unknown_answer"] = probe.get("nope")

pushed = []
w.bridge.pushed.connect(pushed.append)
pump(lambda: len(pushed) >= 1, 5)
state = json.loads(pushed[0]) if pushed else {}
out["push_keys"] = sorted(k for k in ("model", "decks", "running", "can_start", "models") if k in state)

w.bridge.request("m", "set_matches", "[3]")
out["matches_widget"] = w.manager.auto_matches.value()
w.bridge.request("e", "emergency_stop", "[]")

out["switch_ms"] = {p: w.go_and_wait(p, 15) for p in [*PAGES[1:], PAGES[0]]}  # starts on the first page
out["h1_decks"] = (w.go_and_wait("decks", 15), js("document.querySelector('main h1')?.textContent"))[1]
w.show_workbench("training")
out["workbench"] = w.faces.currentIndex()
w.show_web()
out["web_again"] = w.faces.currentIndex()
print("PROBE " + json.dumps(out, default=str), flush=True)
w.close()
os._exit(0)
