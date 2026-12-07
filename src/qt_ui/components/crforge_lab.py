"""
CRForge's training page: fast battles, self-play, training a deck's specialist, going on with a training, comparing.

Everything shown is what the process that plays (royale.sim_session) said: a battle it read from CRForge, a number it
counted. What was not measured is shown as not measured.
"""
import json
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QProcess, QProcessEnvironment, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QSizePolicy, QVBoxLayout, QWidget)

from royale.deck_catalog import display_cards, variant_key

from ..i18n import on_lang, tr
from ..theme import TOKENS
from ..widgets import Combo, GlassCard, IconButton, label
from ..screens.base import page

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


def fill(combo, items):
    """The combo's choices, keeping the one that is chosen if it is still there."""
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


def version(c):
    return f"{c.get('title') or c['run']} · {c['name'].rpartition('/')[2]} · {c['model']}"


def models(found):
    """[(model|checkpoint, name)] the networks that play in CRForge, then what was trained here from them."""
    from royale import firstlight_sim
    base = [("board|", "sim_model_board")]
    base += [(f"{m['key']}|", m["name"]) for m in firstlight_sim.available() if not m["why"]]
    for path in sorted((Path.home() / ".CoC_Bot/models").glob("royale_board_*.npz")):
        base.append((f"board|{path}", path.stem))
    return base + [(f"{c['model']}|{c['path']}", version(c)) for c in found[:50]]


