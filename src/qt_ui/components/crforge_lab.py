"""
CRForge's training, beside its window: what the training that FirstLight's Training page asked for is doing, and the
buttons that pause, stop, show and compare it.

Every number is what the process that trains (royale.sim_session) counted. What was not measured is shown as not measured.
"""
import json
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from royale.deck_catalog import display_cards, variant_key

from ..i18n import on_lang, tr
from ..theme import TOKENS
from ..widgets import IconButton, label
from ..screens.base import page

SRC = Path(__file__).resolve().parents[2]
CARDS = SRC.parent / "assets/royale/cards"
LOG = Path.home() / ".CoC_Bot/royale_ai/simulation.log"
STOP_MS = 10_000                                      # a stop the process did not follow by then ends it
QUIET_S = 120                                         # no step for this long is shown as such
HANG_S = 2_000                                        # and this long is a hang: past FirstLight's own 30 min for learning
RESTARTS = 2                                          # times a training that failed goes on from its last round
# Shown with the details hidden: what the training is, how far it is and how well it does. Errors and warnings always.
SUMMARY = ("lab_name", "lab_deck", "lab_parent", "lab_phase", "lab_progress", "lab_battles", "lab_wld", "lab_sim_speed",
           "lab_time", "lab_eval_rate", "lab_checkpoint", "lab_faulted", "lab_skipped_short")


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


def clock(seconds):
    m, s = divmod(int(seconds), 60)
    return f"{m // 60}:{m % 60:02d}:{s:02d}"


