"""
Two sections of their own: FirstLight, with its own interface, and CRForge, with its own window. Neither is redrawn here.

FirstLight is where models and decks are chosen. CRForge is where battles are played, watched and trained on: what was
chosen in FirstLight's interface is handed over whole (royale.bridge), and CRForge's section shows what it was given.
"""
import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from ..components.crforge_lab import CRForgeLab, DeckRow, fill, models
from ..components.native_dock import NativeDock, window_of
from ..i18n import on_lang, tr
from ..widgets import Combo, IconButton, SegTabs, Toggle, label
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

    def launch(self, program, arguments, *, on_event=None, clean=False, extra=(), log=None):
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
        p.setStandardErrorFile(str(LOGS / (log or self.log_name)))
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
        self.chosen, self.page = None, 0
        self.button("open", "play", "eng_open", self.open, "go")
        self.button("battle", "eye", "eng_battle", self.battle)
        self.button("train", "school", "eng_train", self.train)
        self.button("help", "info", "eng_help", self.show_help)
        self.button("free", "film", "eng_free", self.toggle_free)
        self.button("close", "x", "eng_close", self.end)
        self.bar.addStretch(1)
        self.refresh()

    def refresh(self):
        super().refresh()
        self.buttons["open"].setEnabled(not self.running())
        for name in ("battle", "train"):
            self.buttons[name].setEnabled(self.chosen is not None and self.page < 3)
        if self.running() and self.note == "eng_firstlight_open":
            self.status.setText(tr(f"flh_{self.page}_short"))

    def command(self):
        """-> (FirstLight's Python, its arguments, the environment it needs)."""
        from royale import bridge
        LOGS.mkdir(parents=True, exist_ok=True)
        models = LOGS / "firstlight_models.json"
        models.write_text(json.dumps(bridge.checkpoints()), encoding="utf-8")
        replays = LOGS / "firstlight_replays.json"
        replays.write_text(json.dumps(bridge.replays()), encoding="utf-8")
        return bridge.PYTHON, ["-u", SRC / "royale/firstlight_ui.py", "--models", models, "--replays", replays], (
            bridge.environment())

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
        elif e.get("event") == "page":
            self.page = int(e["page"])
            self.refresh()
        elif e.get("event") == "builtin":
            from royale import bridge
            bridge.keep_builtin(e["decks"])
        elif e.get("event") == "replay":
            crforge = self.ctx.window.screens["royale_crforge"]
            self.ctx.window.show_screen("royale_crforge")
            crforge.replay(e["path"])

    def show_help(self):
        """What each of FirstLight's six menus is for, here."""
        box = QDialog(self)
        box.setWindowTitle(tr("eng_help"))
        box.setMinimumWidth(640)
        v = QVBoxLayout(box)
        for n in range(6):
            v.addWidget(label(tr(f"flh_{n}"), "h3"))
            text = label(tr(f"flh_{n}_text"), wrap=True)
            text.setTextFormat(Qt.RichText)
            v.addWidget(text)
        box.open()
        return box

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
        """A match chosen in FirstLight's interface opens in CRForge's section, with everything that was chosen."""
        window = self.ctx.window
        asked = self._request(row)
        if asked:
            window.show_screen("royale_crforge")
            window.screens["royale_crforge"].battle({**asked, "source": "firstlight"})

    def battle(self):
        if self.chosen:
            self.play(self.chosen)

    def train(self):
        """Sets the training of a deck's specialist up with what is chosen here: the first model learns its deck."""
        from royale import bridge
        asked = self._request(self.chosen) if self.chosen else None
        if not asked:
            return
        if asked["seat1"] == "human":
            self.say("eng_train_model")
            return
        names = bridge.choose_decks(asked["deck1"], asked["deck0"])     # FirstLight's first side is the one at the top
        rival = None if asked["seat0"] == "human" else asked["seat0"]
        crforge = self.ctx.window.screens["royale_crforge"]
        if not crforge.lab.choose(asked["seat1"], asked["checkpoint1"] or "", rival, asked["checkpoint0"] or "", names,
                                  job="frozen"):
            self.say("eng_sim_busy")
            return
        self.ctx.window.show_screen("royale_crforge", "lab")


class Side(QWidget):
    """Who plays one side of the battle, and with which eight cards."""

    def __init__(self, key):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.key, self.text, self.deck = key, label("", wrap=True), DeckRow((34, 41))
        v.addWidget(self.text)
        v.addWidget(self.deck)

    def show_side(self, model, checkpoint, deck):
        from royale import bridge
        who = {"human": "eng_human", "board": "sim_model_board", "random": "sim_model_random",
               "wait": "sim_model_wait"}.get(model) if not checkpoint else None
        self.text.setText(f"{tr(self.key)}: {tr(who) if who else bridge.model_title(model, checkpoint)}"
                          f" · {tr('sim_deck')}: {bridge.name_of(deck) or tr('eng_own_deck')}")
        self.deck.show_deck(deck)


