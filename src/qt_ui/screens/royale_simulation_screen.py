"""
Simulation — watch and train the AI in a battle simulator, no phone and no emulator.

Everything on the arena is the state the simulation process (royale.sim_session) read from its engine. When nothing is
being simulated the arena is empty.
"""
import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QProcess, QProcessEnvironment, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFileDialog, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import on_lang, tr
from ..theme import TOKENS
from ..widgets import Combo, GlassCard, IconButton, label
from .base import Screen, page

SRC = Path(__file__).resolve().parents[2]
CARDS = SRC.parent / "assets/royale/cards"
LOG = Path.home() / ".CoC_Bot/royale_ai/simulation.log"
STOP_MS = 10_000                                      # a stop the process did not follow by then ends it
SIDES = (QColor("#3B82F6"), QColor("#EF4444"))
COLS, ROWS = 18, 32
TOWERS = (((3.5, 6.5), (14.5, 6.5), (9.0, 2.5)), ((3.5, 25.5), (14.5, 25.5), (9.0, 29.5)))     # left, right, king


def card_name(card):
    return str(card).replace("_", " ").title()


class Arena(QWidget):
    """The battle as the engine left it, seat 0 at the bottom."""

    def __init__(self):
        super().__init__()
        self.state, self.marks, self._pictures = None, [], {}
        self.setMinimumSize(QSize(360, 640))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def clear(self):
        self.state, self.marks = None, []
        self.update()

    def show_state(self, state):
        self.state = state
        self.marks = [m for m in self.marks if state["seconds"] - m["shown"] < 2.0]
        self.update()

    def mark(self, decision):
        if decision["card"] == "ability":
            return
        self.marks.append({**decision, "shown": self.state["seconds"] if self.state else 0.0})

    def picture(self, card):
        if card not in self._pictures:
            path = CARDS / f"{card}.jpg"
            pix = QPixmap(str(path)) if path.is_file() else QPixmap()
            self._pictures[card] = pix.scaled(64, 64, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation) \
                if not pix.isNull() else pix
        return self._pictures[card]

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        tile = min(self.width() / COLS, self.height() / ROWS)
        left, top = (self.width() - tile * COLS) / 2, (self.height() - tile * ROWS) / 2

        def at(x, y):
            return QPointF(left + x * tile, top + (ROWS - y) * tile)
        field = QRectF(left, top, tile * COLS, tile * ROWS)
        p.fillRect(field, QColor("#20301F"))
        p.fillRect(QRectF(at(0, 17), at(COLS, 15)), QColor("#1E4E6B"))
        for x in (2.5, 13.5):
            p.fillRect(QRectF(at(x, 17), at(x + 2, 15)), QColor("#7A5B36"))
        p.setPen(QPen(QColor(255, 255, 255, 12)))
        for x in range(1, COLS):
            p.drawLine(at(x, 0), at(x, ROWS))
        for y in range(1, ROWS):
            p.drawLine(at(0, y), at(COLS, y))
        if self.state is None:
            p.setPen(QColor(TOKENS["muted"]))
            p.drawText(field, Qt.AlignCenter, tr("sim_nothing"))
            return
        font = p.font()
        font.setPixelSize(max(8, int(tile * 0.62)))
        p.setFont(font)

        def life_bar(centre, width, life, color):
            bar = QRectF(centre.x() - width / 2, centre.y(), width, max(3.0, tile * 0.2))
            p.fillRect(bar, QColor(0, 0, 0, 170))
            p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * life, bar.height()), color)
        for side, towers in enumerate(self.state["towers"]):
            for n, life in enumerate(towers):
                c, half = at(*TOWERS[side][n]), tile * (2.0 if n == 2 else 1.5)
                p.setPen(QPen(SIDES[side], 1.5))
                p.setBrush(QBrush(QColor(0, 0, 0, 120)) if life > 0 else QBrush(Qt.NoBrush))
                box = QRectF(c.x() - half, c.y() - half, 2 * half, 2 * half)
                p.drawRect(box)
                p.drawText(box, Qt.AlignCenter, f"{life:.0%}" if life > 0 else "×")
                if life > 0:
                    life_bar(QPointF(c.x(), c.y() + half + 2), 2 * half, life, SIDES[side])
        for u in sorted(self.state["units"], key=lambda u: (u["flying"], -u["y"])):
            c, size = at(u["x"], u["y"]), tile * (0.95 if u["building"] else 0.8)
            circle = QRectF(c.x() - size, c.y() - size, 2 * size, 2 * size)
            p.setOpacity(0.55 if u["deploying"] else 1.0)
            path = QPainterPath()
            if u["building"]:
                path.addRect(circle)
            else:
                path.addEllipse(circle)
            p.fillPath(path, QBrush(QColor("#111111")))
            picture = self.picture(u["card"])
            if not picture.isNull():
                p.save()
                p.setClipPath(path)
                p.drawPixmap(circle.toRect(), picture)
                p.restore()
            p.setPen(QPen(SIDES[u["side"]], 2.0, Qt.DashLine if u["flying"] else Qt.SolidLine))
            p.setBrush(QBrush(Qt.NoBrush))
            p.drawPath(path)
            if picture.isNull():
                p.drawText(circle.adjusted(-20, 0, 20, 0), Qt.AlignCenter, card_name(u["card"])[:8])
            life_bar(QPointF(c.x(), c.y() - size - tile * 0.35), 2 * size, u["life"], SIDES[u["side"]])
            p.setOpacity(1.0)
        for m in self.marks:
            p.setPen(QPen(SIDES[m["seat"]].lighter(140), 1.5))
            p.setBrush(QBrush(Qt.NoBrush))
            p.drawEllipse(at(m["x"] + 0.5, m["y"] + 0.5), tile * 1.3, tile * 1.3)