class TrainingPanel(QWidget):
    measured = Signal(dict)
    mirror = Signal(dict)                             # a battle CRForge's window can follow, or the end of one
    changed = Signal(str)                             # one line about what is going on
    saved = Signal()                                  # a new version, or the training is over

    def __init__(self):
        super().__init__()
        self.process = self.job = None
        self.paused = self._killed = self._stopping = self._started = self._hung = False
        self._buffer, self._error, self.info, self.pc = b"", "", {}, {}
        self.args, self.restarts, self.recovered = [], 0, ""
        outer, v = page(8)
        own = QVBoxLayout(self)
        own.setContentsMargins(0, 0, 0, 0)
        own.addWidget(outer)
        grid, self.buttons = QGridLayout(), {}
        for n, (name, icon, key, act) in enumerate((("pause", "pause", "sim_pause", self.toggle_pause),
                                                    ("stop", "stop", "lab_stop", self.stop),
                                                    ("compare", "chart", "lab_compare", self.compare),
                                                    ("folder", "folder", "lib_go_folder", self.open_folder))):
            b = self.buttons[name] = IconButton(icon, key, size=14)
            b.setMinimumHeight(34)
            b.clicked.connect(lambda _c=False, act=act: act())
            grid.addWidget(b, n // 2, n % 2)
        self.show_battle = IconButton("eye", "lab_show", size=14)
        self.show_battle.setCheckable(True)
        self.show_battle.setMinimumHeight(34)
        grid.addWidget(self.show_battle, 2, 0, 1, 2)
        self.details = IconButton("info", "lab_details_show", size=14)
        self.details.setCheckable(True)                   # hidden at first: the summary is enough to follow it
        self.details.setMinimumHeight(30)
        self.details.clicked.connect(lambda _c=False: self.refresh())
        grid.addWidget(self.details, 3, 0, 1, 2)
        v.addLayout(grid)
        self.status = label("", wrap=True)
        v.addWidget(self.status)
        self.cards = DeckRow((30, 36))
        v.addWidget(self.cards)
        self.results, self.compared = self._text(), self._text()
        v.addWidget(self.results)
        v.addWidget(self.compared)
        v.addStretch(1)
        self.measured.connect(self._measured)
        self.meter = QTimer(self)
        self.meter.setInterval(4000)
        self.meter.timeout.connect(self._measure)
        on_lang(self.refresh)
        self.refresh()

    @staticmethod
    def _text():
        text = QLabel()
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        text.setAlignment(Qt.AlignTop)
        return text

    def running(self):
        return self.process is not None

    def training(self):
        return self.running() and self.job == "train"

    def refresh(self):
        on = self.running()
        for name in ("pause", "stop"):
            self.buttons[name].setEnabled(on and not self._stopping)
        self.buttons["pause"].setText(tr("sim_resume" if self.paused else "sim_pause"))
        self.buttons["compare"].setEnabled(not on and bool(self.info.get("checkpoint")))
        self.buttons["folder"].setEnabled(bool(self.info.get("file")))
        self.show_battle.setEnabled(self.training())
        self.show_battle.setText(tr("lab_hide" if self.show_battle.isChecked() else "lab_show"))
        self.details.setText(tr("lab_details_hide" if self.details.isChecked() else "lab_details_show"))
        if on:
            self.status.setText(tr("sim_stopping" if self._stopping else "sim_paused" if self.paused else
                                   "sim_running" if self._started else "sim_loading"))
            quiet = self.info.get("quiet", 0)
            if not self.paused and not self._stopping and quiet >= QUIET_S and self.info.get("phase") != "learning":
                self.status.setText(tr("lab_quiet").format(s=int(quiet)))
            if self.recovered:
                self.status.setText(self.status.text() + " · " + self.recovered)
        else:
            self.status.setText(self._error or tr("lab_done" if self.info else "lab_idle"))
        self._results()

    # ------------------------------------------------------------------ what it can be told
    def train(self, args, show):
        self.show_battle.setChecked(bool(show))
        self.compared.setText("")
        self.restarts, self.recovered = 0, ""
        self.start(args)

    def compare(self, checkpoint=None):
        """The trained version against the one it started from, and both against a rival and decks it never trained on."""
        checkpoint = checkpoint or self.info.get("checkpoint_file")
        if checkpoint and not self.running():
            info = self.info
            self.start(["compare", "--checkpoint", str(checkpoint), "--seeds", "2"])
            self.info = info
            self.refresh()

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.info["file"]).parent)))

    def toggle_pause(self):
        if not self.running():
            return
        self.paused = not self.paused
        self.command("pause" if self.paused else "resume")
        self.refresh()

    def stop(self):
        """Every finished round is saved already."""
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

    # ------------------------------------------------------------------ the process
    @staticmethod
    def python():
        from royale import simulation
        return str(simulation.CRFORGE_PYTHON)

    def start(self, args):
        from royale import simulation
        if self.running():
            return
        self.paused = self._killed = self._stopping = self._started = self._hung = False
        self._buffer, self._error, self.job, self.info, self.args = b"", "", args[0], {}, list(args)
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
        p.start(self.python(), ["-u", str(SRC / "royale/sim_session.py"), *args])
        self.refresh()

    def command(self, cmd, **more):
        if self.process is not None and self.process.state() != QProcess.NotRunning:
            self.process.write(json.dumps({"cmd": cmd, **more}).encode() + b"\n")

    def _read(self):
        if self.process is None:
            return
        *lines, self._buffer = (self._buffer + bytes(self.process.readAllStandardOutput())).split(b"\n")
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            self.on_event(event)

    def _failed(self, error):
        if error == QProcess.FailedToStart and self.process is not None:
            self._error = self.process.errorString()
            self._ended()

    def _finished(self, code, _status):
        self._read()
        if self._hung:
            self._error = tr("lab_hung").format(s=HANG_S)
        if code and not self._error and not self._killed and not self._stopping:
            self._error = f"{tr('sim_failed')} ({code}): {self._last_words()}"
        again = self.go_on_args() if (code or self._hung) and not self._killed and not self._stopping else None
        self._ended()
        if again and not self._killed:
            self.restarts += 1
            self.recovered = tr("lab_recovered").format(n=self.restarts, why=self._error[:160])
            self.start(again)

    def go_on_args(self):
        """After a failure: the same training from its last saved round, when that is safe -> arguments or None.
        Only a training that finished a round since it last started: one that fails at once would fail again."""
        i, args = self.info, self.args
        if (self.job != "train" or self.restarts >= RESTARTS or "--run" not in args
                or i.get("iteration", 0) <= i.get("from", 0)):
            return None
        done = i["iteration"] - i["from"]
        common = args[:args.index("--run")]
        for flag, left in (("--iterations", lambda v: int(v) - done),
                           ("--minutes", lambda v: float(v) - (time.monotonic() - i["began"]) / 60)):
            if flag in common:
                at = common.index(flag) + 1
                common[at] = str(left(common[at]))
                if float(common[at]) <= 0:
                    return None
        return [*common, "--run", i["run"], "--resume"]

    @staticmethod
    def _last_words():
        try:
            lines = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        except OSError:
            lines = []
        return lines[-1] if lines else str(LOG)

    def _ended(self):
        process, self.process = self.process, None
        if process is not None:
            process.deleteLater()
        self.meter.stop()
        self._stopping = self.paused = False
        if self._killed:                              # the app is closing: its parts may be gone already
            return
        self.refresh()
        self.changed.emit(self.status.text())
        self.saved.emit()

    # ------------------------------------------------------------------ what it says
    def on_event(self, e):
        kind = e.get("event")
        if kind in ("mirror", "mirror_end", "mirror_differs"):
            self.mirror.emit(e)
            return
        if kind == "alive":
            self.info["quiet"] = e["quiet"]
            if e["quiet"] >= HANG_S and not e["paused"] and self.process is not None and not self._stopping:
                self._hung = True                         # it has not moved for half an hour: ended, and gone on from
                self.process.kill()
            self.refresh()
            return
        if kind == "training":
            self._started = True
            self.info = {**e, "evaluations": [], "began": time.monotonic(), "from": e["iteration"],
                         "skipped": self.info.get("skipped", [])}
            self.cards.show_deck(e["deck"])
            self.refresh()
        elif kind == "status":
            self.info["phase"] = e["text"]
            self._results()
            self.changed.emit(self.line())
        elif kind == "memory":
            self.info["parallel"] = e["parallel"]
            self.status.setText(tr("lab_memory").format(n=e["parallel"], free=e["free"]))
        elif kind == "iteration":
            row = Path(e["checkpoint"])
            self.info.update(last={**e, "when": time.strftime("%H:%M:%S")}, totals=e["totals"], iteration=e["iteration"], checkpoint=e["checkpoint"],
                             file=e["file"], parallel=e["parallel"], league=e.get("league"),
                             checkpoint_file=str(row / ("weights.npz" if self.info.get("model") == "board" else "policy.pt")))
            if e.get("evaluation"):
                self.info["evaluations"] = [*self.info.get("evaluations", ()), (e["iteration"], e["evaluation"])]
            self.refresh()
            self.changed.emit(self.line())
            self.saved.emit()
        elif kind == "progress":
            self._started = True
            self.status.setText(f"{tr('lab_measuring')} {e['what']}: {e['done']}/{e['of']}")
        elif kind == "comparison":
            self.compared.setText(self.comparison(e))
        elif kind == "skipped":
            self.info["skipped"] = [*self.info.get("skipped", ()), *e["rows"]]
            self._results()
        elif kind in ("error", "fault"):
            self._error = e["text"]
            self.status.setText(self._error)

    def line(self):
        """For FirstLight's own page, which is in English."""
        i = self.info
        return f"Training {i.get('title', '')}: round {i.get('iteration', 0)}, {i.get('phase', 'starting')}."

    def _measure(self):
        threading.Thread(target=lambda: self.measured.emit(resources()), daemon=True, name="resources").start()

    def _measured(self, pc):
        self.pc = pc
        if self.training():
            self._results()

    @staticmethod
    def rate(e):
        if not e or not e.get("games"):
            return tr("lib_v_unmeasured")
        low, high = e["win_rate_95"]
        return f"<b>{e['win_rate']:.0%}</b> · {e['wins']}–{e['losses']}–{e['draws']} ({low:.0%}–{high:.0%})"

    def progress(self):
        """Rounds done of those asked for, or the minutes asked for."""
        i = self.info
        done = i.get("iteration", 0) - i.get("from", 0)
        if i.get("minutes"):
            return f"{done} · {i['minutes']:g} {tr('lab_minutes')}"
        return f"{done}/{i['rounds']}" if i.get("rounds") else str(done)

    def left(self):
        """About how many seconds of training are left, or None."""
        i = self.info
        done, passed = i.get("iteration", 0) - i.get("from", 0), time.monotonic() - i.get("began", time.monotonic())
        if i.get("minutes"):
            return max(0.0, 60 * i["minutes"] - passed)
        return (i["rounds"] - done) * passed / done if done and i.get("rounds") else None

    @staticmethod
    def league(rows, name=str, most=4):
        """The rivals or decks it does worst against first."""
        from royale.league import League
        shown = sorted(rows.items(), key=lambda r: League.rate(r[1]))[:most]
        return "<br>".join(f"{name(k)}: {w[0]}–{w[1]}–{w[2]}" for k, w in shown)

    def _results(self):
        from royale import bridge, sim_train
        i = self.info
        if "run" not in i:
            self.results.setText("")
            return
        t, last = i.get("totals") or {}, i.get("last") or {}
        fought = sum(t.get(k, 0) for k in ("wins", "losses", "draws"))
        trained = Path(i["parent"]).with_name("manifest.json").is_file()
        left = self.left() if self.training() else None
        rows = [("lab_name", f"<b>{i['title']}</b>"),
                ("lab_kind", tr("lab_learning")),
                ("lab_deck", bridge.name_of(i["deck"]) or tr("eng_own_deck")),
                ("lab_parent", bridge.model_title(i["model"], i["parent"] if trained else "")
                 + (f" · {tr('lab_scratch')}" if i.get("scratch") else "")),
                ("lab_phase", tr("lab_phase_" + i.get("phase", "playing"))),
                ("lab_progress", self.progress()),
                ("lab_against", last.get("rival") or (tr("lab_auto") if i["mode"] == "league" else
                                                      i["against"] or tr("lab_itself"))),
                ("lab_battles", f"{t.get('battles', 0):.0f} · {i['parallel']} {tr('lab_together')}"
                                + (f" · {tr('lab_faults')} {t['faults']:.0f}" if t.get("faults") else "")),
                ("lab_wld", f"{t.get('wins', 0):.0f}–{t.get('losses', 0):.0f}–{t.get('draws', 0):.0f}"
                            + (f" ({t['wins'] / fought:.0%})" if fought else "")),
                ("lab_steps", f"{i.get('iteration', 0)} · {tr('lab_updates')} {t.get('updates', 0):.0f} · "
                              f"{tr('lab_choices')} {t.get('decisions', 0):,.0f}"),
                ("sim_reward", f"{last['return']:+.3f}" if last else "—"),
                ("lab_sim_speed", f"×{last['battle_speed']:.0f} · {last['steps_per_s']} {tr('lab_steps_s')} · "
                                  f"{last['battles_per_minute']} {tr('lab_per_minute')}" if last else "—"),
                ("lab_learn_speed", f"{last['seconds'] - last['play_seconds']:.0f} s · {last['decisions_per_s']} "
                                    f"{tr('lab_choices_s')}" if last else "—"),
                ("lab_time", clock(t.get("seconds", 0)) + (f" · {tr('lab_left')} ~{clock(left)}" if left is not None else "")),
                ("lab_eval_rate", self.rate(i["evaluations"][-1][1]) if i.get("evaluations") else tr("lib_v_unmeasured"))]
        if i.get("evaluations"):
            n, e = max(i["evaluations"], key=lambda x: sim_train.lead(x[1]))
            rows.append(("lab_best", f"#{n} · {tr('lab_proven' if sim_train.lead(e) > 0.5 else 'lab_not_proven')}"))
        for key, kind, name in (("lab_hard_decks", "decks", bridge.deck_title), ("lab_hard_rivals", "rivals", str)):
            if (i.get("league") or {}).get(kind):
                rows.append((key, self.league(i["league"][kind], name)))
        pc = self.pc
        words = [f"CPU {pc['cpu']:.0f}%" if "cpu" in pc else "", f"RAM {pc['ram']:.0f}%" if "ram" in pc else "",
                 f"GPU {pc['gpu']:.0f}% ({pc['vram'] / 1024:.1f}/{pc['vram_total'] / 1024:.1f} GB)"
                 if "vram_total" in pc else ""]
        rows.append(("lab_pc", " · ".join(w for w in words if w) or "—"))
        shown = self.details.isChecked()
        rows.append(("lab_checkpoint", (last.get("when") or "—") + (f"<br>{i.get('file', '—')}" if shown else "")))
        plans = last.get("plans") or {}
        if plans.get("decisions with actions"):
            several = plans["decisions with actions"] - plans.get("decisions with 1 actions", 0)
            rows.append(("lab_plans", tr("lab_plans_text").format(n=several, of=plans["decisions with actions"],
                                                                  late=plans.get("not legal when its turn came", 0))))
        rows.append(("lab_log", str(LOG)))
        warn = TOKENS.get("warn", "#F59E0B")
        if last.get("fault_notes"):
            rows.append(("lab_faulted", f"<span style='color:{warn}'>" + "<br>".join(last["fault_notes"]) + "</span>"))
        if i.get("skipped"):
            rows.append(("lab_skipped_short", f"<span style='color:{warn}'>{tr('lab_skipped').format(n=len(i['skipped']))}"
                                              + (":<br>" + "<br>".join(i["skipped"][:12]) if shown else "") + "</span>"))
        if not shown:
            rows = [r for r in rows if r[0] in SUMMARY]
        self.results.setText("<table cellspacing='3'>" + "".join(
            f"<tr><td style='color:{TOKENS['muted']}'>{tr(k)}</td><td>{text}</td></tr>" for k, text in rows) + "</table>")

    def comparison(self, c):
        out = [f"<b>{tr('lab_compared')}</b>"]
        for row in c["rows"]:
            if row["what"] == "original":
                out.append(f"{tr('lab_vs_original')}: {self.rate(row['new'])}")
                continue
            if row["what"] == "skipped":
                out.append(f"{row['rival']}: {tr('lab_skipped_rival')}")
                continue
            out.append(f"{row['rival']} ({tr('lab_' + row['what'])}):<br>&nbsp;&nbsp;{tr('lab_new')}: "
                       f"{self.rate(row['new'])}<br>&nbsp;&nbsp;{tr('lab_old')}: {self.rate(row['old'])}")
        return "<br>".join(out)