class CRForgeScreen(EngineScreen):
    key, title_key, icon_name, log_name = "royale_crforge", "eng_crforge", "swords", "crforge_view.log"
    server_log, results = "crforge_models.log", "crforge_battles.jsonl"
    NEXT_MS = 4000                                        # between two battles in a row

    def __init__(self, ctx):
        super().__init__(ctx)
        self.tries, self.viewer, self.server, self.asked, self.score, self._lister = 0, None, None, None, [0, 0, 0], None
        self.button("manual", "play", "eng_manual", self.manual, "go")
        self.button("watch", "eye", "eng_watch", self.watch)
        self.button("replay", "film", "eng_replay", self.choose_replay)
        self.button("free", "film", "eng_free", self.toggle_free)
        self.button("close", "x", "eng_close", self.end)
        self.repeat = Toggle()
        self.bar.addWidget(self.repeat)
        self.bar.addWidget(label(key="eng_repeat", role="sub"))
        self.bar.addStretch(1)
        self.pick = QWidget()
        pick = QHBoxLayout(self.pick)
        pick.setContentsMargins(0, 0, 0, 0)
        self.blue, self.red, self.blue_deck, self.red_deck = Combo([]), Combo([]), Combo([]), Combo([])
        for key, w in (("sim_blue", self.blue), ("sim_deck", self.blue_deck), ("sim_red", self.red),
                       ("sim_deck", self.red_deck)):
            pick.addWidget(label(key=key, role="sub"))
            pick.addWidget(w, 1)
        # What is being played, instead of the choices, while a battle is open.
        self.now = QWidget()
        now = QVBoxLayout(self.now)
        now.setContentsMargins(0, 0, 0, 0)
        self.source = label("", "sub", wrap=True)
        now.addWidget(self.source)
        sides, self.sides = QHBoxLayout(), (Side("sim_blue"), Side("sim_red"))
        for side in self.sides:
            sides.addWidget(side, 1)
        now.addLayout(sides)
        self.keys = label(key="eng_keys", role="dim", wrap=True)
        # The two pages: a battle in CRForge's own window, and training.
        self.tabs = SegTabs([("battle", "eng_tab_battle", "swords"), ("lab", "eng_tab_lab", "school")])
        self.lab = CRForgeLab()
        page = QWidget()
        inside = QVBoxLayout(page)
        inside.setContentsMargins(0, 0, 0, 0)
        self.root.removeItem(self.bar)
        self.bar.setParent(None)
        inside.addLayout(self.bar)
        for w in (self.pick, self.now, self.keys, self.status):
            inside.addWidget(w)
        inside.addWidget(self.dock, 1)
        self.stack = QStackedWidget()
        self.stack.addWidget(page)
        self.stack.addWidget(self.lab)
        self.sub_pages = {"battle": page, "lab": self.lab}
        self.root.addWidget(self.tabs)
        self.root.addWidget(self.stack, 1)
        self.tabs.changed.connect(self._show_sub)
        self.tabs.select("battle")
        self.refresh()

    def on_sub(self, key):
        if key == "lab" and not self.lab.running():
            self.lab.load()

    def refresh(self):
        super().refresh()
        for name in ("manual", "watch", "replay"):
            self.buttons[name].setEnabled(not self.running())
        self.pick.setVisible(self.asked is None)
        self.now.setVisible(self.asked is not None)
        if self.asked is not None:
            self.source.setText(tr("eng_from_firstlight" if self.asked.get("source") == "firstlight" else "eng_from_here"))
            for seat, side in enumerate(self.sides):
                side.show_side(self.asked[f"seat{seat}"], self.asked.get(f"checkpoint{seat}") or "",
                               self.asked[f"deck{seat}"])

    def on_show(self):
        if self.tabs.current == "lab":
            self.on_sub("lab")
        if self.running():
            return
        from royale import bridge, sim_train
        decks = [(n, bridge.deck_title(n)) for n in bridge.decks()]
        for combo in (self.blue_deck, self.red_deck):
            fill(combo, decks)
        players = [("human|", "eng_human"), *models(sim_train.checkpoints())]
        fill(self.blue, players)
        fill(self.red, players)
        self._ask_builtin()

    def _ask_builtin(self):
        """FirstLight's own decks, asked for once. Its interface is not opened for it."""
        from royale import bridge
        from royale.simulation import OTHER_PYTHON
        if self._lister is not None or bridge.BUILTIN.is_file() or bridge.interface_problem():
            return
        p = self._lister = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        for name in OTHER_PYTHON:
            environment.remove(name)
        for name, value in (("PYTHONUTF8", "1"), *bridge.environment()):
            environment.insert(name, str(value))
        p.setProcessEnvironment(environment)

        def told(_code, _status):
            for line in bytes(p.readAllStandardOutput()).splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and event.get("event") == "builtin":
                    bridge.keep_builtin(event["decks"])
                    self.on_show()
        p.finished.connect(told)
        p.start(str(bridge.PYTHON), ["-u", str(SRC / "royale/firstlight_ui.py"), "--decks"])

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
    def _decks(self):
        from royale import bridge
        known = bridge.decks()
        try:
            return [known[c.value()] for c in (self.blue_deck, self.red_deck)]
        except KeyError:
            self.on_show()
            return None

    def manual(self):
        """Both sides from the screen, with the two decks that are chosen."""
        decks = self._decks()
        if decks:
            self.battle({"seat0": "human", "deck0": decks[0], "seat1": "human", "deck1": decks[1]})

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
        from royale import crforge_view
        self.tabs.select("battle")
        if self._ready():
            program, *rest = crforge_view.command(["--replay", path])
            self.open_window(program, rest)

    def watch(self):
        decks = self._decks()
        if decks:
            (blue, at0), (red, at1) = (c.value().split("|", 1) for c in (self.blue, self.red))
            self.battle({"seat0": blue, "checkpoint0": at0, "deck0": decks[0],
                         "seat1": red, "checkpoint1": at1, "deck1": decks[1]})

    def battle(self, asked):
        """The models' process first; its "ready" opens the window. A battle asked for in FirstLight replaces an open
        one: its Start was pressed for it."""
        from royale import simulation
        self.tabs.select("battle")
        if asked.get("source") == "firstlight" and self.running():
            self.end()
        if not self._ready():
            return
        self.asked, self.score = dict(asked), [0, 0, 0]
        arguments = ["-u", SRC / "royale/crforge_view.py", "--seed", int(time.time()) % 1_000_000]
        for seat in (0, 1):
            arguments += [f"--seat{seat}", asked[f"seat{seat}"], f"--deck{seat}", json.dumps(asked[f"deck{seat}"])]
            if asked.get(f"checkpoint{seat}"):
                arguments += [f"--checkpoint{seat}", asked[f"checkpoint{seat}"]]
        self.say("sim_loading")
        self.server = self.launch(simulation.CRFORGE_PYTHON, arguments, on_event=self.on_event, clean=True,
                                  log=self.server_log)
        self.refresh()

    def on_event(self, e):
        kind = e.get("event")
        if kind == "ready":
            program, *arguments = e["command"]
            self.open_window(program, arguments)
        elif kind == "error":
            self._stop_all(f"{tr('eng_stopped')}: {e['text']}")
        elif kind == "halted":
            self.say(f"{tr('eng_halted')} ({e['text']})")
        elif kind == "result":
            self._result(*e["crowns"])

    def _result(self, blue, red):
        won = "sim_blue_won" if blue > red else "sim_red_won" if red > blue else "sim_draw"
        self.score[0 if blue > red else 1 if red > blue else 2] += 1
        if self.asked:
            row = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "crowns": [blue, red],
                   **{k: self.asked.get(k) for s in (0, 1) for k in (f"seat{s}", f"checkpoint{s}", f"deck{s}")}}
            with open(LOGS / self.results, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
        self.say(f"{tr('sim_blue')} {blue} – {red} {tr('sim_red')} · {tr(won)} · {tr('eng_total')} "
                 f"{self.score[0]}–{self.score[1]}–{self.score[2]}")
        viewer = self.viewer
        QTimer.singleShot(self.NEXT_MS, lambda: self._next(viewer))

    def _next(self, viewer):
        """The same battle again, if battles in a row are asked for and its window is still open."""
        if viewer is not None and viewer is self.viewer and viewer in self.processes and self.repeat.isChecked():
            viewer.write(b"restart\n")

    def open_window(self, program, arguments):
        self.say("eng_opening")
        self.viewer = self.launch(program, arguments, on_event=self.on_event)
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
        else:
            self._stop_all(tr("eng_no_window"))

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
            if code:
                self._stop_all(f"{tr('eng_stopped')} ({code}): {LOGS / self.server_log}")

    def end(self):
        super().end()
        self.viewer = self.server = self.asked = None
        self.refresh()

    def shutdown(self):
        self.lab.shutdown()
        self.end()
