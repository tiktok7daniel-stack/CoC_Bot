"""
Two sections of their own: FirstLight, with its own interface, and CRForge, with its own window. Neither is redrawn here.

The bridge between them is in FirstLight's toolbar: what was chosen in its interface is played, or trained, by CRForge.
"""
import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer
from PySide6.QtWidgets import QFileDialog, QHBoxLayout

from ..components.native_dock import NativeDock, window_of
from ..i18n import on_lang, tr
from ..widgets import Combo, IconButton, label
from .base import Screen

SRC = Path(__file__).resolve().parents[2]
LOGS = Path.home() / ".CoC_Bot/royale_ai"


class EngineScreen(Screen):
    """A toolbar, and the program's own window under it."""

    log_name = "engine.log"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.processes, self._buffer, self.note = [], {}, "eng_closed"
        self.bar = QHBoxLayout()
        self.root.addLayout(self.bar)
        self.buttons = {}
        self.status = label("", wrap=True)
        self.root.addWidget(self.status)
        self.dock = NativeDock()
        self.dock.closed.connect(self.window_closed)
        self.root.addWidget(self.dock, 1)
        on_lang(self.refresh)

    def button(self, name, icon, key, act, kind=None, bar=None):
        b = self.buttons[name] = IconButton(icon, key, kind=kind, size=14)
        b.setMinimumHeight(34)
        b.clicked.connect(lambda _c=False: act())
        (bar or self.bar).addWidget(b)

    def running(self):
        return bool(self.processes)

    def say(self, text):
        self.note = text
        self.refresh()

    def toggle_free(self):
        self.dock.set_free(not self.dock.free)
        self.refresh()

    def refresh(self):
        self.status.setText(tr(self.note))
        if "free" in self.buttons:
            self.buttons["free"].setText(tr("eng_back" if self.dock.free else "eng_free"))
            self.buttons["free"].setEnabled(bool(self.dock.hwnd))
        if "close" in self.buttons:
            self.buttons["close"].setEnabled(self.running())

    def launch(self, program, arguments, *, on_event=None, clean=False, extra=()):
        """A process of this section. Closing the section ends it."""
        from royale.simulation import OTHER_PYTHON
        p = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        if clean:
            for name in OTHER_PYTHON:
                environment.remove(name)
        environment.insert("PYTHONUTF8", "1")
        for name, value in extra:
            environment.insert(name, str(value))
        p.setProcessEnvironment(environment)
        LOGS.mkdir(parents=True, exist_ok=True)
        p.setStandardErrorFile(str(LOGS / self.log_name))
        self._buffer[p] = b""
        self.processes.append(p)
        p.readyReadStandardOutput.connect(lambda: self._read(p, on_event))
        p.finished.connect(lambda code, _s: self._finished(p, code, on_event))
        p.errorOccurred.connect(lambda error: self._failed(p, error))
        p.start(str(program), [str(a) for a in arguments])
        return p

    def _read(self, p, on_event):
        if p not in self._buffer:
            return
        *lines, self._buffer[p] = (self._buffer[p] + bytes(p.readAllStandardOutput())).split(b"\n")
        for line in lines if on_event else ():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                on_event(event)

    def _failed(self, p, error):
        if error == QProcess.FailedToStart and p in self.processes:
            self.say(p.errorString())
            self._drop(p)

    def _finished(self, p, code, on_event):
        if p not in self.processes:
            return
        self._read(p, on_event)
        self._drop(p)
        self.process_ended(p, code)
        self.refresh()

    def _drop(self, p):
        if p in self.processes:
            self.processes.remove(p)
        self._buffer.pop(p, None)
        p.deleteLater()

    def process_ended(self, p, code):
        pass

    def window_closed(self):
        self.refresh()

    def end(self):
        """Everything of this section is closed."""
        for p in list(self.processes):
            self.processes.remove(p)
            self._buffer.pop(p, None)
            p.kill()
            p.waitForFinished(2000)
            p.deleteLater()
        self.note = "eng_closed"
        self.refresh()

    shutdown = end