class DeckRow(QWidget):
    """The eight cards of a deck, as pictures, in order."""

    def __init__(self, size=(40, 48)):
        super().__init__()
        self.card, self.art = QSize(*size), {variant_key(p.stem): p for p in CARDS.glob("*.jpg")}
        self.shown = []
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(3)

    def show_deck(self, deck):
        while self.row.count():
            w = self.row.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        cards = [c.replace(":evo", "-ev1").replace(":hero", "-hero") for c in deck if not c.startswith("tower:")]
        self.shown = cards
        if not cards:
            return
        for (card, base, name, _form, _cost), entry in zip(display_cards(cards), cards):
            form = "evo" if entry.endswith("-ev1") else "hero" if entry.endswith("-hero") else ""
            box = QLabel()
            box.setFixedSize(self.card)
            box.setToolTip(name + (f" · {tr('lab_' + form)}" if form else ""))
            path = self.art.get(variant_key(card)) or self.art.get(variant_key(base))
            if path:
                box.setPixmap(QPixmap(str(path)).scaled(self.card, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            else:
                box.setText(name[:6])
            if form:
                box.setStyleSheet(f"border-bottom: 3px solid {'#C084FC' if form == 'evo' else '#FACC15'};")
            self.row.addWidget(box)
        tower = next((c.partition(":")[2] for c in deck if c.startswith("tower:")), "princess")
        self.row.addWidget(label(f"{tr('lab_tower')}: {tr('lab_tower_' + tower)}", "dim"))
        self.row.addStretch(1)


class Choices(QListWidget):
    """A list of which several can be ticked."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(118)

    def fill(self, items):
        ticked = set(self.values())
        self.clear()
        for value, key in items:
            item = QListWidgetItem(tr(key), self)
            item.setData(Qt.UserRole, value)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if value in ticked else Qt.Unchecked)

    def rows(self):
        return [self.item(n) for n in range(self.count())]

    def values(self):
        return [i.data(Qt.UserRole) for i in self.rows() if i.checkState() == Qt.Checked]

    def set_values(self, values):
        for i in self.rows():
            i.setCheckState(Qt.Checked if i.data(Qt.UserRole) in values else Qt.Unchecked)


def resources():
    """What the PC is busy with -> {"cpu", "ram", "gpu", "vram", "vram_total"}, each missing when it cannot be read."""
    out = {}
    try:
        import psutil
        out["cpu"], out["ram"] = psutil.cpu_percent(0.4), psutil.virtual_memory().percent
    except (ImportError, OSError):
        pass
    try:
        line = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
                               "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        out["gpu"], out["vram"], out["vram_total"] = (float(x) for x in line.strip().splitlines()[0].split(","))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return out


def run_name(title):
    """The folder of a training with this name."""
    name = "".join(c if c.isalnum() else "-" for c in title.strip()).strip("-")[:60]
    while "--" in name:
        name = name.replace("--", "-")
    return name


def clock(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m // 60}:{m % 60:02d}:{s:02d}"


JOBS = ("watch", "self", "frozen", "resume", "compare")
SHOWN = {"watch": ("model", "deck", "rival", "rival_deck", "view", "speed"),
         "self": ("model", "deck", "name", "parallel", "rounds", "view", "speed", "decks"),
         "frozen": ("model", "deck", "name", "parallel", "rounds", "view", "speed", "rivals", "decks"),
         "resume": ("run", "parallel", "rounds", "view", "speed"),
         "compare": ("version", "seeds", "rivals", "decks")}


class CRForgeLab(QWidget):
    measured = Signal(dict)

    def __init__(self):
        super().__init__()
        self.process = self.job = None
        self.paused, self.log, self.history = False, [], []
        self._buffer, self._error, self._killed, self._stopping, self._loaded = b"", "", False, False, False
        self._started, self.info, self.pc, self._found, self._decks = False, {}, {}, [], {}
        outer, v = page(12)
        own = QVBoxLayout(self)
        own.setContentsMargins(0, 0, 0, 0)
        own.addWidget(outer)
        setup = GlassCard("lab_title", "school", None, pad=14)
        self.what = Combo([(j, f"lab_job_{j}") for j in JOBS])
        self.help = label("", "sub", wrap=True)
        setup.add(self.what)
        setup.add(self.help)
        self.model, self.rival, self.deck, self.rival_deck = Combo([]), Combo([]), Combo([]), Combo([])
        self.run, self.version = Combo([]), Combo([])
        self.rivals, self.decks = Choices(), Choices()
        self.name = QLineEdit()
        self.parallel = Combo([(n, str(n)) for n in (2, 4, 8, 16, 24, 32)])
        self.parallel.set_value(8)
        self.rounds = Combo([(n, str(n)) for n in (1, 5, 10, 25, 50, 100)] + [(100000, "lab_no_end")])
        self.rounds.set_value(5)
        self.seeds = Combo([(n, str(2 * n)) for n in (1, 5, 10, 25)])
        self.seeds.set_value(5)
        self.speed = Combo([(1.0, "×1"), (2.0, "×2"), (4.0, "×4"), (8.0, "×8"), (0.0, "sim_speed_max")])
        self.view = Combo([(False, "sim_visual"), (True, "sim_headless")])
        self.fields, self.grid = {}, QGridLayout()
        for key, w in (("model", self.model), ("version", self.version), ("run", self.run), ("deck", self.deck),
                       ("rival", self.rival), ("rival_deck", self.rival_deck), ("name", self.name),
                       ("parallel", self.parallel), ("rounds", self.rounds), ("seeds", self.seeds),
                       ("view", self.view), ("speed", self.speed), ("rivals", self.rivals), ("decks", self.decks)):
            box = self.fields[key] = QWidget()
            inside = QVBoxLayout(box)
            inside.setContentsMargins(0, 0, 0, 0)
            inside.setSpacing(3)
            inside.addWidget(label(key=f"lab_{key}", role="sub"))
            inside.addWidget(w)
        hold = QWidget()
        hold.setLayout(self.grid)
        setup.add(hold)
        self.cards = DeckRow()
        setup.add(self.cards)
        row, self.buttons = QHBoxLayout(), {}
        for name, icon, key, kind, act in (("start", "play", "lab_start", "go", self.begin),
                                           ("pause", "pause", "sim_pause", None, self.toggle_pause),
                                           ("stop", "stop", "sim_stop", None, self.stop),
                                           ("replay", "film", "sim_replay", None, self.choose_replay)):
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
        self.results, self.stats, self.saved, self.decisions = (self._text(h) for h in (300, 90, 90, 130))
        self.seats = [self._text(54), self._text(54)]
        for text, key, icon in ((self.results, "lab_results", "chart"), (self.stats, "sim_stats", "pulse"),
                                (self.saved, "sim_checkpoints", "save"), (self.seats[1], "sim_red", "bot"),
                                (self.seats[0], "sim_blue", "bot"), (self.decisions, "sim_decisions", "brain")):
            card = GlassCard(key, icon, None, pad=10)
            card.add(text)
            side.addWidget(card)
        side.addStretch(1)
        body.addLayout(side, 3)
        hold = QWidget()
        hold.setLayout(body)
        v.addWidget(hold, 1)
        self.speed.currentIndexChanged.connect(lambda _i: self.command("speed", value=self.speed.value()))
        self.what.currentIndexChanged.connect(lambda _i: self._chosen_job())
        for model, deck in ((self.model, self.deck), (self.rival, self.rival_deck)):
            model.currentIndexChanged.connect(lambda _i, m=model, d=deck: self._own_deck(m, d))
        for combo in (self.deck, self.run, self.version):
            combo.currentIndexChanged.connect(lambda _i: self._show_deck())
        self.measured.connect(self._measured)
        self.meter = QTimer(self)
        self.meter.setInterval(4000)
        self.meter.timeout.connect(self._measure)
        self._arrange()
        on_lang(self._arrange)

    @staticmethod
    def _text(height):
        text = QLabel()
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        text.setMinimumHeight(height)
        text.setAlignment(Qt.AlignTop)
        return text

    def _chosen_job(self):
        """Training starts out fast and unseen, a battle to watch at the game's speed."""
        training = self.what.value() in ("self", "frozen", "resume")
        self.view.set_value(training)
        self.speed.set_value(0.0 if training else 1.0)
        self._arrange()

    def _arrange(self):
        """Only what the chosen job uses is shown."""
        shown = SHOWN[self.what.value()]
        for box in self.fields.values():
            self.grid.removeWidget(box)
            box.setVisible(False)
        small = [k for k in shown if k not in ("rivals", "decks")]
        for n, key in enumerate(small):
            self.grid.addWidget(self.fields[key], n // 4, n % 4)
        for n, key in enumerate(k for k in shown if k not in small):
            self.grid.addWidget(self.fields[key], len(small) // 4 + 1, 2 * n, 1, 2)
        for key in shown:
            self.fields[key].setVisible(True)
        self.help.setText(tr(f"lab_help_{self.what.value()}"))
        self.name.setPlaceholderText(tr("lab_name_hint"))
        self._show_deck()
        self.refresh()

    # ------------------------------------------------------------------ what can be chosen
    def load(self):
        """The decks, and every network that plays in CRForge."""
        from royale import bridge, sim_train
        self._decks = bridge.decks()
        decks = [(n, bridge.deck_title(n)) for n in self._decks]
        for combo in (self.deck, self.rival_deck):
            fill(combo, decks)
        self.decks.fill(decks)
        found = self._found = sim_train.checkpoints()
        base, extra = models(found), [("random|", "sim_model_random"), ("wait|", "sim_model_wait")]
        fill(self.model, base)
        fill(self.rival, base + extra)
        if not self._loaded:
            for combo in (self.model, self.rival):
                if combo.findData("general|") >= 0:
                    combo.set_value("general|")
        self.rivals.fill(base)
        runs = {}
        for c in found:
            if c.get("goes_on"):
                runs.setdefault(c["run"], c)
        fill(self.run, [(n, version(c)) for n, c in runs.items()])
        fill(self.version, [(c["path"], version(c)) for c in found])
        self._list_saved()
        self._loaded = True
        self._show_deck()
        self.refresh()

    def _list_saved(self):
        from royale import sim_train
        lines, seen = [], set()
        for c in self._found:
            if c["run"] in seen:
                continue
            seen.add(c["run"])
            top = sim_train.best([r for r in self._found if r["run"] == c["run"]])
            line = (f"<b>{c.get('title') or c['run']}</b> · {c['model']} · #{c['iteration']} · "
                    f"{tr('lib_v_battles').format(n=c.get('battles', 0))}")
            if top:
                proven = tr("lab_proven" if sim_train.lead(top["evaluation"]) > 0.5 else "lab_not_proven")
                line += f"<br>&nbsp;&nbsp;{tr('lab_best')} #{top['iteration']}: {self.rate(top['evaluation'])} · {proven}"
            lines.append(line)
        self.saved.setText("<br>".join(lines[:6]) or tr("sim_no_checkpoints"))

    def _row(self):
        """The trained version that is chosen, where the job is about one."""
        job = self.what.value()
        if job == "resume":
            return next((c for c in self._found if c["run"] == self.run.value() and c.get("goes_on")), None)
        return next((c for c in self._found if c["path"] == self.version.value()), None) if job == "compare" else None

    def _show_deck(self):
        if not self._loaded:
            return
        row = self._row()
        self.cards.show_deck(row["deck"] if row else [] if self.what.value() in ("resume", "compare") else
                             self._decks.get(self.deck.value(), []))

    def choose(self, model, checkpoint="", opponent=None, opponent_checkpoint="", decks=None, job=None):
        """Sets a job up with what was chosen elsewhere. The user starts it."""
        if self.running():
            return False
        self.load()
        made = next((c for c in self._found if checkpoint and Path(c["path"]) == Path(checkpoint)), None)
        self.what.set_value(job or ("resume" if made and made.get("goes_on") else "watch"))
        if made and made.get("goes_on"):
            self.run.set_value(made["run"])
        self.model.set_value(f"{model}|{checkpoint}")
        if opponent:
            rival = f"{opponent}|{opponent_checkpoint}"
            self.rival.set_value(rival)
            self.rivals.set_values([rival])
        self._own_deck(self.model, self.deck)
        for combo, name in zip((self.deck, self.rival_deck), decks or ()):
            combo.set_value(name)
        if decks:
            self.decks.set_values([decks[1]])
        self._show_deck()
        return self.model.value() == f"{model}|{checkpoint}"

    def _is_hog(self, name):
        from royale.simulation import cards_of
        return name in self._decks and sorted(cards_of(self._decks[name])) == sorted(cards_of(self._decks["hog"]))

    def _own_deck(self, model, deck):
        """A model that knows one deck only gets that deck, in whichever of its forms is chosen."""
        from royale.firstlight_sim import HOG_ONLY
        if str(model.value() or "").split("|", 1)[0] in HOG_ONLY and not self._is_hog(deck.value()):
            deck.set_value("hog")

    @staticmethod
    def engine_problem():
        """Why CRForge cannot play here, or ''. No other engine is used in its place."""
        from royale import simulation
        row = next(r for r in simulation.status() if r["key"] == "crforge")
        return "" if row["battles"] else row["why"]

    def running(self):
        return self.process is not None

    def refresh(self):
        on = self.running()
        problem = self.engine_problem() if self._loaded and not on else ""
        self.buttons["start"].setEnabled(not on and not problem and self._loaded)
        self.buttons["replay"].setEnabled(not on)
        for name in ("pause", "stop"):
            self.buttons[name].setEnabled(on and not self._stopping)
        self.buttons["pause"].setText(tr("sim_resume" if self.paused else "sim_pause"))
        for w in (self.what, self.model, self.rival, self.deck, self.rival_deck, self.run, self.version, self.rivals,
                  self.decks, self.name, self.parallel, self.rounds, self.seeds, self.view):
            w.setEnabled(not on)
        if on:
            self.status.setText(tr("sim_stopping" if self._stopping else "sim_paused" if self.paused else
                                   "sim_running" if self._started else "sim_loading"))
        else:
            self.status.setText(f"CRForge: {problem}" if problem else self._error or tr("sim_ready"))

    def _refuse(self, key):
        self._error = tr(key)
        self.status.setText(self._error)

    # ------------------------------------------------------------------ the buttons
    def begin(self):
        getattr(self, f"_begin_{self.what.value()}")()

    def _common(self):
        return ["--engine", "crforge", "--seed", str(int(time.time()) % 1_000_000)] + (
            ["--headless"] if self.view.value() else [])

    def _begin_watch(self):
        (kind, path), (kind2, path2) = (c.value().split("|", 1) for c in (self.model, self.rival))
        args = ["watch", *self._common(), "--policy", kind, "--opponent", kind2, "--battles", "1000000",
                "--deck", self.deck.value(), "--opponent-deck", self.rival_deck.value()]
        for flag, value in (("--policy-checkpoint", path), ("--opponent-checkpoint", path2)):
            if value:
                args += [flag, value]
        self.start(args)

    def _training(self, mode):
        from royale import sim_train
        from royale.firstlight_sim import HOG_ONLY
        kind, path = self.model.value().split("|", 1)
        title = self.name.text().strip() or f"{self.deck.currentText()} {time.strftime('%Y-%m-%d %H-%M')}"
        run = run_name(title)
        if not run or (sim_train.HOME / run).exists():
            self._refuse("lab_name_taken")
            return None
        theirs = self.decks.values() or [self.deck.value()]
        if kind in HOG_ONLY:
            self._own_deck(self.model, self.deck)         # playing itself it has the rival's deck too
            if mode != "frozen" or not self.rivals.values():
                theirs = [n for n in theirs if self._is_hog(n)] or [self.deck.value()]
        args = ["train", *self._common(), "--run", run, "--title", title, "--mode", mode, "--policy", kind,
                "--deck", self.deck.value(), "--battles", str(self.parallel.value()),
                "--iterations", str(self.rounds.value()), "--opponents", *theirs]
        return args + (["--policy-checkpoint", path] if path else [])

    def _begin_self(self):
        args = self._training("self")
        if args:
            self.start(args)

    def _begin_frozen(self):
        args = self._training("frozen")
        if args:
            rivals = self.rivals.values()
            self.start(args + (["--rivals", *rivals] if rivals else []))

    def _begin_resume(self):
        if not self.run.value():
            self._refuse("lab_nothing_to_resume")
            return
        self.start(["train", *self._common(), "--run", self.run.value(), "--resume",
                    "--battles", str(self.parallel.value()), "--iterations", str(self.rounds.value())])

    def _begin_compare(self):
        if not self.version.value():
            self._refuse("lab_nothing_to_resume")
            return
        args = ["compare", "--checkpoint", self.version.value(), "--seeds", str(self.seeds.value())]
        for flag, values in (("--rivals", self.rivals.values()), ("--opponents", self.decks.values())):
            if values:
                args += [flag, *values]
        self.start(args)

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
            if row["engine"] != "crforge":
                raise ValueError(tr("lab_other_engine"))
        except (OSError, ValueError) as error:
            self._error = str(error)
            self.status.setText(self._error)
            return
        self.start(["replay", "--file", str(path)])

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
    def python():
        from royale import simulation
        return str(simulation.CRFORGE_PYTHON)

    def start(self, args):
        from royale import simulation
        if self.running():
            return
        self.paused, self.log, self.history, self._buffer, self._error, self._killed = False, [], [], b"", "", False
        self._stopping = self._started = False
        self.job, self.info = args[0], {}
        self.arena.clear()
        for text in (*self.seats, self.decisions, self.stats, self.clock, self.results):
            text.setText("")
        self.process = p = QProcess(self)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONUTF8", "1")
        for name in simulation.OTHER_PYTHON:
            environment.remove(name)
        p.setProcessEnvironment(environment)
        LOG.parent.mkdir(parents=True, exist_ok=True)
        p.setStandardErrorFile(str(LOG))
        p.readyReadStandardOutput.connect(self._read)
        p.finished.connect(self._finished)
        p.errorOccurred.connect(self._failed)
        self.meter.start()
        p.start(self.python(),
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
        self.meter.stop()
        if process is not None:
            process.deleteLater()
        if self.job in ("train", "compare") and not self._killed:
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
            self.clock.setText(f"CRForge · {m}:{s:02d} · "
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
            self.info = {**e, "evaluations": []}
            self._results()
        elif kind == "status":
            self.info["phase"] = e["text"]
            self._results()
        elif kind == "score":
            self._add(f"{tr('sim_blue')} {e['wins']} – {e['losses']} {tr('sim_red')} · {tr('sim_draw')} {e['draws']}")
        elif kind == "iteration":
            self.info.update(last=e, totals=e["totals"], iteration=e["iteration"], checkpoint=e["checkpoint"])
            if e.get("evaluation"):
                self.info["evaluations"] = [*self.info.get("evaluations", ()), (e["iteration"], e["evaluation"])]
            self._results()
            self._add(f"#{e['iteration']} · {tr('sim_reward')} {e['return']:+.3f} · "
                      f"{e['wins']}–{e['losses']}–{e['draws']} · KL {e['kl']:.4f}")
        elif kind == "progress":
            self._started = True
            self.status.setText(f"{tr('lab_measuring')} {e['what']}: {e['done']}/{e['of']}")
        elif kind == "comparison":
            self.results.setText(self.comparison(e))
        elif kind in ("error", "fault"):
            self._error = e["text"]
            self.status.setText(self._error)

    def _add(self, line):
        self.history = [line, *self.history][:6]
        self.stats.setText("<br>".join(self.history))

    # ------------------------------------------------------------------ the results, as they were counted
    def _measure(self):
        threading.Thread(target=lambda: self.measured.emit(resources()), daemon=True, name="resources").start()

    def _measured(self, pc):
        self.pc = pc
        if self.job == "train" and self.running():
            self._results()

    @staticmethod
    def rate(e):
        if not e or not e.get("games"):
            return tr("lib_v_unmeasured")
        low, high = e["win_rate_95"]
        return f"<b>{e['win_rate']:.0%}</b> · {e['wins']}–{e['losses']}–{e['draws']} ({low:.0%}–{high:.0%})"

    def _results(self):
        from royale import bridge, sim_train
        i = self.info
        if "run" not in i:
            return
        t, last = i.get("totals") or {}, i.get("last") or {}
        fought = sum(t.get(k, 0) for k in ("wins", "losses", "draws"))
        trained = Path(i["parent"]).with_name("manifest.json").is_file()
        rows = [("lab_name", f"<b>{i['title']}</b>"),
                ("lab_parent", bridge.model_title(i["model"], i["parent"] if trained else "")),
                ("lab_mode", tr(f"lab_job_{i['mode']}") if i["mode"] in JOBS else i["mode"]),
                ("lab_deck", bridge.name_of(i["deck"]) or ", ".join(i["deck"])),
                ("lab_against", i["against"] or tr("lab_itself")),
                ("lab_decks", ", ".join(bridge.deck_title(n) for n in i["opponents"])),
                ("lab_phase", tr("lab_phase_" + i.get("phase", "playing"))),
                ("lab_battles", f"{t.get('battles', 0):.0f} · {tr('lab_wld')} {t.get('wins', 0):.0f}–"
                                f"{t.get('losses', 0):.0f}–{t.get('draws', 0):.0f}"
                                + (f" · {tr('lab_faults')} {t['faults']:.0f}" if t.get("faults") else "")),
                ("lab_train_rate", f"{t['wins'] / fought:.0%}" if fought else "—"),
                ("lab_eval_rate", self.rate(i["evaluations"][-1][1]) if i.get("evaluations") else tr("lib_v_unmeasured")),
                ("lab_steps", f"{i.get('iteration', 0)} · {tr('lab_updates')} {t.get('updates', 0):.0f} · "
                              f"{tr('lab_choices')} {t.get('decisions', 0):,.0f}"),
                ("lab_sim_speed", f"×{last['battle_speed']:.1f} · {i['parallel']} {tr('lab_together')}" if last else "—"),
                ("lab_learn_speed", f"{last['seconds'] - last['play_seconds']:.0f} s" if last else "—"),
                ("lab_time", clock(t.get("seconds", 0))),
                ("lab_checkpoint", i.get("checkpoint", "—"))]
        if i.get("evaluations"):
            n, e = max(i["evaluations"], key=lambda x: sim_train.lead(x[1]))
            rows.append(("lab_best", f"#{n} · {tr('lab_proven' if sim_train.lead(e) > 0.5 else 'lab_not_proven')}"))
        pc = self.pc
        words = [f"CPU {pc['cpu']:.0f}%" if "cpu" in pc else "", f"RAM {pc['ram']:.0f}%" if "ram" in pc else "",
                 f"GPU {pc['gpu']:.0f}% ({pc['vram'] / 1024:.1f}/{pc['vram_total'] / 1024:.1f} GB)"
                 if "vram_total" in pc else ""]
        rows.append(("lab_pc", " · ".join(w for w in words if w) or "—"))
        self.results.setText("<table cellspacing='3'>" + "".join(
            f"<tr><td style='color:{TOKENS['muted']}'>{tr(k)}</td><td>{text}</td></tr>" for k, text in rows) + "</table>")

    def comparison(self, c):
        out = [f"<b>{tr('lab_compared')}</b>"]
        for row in c["rows"]:
            if row["what"] == "original":
                out.append(f"{tr('lab_vs_original')}: {self.rate(row['new'])}")
                continue
            out.append(f"{row['rival']} ({tr('lab_' + row['what'])}):<br>&nbsp;&nbsp;{tr('lab_new')}: "
                       f"{self.rate(row['new'])}<br>&nbsp;&nbsp;{tr('lab_old')}: {self.rate(row['old'])}")
        return "<br>".join(out)