class RoyaleSimulationScreen(Screen):
    key, title_key, icon_name = "royale_sim", "sim_title", "film"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.process = self.job = None
        self.paused, self.log, self.history = False, [], []
        self._buffer, self._error, self._killed, self._stopping, self._loaded = b"", "", False, False, False
        self._started = False
        outer, v = page(12)
        self.root.addWidget(outer)

        setup = GlassCard("sim_setup", "sliders", "sim_setup_sub", pad=14)
        self.engine = Combo([("crforge", "sim_engine_crforge"), ("cpp", "sim_engine_cpp")])
        self.model, self.opponent = Combo([]), Combo([])
        self.deck, self.opponent_deck = Combo([]), Combo([])
        self.speed = Combo([(1.0, "×1"), (2.0, "×2"), (4.0, "×4"), (8.0, "×8"), (0.0, "sim_speed_max")])
        self.view = Combo([(False, "sim_visual"), (True, "sim_headless")])
        grid = QGridLayout()
        for n, (key, w) in enumerate((("sim_engine", self.engine), ("sim_view", self.view), ("sim_speed", self.speed),
                                      ("sim_model", self.model), ("sim_opponent", self.opponent),
                                      ("sim_deck", self.deck), ("sim_opponent_deck", self.opponent_deck))):
            grid.addWidget(label(key=key, role="sub"), n // 4 * 2, n % 4)
            grid.addWidget(w, n // 4 * 2 + 1, n % 4)
        hold = QWidget()
        hold.setLayout(grid)
        setup.add(hold)
        row = QHBoxLayout()
        self.buttons = {}
        for name, icon, key, kind, act in (("watch", "play", "sim_watch", "go", self.watch),
                                           ("train", "school", "sim_train", None, self.train),
                                           ("replay", "film", "sim_replay", None, self.choose_replay),
                                           ("pause", "pause", "sim_pause", None, self.toggle_pause),
                                           ("stop", "stop", "sim_stop", None, self.stop)):
            b = self.buttons[name] = IconButton(icon, key, kind=kind, size=14)
            b.setMinimumHeight(36)
            b.clicked.connect(lambda _c=False, act=act: act())
            row.addWidget(b)
        row.addStretch(1)
        hold = QWidget()
        hold.setLayout(row)
        setup.add(hold)
        self.status = label("", wrap=True)
        setup.add(self.status)
        v.addWidget(setup)

        body = QHBoxLayout()
        self.arena = Arena()
        field = GlassCard("sim_arena", "eye", None, pad=10)
        self.clock = label("")
        field.add(self.clock)
        field.add(self.arena)
        body.addWidget(field, 3)
        side = QVBoxLayout()
        self.seats = []
        for seat in (1, 0):
            card = GlassCard("sim_red" if seat else "sim_blue", "bot", None, pad=10)
            text = self._text(64)
            card.add(text)
            self.seats.insert(0, text)
            side.addWidget(card)
        self.decisions, self.stats, self.saved = self._text(150), self._text(110), self._text(60)
        for text, key, icon in ((self.decisions, "sim_decisions", "brain"), (self.stats, "sim_stats", "chart"),
                                (self.saved, "sim_checkpoints", "save")):
            card = GlassCard(key, icon, None, pad=10)
            card.add(text)
            side.addWidget(card)
        side.addStretch(1)
        body.addLayout(side, 2)
        hold = QWidget()
        hold.setLayout(body)
        v.addWidget(hold, 1)
        self.speed.currentIndexChanged.connect(lambda _i: self.command("speed", value=self.speed.value()))
        self.engine.currentIndexChanged.connect(lambda _i: self.load(fresh=not self._loaded))
        for model, deck in ((self.model, self.deck), (self.opponent, self.opponent_deck)):
            model.currentIndexChanged.connect(lambda _i, m=model, d=deck: self._own_deck(m, d))
        on_lang(self.refresh)

    @staticmethod
    def _text(height):
        text = QLabel()
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        text.setMinimumHeight(height)
        text.setAlignment(Qt.AlignTop)
        return text

    # ------------------------------------------------------------------ what can be chosen
    def on_show(self):
        if not self.running():
            self.load()

    def load(self, fresh=True):
        """The decks, and every network the simulator can play with."""
        from royale import bridge, sim_train
        decks = [(n, bridge.deck_title(n)) for n in bridge.decks()]
        for combo in (self.deck, self.opponent_deck):
            self._fill(combo, decks)
        if fresh:
            self._found = sim_train.checkpoints()
        found = self._found
        base = self.models(found, self.engine.value() == "crforge")
        self._fill(self.model, base)
        self._fill(self.opponent, base + [("random|", "sim_model_random"), ("wait|", "sim_model_wait")])
        lines = []
        for c in found[:5]:
            e = c.get("evaluation")
            lines.append(f"<b>{c['name']}</b> · {c['engine']}" + (
                f" · {tr('sim_vs_start')} {e['win_rate']:.0%} ({e['games']})" if e and e["games"] else ""))
        self.saved.setText("<br>".join(lines) or tr("sim_no_checkpoints"))
        self._loaded = True
        self.refresh()

    @staticmethod
    def models(found, crforge):
        """[(model|checkpoint, name)] the networks that play on this engine. FirstLight's play on CRForge only."""
        from royale import firstlight_sim
        base = [("board|", "sim_model_board")]
        if crforge:
            base += [(f"{m['key']}|", m["name"]) for m in firstlight_sim.available() if not m["why"]]
        for path in sorted((Path.home() / ".CoC_Bot/models").glob("royale_board_*.npz")):
            base.append((f"board|{path}", path.stem))
        return base + [(f"{c['model']}|{c['path']}", f"{c['name']} · {c['model']} · {c['engine']}") for c in found[:50]
                       if crforge or c["model"] == "board"]

    def choose(self, model, checkpoint="", opponent=None, opponent_checkpoint="", decks=None):
        """Set the model up to be watched or trained, on CRForge; the user starts it."""
        if self.running():
            return False
        self.engine.set_value("crforge")
        self.load()
        self.model.set_value(f"{model}|{checkpoint}")
        if opponent:
            self.opponent.set_value(f"{opponent}|{opponent_checkpoint}")
        self._own_deck(self.model, self.deck)
        for combo, name in zip((self.deck, self.opponent_deck), decks or ()):
            combo.set_value(name)
        return self.model.value() == f"{model}|{checkpoint}"

    @staticmethod
    def _own_deck(model, deck):
        """A model that knows one deck only gets that deck."""
        from royale.firstlight_sim import HOG_ONLY
        if str(model.value() or "").split("|", 1)[0] in HOG_ONLY:
            deck.set_value("hog")

    @staticmethod
    def _fill(combo, items):
        keep = combo.value()
        combo.blockSignals(True)
        combo.clear()
        combo._items = list(items)
        for value, key in items:
            combo.addItem(tr(key), value)
        combo.set_value(keep)
        if combo.currentIndex() < 0 and items:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)

    def engine_problem(self):
        """Why the chosen engine cannot play here, or ''. The other engine is never used in its place."""
        from royale import simulation
        row = next(r for r in simulation.status() if r["key"] == self.engine.value())
        return "" if row["battles"] else row["why"]

    def running(self):
        return self.process is not None

    def refresh(self):
        on = self.running()
        problem = self.engine_problem() if self._loaded and not on else ""
        for name in ("watch", "train"):
            self.buttons[name].setEnabled(not on and not problem and self._loaded)
        self.buttons["replay"].setEnabled(not on)
        for name in ("pause", "stop"):
            self.buttons[name].setEnabled(on and not self._stopping)
        self.buttons["pause"].setText(tr("sim_resume" if self.paused else "sim_pause"))
        for w in (self.engine, self.model, self.opponent, self.deck, self.opponent_deck, self.view):
            w.setEnabled(not on)
        if on:
            self.status.setText(tr("sim_stopping" if self._stopping else "sim_paused" if self.paused else
                                   "sim_running" if self._started else "sim_loading"))
        elif problem:
            self.status.setText(f"{tr('sim_engine_' + self.engine.value())}: {problem}")
        else:
            self.status.setText(self._error or tr("sim_ready"))

    # ------------------------------------------------------------------ the buttons
    def watch(self):
        (kind, path), (kind2, path2) = (c.value().split("|", 1) for c in (self.model, self.opponent))
        args = ["watch", "--engine", self.engine.value(), "--policy", kind, "--opponent", kind2, "--battles", "1000000",
                "--deck", self.deck.value(), "--opponent-deck", self.opponent_deck.value(),
                "--seed", str(int(time.time()) % 1_000_000)]
        for flag, value in (("--policy-checkpoint", path), ("--opponent-checkpoint", path2)):
            if value:
                args += [flag, value]
        self.start(args + (["--headless"] if self.view.value() else []))

    def train(self):
        from royale.firstlight_sim import HOG_ONLY
        if self.model.value().split("|", 1)[0] in HOG_ONLY:
            self.deck.set_value("hog")                    # while it learns it plays the other side too
            self.opponent_deck.set_value("hog")
        (kind, path), (kind2, path2) = (c.value().split("|", 1) for c in (self.model, self.opponent))
        args = ["train", "--engine", self.engine.value(), "--run", time.strftime("run-%Y%m%d-%H%M%S"),
                "--deck", self.deck.value(), "--opponent-deck", self.opponent_deck.value(), "--policy", kind, "--opponent", kind2,
                "--seed", str(int(time.time()) % 1_000_000)]
        for flag, value in (("--policy-checkpoint", path), ("--opponent-checkpoint", path2)):
            if value:
                args += [flag, value]
        self.start(args + (["--headless"] if self.view.value() else []))

    def choose_replay(self):
        from royale import sim_session
        sim_session.REPLAYS.mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getOpenFileName(self, tr("sim_replay"), str(sim_session.REPLAYS), "JSON (*.json)")
        if path:
            self.replay(path)

    def replay(self, path):
        from royale import sim_session
        try:
            row = sim_session.load_replay(path)
        except (OSError, ValueError) as error:
            self._error = str(error)
            self.status.setText(self._error)
            return
        self.start(["replay", "--file", str(path)], engine=row["engine"])

    def toggle_pause(self):
        if not self.running():
            return
        self.paused = not self.paused
        self.command("pause" if self.paused else "resume")
        self.refresh()

    def stop(self):
        if not self.running() or self._stopping:
            return
        self._stopping, process = True, self.process
        self.command("stop")
        QTimer.singleShot(STOP_MS, lambda: process is self.process and process.kill())
        self.refresh()

    def shutdown(self):
        """The app is closing: nothing is left running."""
        if self.process is not None:
            process, self._killed = self.process, True
            process.kill()
            process.waitForFinished(2000)

    # ------------------------------------------------------------------ the simulation process
    @staticmethod
    def python(engine):
        from royale import simulation
        if engine == "crforge":
            return str(simulation.CRFORGE_PYTHON)
        python = Path(sys.executable)
        return str(python.with_name("python.exe") if python.name.lower() == "pythonw.exe" else python)

    def start(self, args, engine=None):
        from royale import simulation
        if self.running():
            return
        self.paused, self.log, self.history, self._buffer, self._error, self._killed = False, [], [], b"", "", False
        self._stopping = self._started = False
        self.job = args[0]
        self.arena.clear()
        for text in (*self.seats, self.decisions, self.stats, self.clock):
            text.setText("")
        self.process = p = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONUTF8", "1")
        python = self.python(engine or self.engine.value())
        if python == str(simulation.CRFORGE_PYTHON):
            for name in simulation.OTHER_PYTHON:
                environment.remove(name)
        p.setProcessEnvironment(environment)
        LOG.parent.mkdir(parents=True, exist_ok=True)
        p.setStandardErrorFile(str(LOG))
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._finished)
        p.errorOccurred.connect(self._failed)
        p.start(python,
                ["-u", str(SRC / "royale/sim_session.py"), *args, "--speed", str(self.speed.value())])
        self.refresh()

    def command(self, cmd, **more):
        if self.process is not None and self.process.state() != QProcess.NotRunning:
            self.process.write(json.dumps({"cmd": cmd, **more}).encode() + b"\n")

    def _read(self):
        if self.process is None:
            return
        self._buffer += bytes(self.process.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        frame = None
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("event") == "frame":
                frame = event                         # only the newest is drawn: an older one is already past
                continue
            if event.get("event") == "battle":
                frame = None
            self.on_event(event)
        if frame is not None:
            self.on_event(frame)

    def _failed(self, error):
        if error == QProcess.FailedToStart and self.process is not None:
            self._error = self.process.errorString()
            self._ended()

    def _finished(self, code, _status):
        self._read()
        if code and not self._error and not self._killed and not self._stopping:
            self._error = f"{tr('sim_failed')} ({code}): {self._last_words()}"
        self._ended()

    @staticmethod
    def _last_words():
        try:
            lines = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        except OSError:
            lines = []
        return lines[-1] if lines else str(LOG)

    def _ended(self):
        process, self.process, self.paused, self._stopping = self.process, None, False, False
        if process is not None:
            process.deleteLater()
        if self.job == "train" and not self._killed:
            self.load()
        self.refresh()

    # ------------------------------------------------------------------ what it shows
    def on_event(self, e):
        kind = e.get("event")
        if kind in ("battle", "training") and not self._started:
            self._started = True
            self.refresh()
        if kind == "frame":
            self.arena.show_state(e)
            m, s = divmod(int(e["seconds"]), 60)
            self.clock.setText(f"{tr('sim_engine_' + e['engine'])} · {m}:{s:02d} · "
                               f"{tr('sim_balance')} {e['balance']:+.2f}")
            for seat, text in enumerate(self.seats):
                hand = " · ".join(f"<b>{card_name(c['card'])}</b> {c['cost']}" if c["ready"] else
                                  f"<span style='color:{TOKENS['dim']}'>{card_name(c['card'])} {c['cost']}</span>"
                                  for c in e["hands"][seat])
                towers = " / ".join(f"{t:.0%}" for t in e["towers"][seat])
                text.setText(f"{tr('sim_elixir')} <b>{e['elixir'][seat]:.1f}</b> · {tr('sim_towers')} {towers}"
                             f"<br>{hand}")
        elif kind == "decision":
            self.arena.mark(e)
            sure = f" · {e['confidence']:.0%}" if e.get("confidence") is not None else ""
            self.log = [f"<span style='color:{SIDES[e['seat']].name()}'>●</span> {card_name(e['card'])} "
                        f"({e['x']}, {e['y']}){sure}", *self.log][:8]
            self.decisions.setText("<br>".join(self.log))
        elif kind == "battle":
            self.arena.clear()
        elif kind == "result":
            won = {0: "sim_blue_won", 1: "sim_red_won"}.get(e["winner"], "sim_draw")
            line = f"<b>{tr(won)}</b>"
            if "same_as_recorded" in e:
                line += " · " + tr("sim_replay_same" if e["same_as_recorded"] else "sim_replay_differs")
            self._add(line)
        elif kind == "training":
            self._add(f"{tr('sim_train')} · {e['run']} · {e['model']} · {e['device']}")
        elif kind == "status":
            self._add(tr("sim_evaluating"))
        elif kind == "score":
            self._add(f"{tr('sim_blue')} {e['wins']} – {e['losses']} {tr('sim_red')} · {tr('sim_draw')} {e['draws']}")
        elif kind == "iteration":
            ev = e.get("evaluation")
            line = (f"#{e['iteration']} · {tr('sim_reward')} {e['return']:+.3f} · {e['wins']}/{e['battles']}"
                    f" · {e['decisions_per_s']}/s")
            if ev and ev["games"]:
                low, high = ev["win_rate_95"]
                line += f" · <b>{tr('sim_vs_start')} {ev['win_rate']:.0%}</b> ({low:.0%}–{high:.0%})"
            self._add(line)
        elif kind in ("error", "fault"):
            self._error = e["text"]
            self.status.setText(self._error)

    def _add(self, line):
        self.history = [line, *self.history][:6]
        self.stats.setText("<br>".join(self.history))