class FirstLightScreen(EngineScreen):
    key, title_key, icon_name, log_name = "royale_firstlight", "eng_firstlight", "bolt", "firstlight_ui.log"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.chosen = None
        self.button("open", "play", "eng_open", self.open, "go")
        self.button("battle", "eye", "eng_battle", self.battle)
        self.button("train", "school", "eng_train", self.train)
        self.button("free", "film", "eng_free", self.toggle_free)
        self.button("close", "x", "eng_close", self.end)
        self.bar.addStretch(1)
        self.refresh()

    def refresh(self):
        super().refresh()
        self.buttons["open"].setEnabled(not self.running())
        for name in ("battle", "train"):
            self.buttons[name].setEnabled(self.chosen is not None)

    def command(self):
        """-> (FirstLight's Python, its arguments, the environment it needs)."""
        from royale import bridge
        LOGS.mkdir(parents=True, exist_ok=True)
        models = LOGS / "firstlight_models.json"
        models.write_text(json.dumps(bridge.checkpoints()), encoding="utf-8")
        return bridge.PYTHON, ["-u", SRC / "royale/firstlight_ui.py", "--models", models], (
            ("FIRSTLIGHT_VISUAL_ORIGINAL", bridge.INTERFACE), ("FIRSTLIGHT_VISUAL_STAGE", bridge.ENGLISH))

    def open(self):
        from royale import bridge
        problem = bridge.interface_problem()
        if problem:
            self.say(problem)
            return
        if self.running():
            return
        python, arguments, extra = self.command()
        self.say("eng_opening")
        self.launch(python, arguments, on_event=self.on_event, clean=True, extra=extra)
        self.refresh()

    def on_event(self, e):
        if e.get("event") == "window":
            self.dock.take(e["hwnd"])
            self.say("eng_firstlight_open")
        elif e.get("event") == "selection":
            self.chosen = e
            self.refresh()
        elif e.get("event") == "match":
            self.play(e)

    def process_ended(self, p, code):
        self.chosen = None
        self.note = "eng_closed" if not code else f"{tr('sim_failed')} ({code}): {LOGS / self.log_name}"

    def end(self):
        self.chosen = None
        super().end()

    def _request(self, row):
        from royale import bridge
        try:
            return bridge.request(row)
        except (ValueError, KeyError, OSError) as error:
            self.say(str(error))
            return None

    def play(self, row):
        """A match chosen in FirstLight's interface opens in CRForge's section."""
        window = self.ctx.window
        asked = self._request(row)
        if asked:
            window.show_screen("royale_crforge")
            window.screens["royale_crforge"].battle(asked)

    def battle(self):
        if self.chosen:
            self.play(self.chosen)

    def train(self):
        """Sets the training up with what is chosen here: the first model learns. The user starts it."""
        from royale import bridge
        asked = self._request(self.chosen) if self.chosen else None
        if not asked:
            return
        learner, rival = asked["deck1"], asked["deck0"]   # FirstLight's first side is the one at the top
        names = bridge.choose_decks(learner, rival)
        window = self.ctx.window
        simulation = window.screens["royale_sim"]
        if not simulation.choose(asked["seat1"], asked["checkpoint1"] or "", asked["seat0"], asked["checkpoint0"] or "",
                                 names):
            self.say("eng_sim_busy")
            return
        window.show_screen("royale_sim")


class CRForgeScreen(EngineScreen):
    key, title_key, icon_name, log_name = "royale_crforge", "eng_crforge", "swords", "crforge_view.log"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.tries, self.viewer, self.server, self._loaded = 0, None, None, False
        self.button("manual", "play", "eng_manual", self.manual, "go")
        self.button("watch", "eye", "eng_watch", self.watch)
        self.button("replay", "film", "eng_replay", self.choose_replay)
        self.button("fast", "school", "eng_fast", lambda: self.ctx.window.show_screen("royale_sim"))
        self.button("free", "film", "eng_free", self.toggle_free)
        self.button("close", "x", "eng_close", self.end)
        self.bar.addStretch(1)
        pick = QHBoxLayout()
        self.blue, self.red, self.blue_deck, self.red_deck = Combo([]), Combo([]), Combo([]), Combo([])
        for key, w in (("sim_blue", self.blue), ("sim_deck", self.blue_deck), ("sim_red", self.red),
                       ("sim_deck", self.red_deck)):
            pick.addWidget(label(key=key, role="sub"))
            pick.addWidget(w, 1)
        self.root.insertLayout(1, pick)
        self.keys = label(key="eng_keys", role="dim", wrap=True)
        self.root.insertWidget(2, self.keys)
        self.refresh()

    def refresh(self):
        super().refresh()
        for name in ("manual", "watch", "replay"):
            self.buttons[name].setEnabled(not self.running())

    def on_show(self):
        if self.running():
            return
        from royale import bridge, sim_train
        from .royale_simulation_screen import RoyaleSimulationScreen as Simulation
        decks = [(n, bridge.deck_title(n)) for n in bridge.decks()]
        models = Simulation.models(sim_train.checkpoints(), True)
        for combo in (self.blue_deck, self.red_deck):
            Simulation._fill(combo, decks)
        Simulation._fill(self.blue, [("human|", "eng_human"), *models])
        Simulation._fill(self.red, [("human|", "eng_human"), *models])

    def _ready(self):
        from royale import crforge_view
        problem = crforge_view.problem()
        if problem:
            self.say(problem)
        elif self.running():
            self.say("eng_busy")
        else:
            return True
        return False

    # ------------------------------------------------------------------ what its window is opened with
    def manual(self):
        if self._ready():
            self.view([])

    def choose_replay(self):
        from royale import simulation, sim_session
        folder = sim_session.REPLAYS / "crforge"
        if not folder.is_dir():
            folder = simulation.CRFORGE / "examples"
        path, _ = QFileDialog.getOpenFileName(self, tr("eng_replay"), str(folder),
                                              "CRForge (*.json *.jsonl *.zst *.gz)")
        if path:
            self.replay(path)

    def replay(self, path):
        if self._ready():
            self.view(["--replay", path])

    def watch(self):
        from royale import bridge
        (blue, at0), (red, at1) = (c.value().split("|", 1) for c in (self.blue, self.red))
        known = bridge.decks()
        try:
            decks = [known[c.value()] for c in (self.blue_deck, self.red_deck)]
        except KeyError:
            self.on_show()
            return
        self.battle({"seat0": blue, "checkpoint0": at0, "deck0": decks[0],
                     "seat1": red, "checkpoint1": at1, "deck1": decks[1]})

    def battle(self, asked):
        """The models' process first; its "ready" opens the window."""
        from royale import simulation
        if not self._ready():
            return
        arguments = ["-u", SRC / "royale/crforge_view.py", "--seed", int(time.time()) % 1_000_000]
        for seat in (0, 1):
            arguments += [f"--seat{seat}", asked[f"seat{seat}"], f"--deck{seat}", json.dumps(asked[f"deck{seat}"])]
            if asked.get(f"checkpoint{seat}"):
                arguments += [f"--checkpoint{seat}", asked[f"checkpoint{seat}"]]
        self.say("sim_loading")
        self.server = self.launch(simulation.CRFORGE_PYTHON, arguments, on_event=self.on_event, clean=True)
        self.refresh()

    def on_event(self, e):
        kind = e.get("event")
        if kind == "ready":
            program, *arguments = e["command"]
            self.open_window(program, arguments)
        elif kind == "error":
            self._stop_all(e["text"])
        elif kind == "result":
            blue, red = e["crowns"]
            won = "sim_blue_won" if blue > red else "sim_red_won" if red > blue else "sim_draw"
            self.say(f"{tr('sim_blue')} {blue} – {red} {tr('sim_red')} · {tr(won)}")

    def view(self, arguments):
        from royale import crforge_view
        program, *rest = crforge_view.command(arguments)
        self.open_window(program, rest)

    def open_window(self, program, arguments):
        self.say("eng_opening")
        self.viewer = self.launch(program, arguments)
        self.tries = 0
        QTimer.singleShot(200, lambda p=self.viewer: self._find(p))
        self.refresh()

    def _find(self, p):
        """The window appears some seconds after its program starts."""
        if p not in self.processes or p is not self.viewer:
            return
        hwnd = window_of(p.processId()) if sys.platform == "win32" else 0
        self.tries += 1
        if hwnd:
            self.dock.take(hwnd)
            self.say("eng_crforge_open")
        elif self.tries < 300:
            QTimer.singleShot(200, lambda: self._find(p))

    def _stop_all(self, text):
        self.end()
        self.say(text)

    def process_ended(self, p, code):
        if p is self.viewer:
            self.viewer = None
            if code:
                self._stop_all(f"{tr('sim_failed')} ({code}): {LOGS / self.log_name}")
            else:
                self.end()
        elif p is self.server:
            self.server = None

    def end(self):
        super().end()
        self.viewer = self.server = None
