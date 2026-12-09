"""Clash Farmer Ultimate pages added in 7.0: Dashboard, Card Database, Knowledge Center, Replay Analysis, Performance.

Each reads a system that exists (royale.card_intel, deck_library, deck_support, evidence, match_history,
replay_center, the model manager); none plays, trains or changes anything by itself.
"""
import json
import os
import subprocess
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QGridLayout, QHBoxLayout, QHeaderView, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .pages import NO_WINDOW, Page, in_background
from .widgets import Card, CardTile, Tabs, button, combo, pill, scroll_page, search, text

LABEL_KIND = {"VERIFIED": "ok", "RECORDED": "mute", "EXPERIMENTAL": "warn", "NOT RUN": "mute", "REJECTED": "bad"}


def kpi(parent_layout, name, value="–", hint=""):
    c = Card(margins=14, spacing=2)
    c.v.addWidget(text(name, "uDim"))
    val = text(value, "uTitle")
    c.v.addWidget(val)
    sub = text(hint, "uDim", wrap=True)
    c.v.addWidget(sub)
    parent_layout.addWidget(c)
    return val, sub


def table(headers, min_height=360):
    t = QTableWidget(0, len(headers))
    t.setObjectName("uTable")
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    t.horizontalHeader().setMinimumSectionSize(36)
    t.horizontalHeader().setStretchLastSection(True)
    t.setMinimumHeight(min_height)
    t.setWordWrap(True)
    return t


def fill(t, rows):
    t.setSortingEnabled(False)
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, c in enumerate(row):
            item = QTableWidgetItem()
            if isinstance(c, (int, float)) and not isinstance(c, bool):
                item.setData(Qt.DisplayRole, c)
            else:
                item.setText("" if c is None else str(c))
                if len(item.text()) > 40:
                    item.setToolTip(item.text())
            t.setItem(i, j, item)
    t.setSortingEnabled(True)
    t.resizeColumnsToContents()
    for j in range(t.columnCount() - 1):
        if t.columnWidth(j) > 340:
            t.setColumnWidth(j, 340)
    t.resizeRowsToContents()


# ------------------------------------------------------------------------------------------------------ Dashboard
class DashboardPage(Page):
    title = "Dashboard"

    def __init__(self, window):
        super().__init__(window)
        sa, v = scroll_page()
        self.v.addWidget(sa)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.k_model, self.k_model_sub = kpi(row, "AI model")
        self.k_decks, self.k_decks_sub = kpi(row, "Decks")
        self.k_cards, self.k_cards_sub = kpi(row, "Cards")
        self.k_hist, self.k_hist_sub = kpi(row, "Sessions")
        v.addLayout(row)
        go = QHBoxLayout()
        go.setSpacing(8)
        for caption, key, icon, role in (("Play", "play", "play", "uPrimary"), ("Decks", "decks", "layers", "uGhost"),
                                         ("Cards", "cards", "image", "uGhost"),
                                         ("Knowledge", "knowledge", "lightbulb", "uGhost"),
                                         ("Performance", "performance", "pulse", "uGhost")):
            b = button(caption, role, icon)
            b.clicked.connect(lambda _=False, k=key: window.go(k))
            go.addWidget(b)
        go.addStretch(1)
        v.addLayout(go)
        self.matrix = Card("Deck compatibility", "layers")
        self.matrix_text = text("Reading the deck sources…", "uMuted", wrap=True)
        self.matrix.v.addWidget(self.matrix_text)
        v.addWidget(self.matrix)
        self.ev = Card("What is verified, recorded and experimental", "check")
        self.ev_box = QVBoxLayout()
        self.ev_box.setSpacing(6)
        self.ev.v.addLayout(self.ev_box)
        v.addWidget(self.ev)
        v.addStretch(1)

    def on_show(self):
        m = self.window_.manager
        model = m.engine.value()
        problem = m.start_problem() if model else "no model"
        self.k_model.setText(model.name if model else "none")
        self.k_model_sub.setText("ready to start" if not problem else problem)
        self._bridge = in_background(self._read, self._show)

    @staticmethod
    def _read():
        from royale import card_intel, deck_library, deck_support, evidence, match_history
        decks, notes = deck_library.all_decks()
        return {"decks": decks, "matrix": deck_support.matrix(decks), "cards": card_intel.meta(),
                "hist": match_history.totals(match_history.history()), "evidence": evidence.items()}

    def _show(self, r):
        if isinstance(r, Exception):
            self.matrix_text.setText(f"Could not read: {r}")
            return
        self.k_decks.setText(str(len(r["decks"])))
        self.k_decks_sub.setText(f"{r['matrix']['Fully Supported']} fully supported")
        c = r["cards"]
        self.k_cards.setText(str(c["playable"]))
        self.k_cards_sub.setText(f"game data {c['version']} · checked {c['checked_against']}")
        h = r["hist"]
        self.k_hist.setText(str(h["sessions"]))
        self.k_hist_sub.setText(f"{h['with_result']} with a read result")
        self.matrix_text.setText("  ·  ".join(f"{k}: {v}" for k, v in r["matrix"].items())
                                 + "\nA deck is never supported for being listed: the level comes from the models "
                                   "trained on it and the training engine; evidence is shown beside it.")
        while self.ev_box.count():
            w = self.ev_box.takeAt(0)
            if w.layout():
                while w.layout().count():
                    x = w.layout().takeAt(0).widget()
                    if x:
                        x.deleteLater()
            elif w.widget():
                w.widget().deleteLater()
        for e in r["evidence"]:
            line = QHBoxLayout()
            line.setSpacing(8)
            p = pill(e["label"], LABEL_KIND.get(e["label"], "mute"))
            p.setFixedWidth(104)
            line.addWidget(p)
            t = text(f"{e['what']}: {e['result']}", "uText", wrap=True)
            t.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            line.addWidget(t, 1)
            self.ev_box.addLayout(line)


# ------------------------------------------------------------------------------------------------------ Cards
class CardsPage(Page):
    title = "Card Database"
    COLS = ["Card", "Elixir", "Kind", "Rarity", "Hitpoints", "Damage", "Hit (s)", "Speed", "Range", "Evo", "Hero",
            "Id"]

    def __init__(self, window):
        super().__init__(window)
        sa, v = scroll_page()
        self.v.addWidget(sa)
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.kind = Tabs(["All", "Troops", "Spells", "Buildings", "Evolutions", "Heroes"])
        self.kind.changed.connect(lambda _: self.refresh())
        bar.addWidget(self.kind)
        self.query = search("Search cards")
        self.query.textChanged.connect(lambda _: self.refresh())
        bar.addWidget(self.query, 1)
        v.addLayout(bar)
        self.meta = text("", "uDim", wrap=True)
        v.addWidget(self.meta)
        body = QHBoxLayout()
        body.setSpacing(14)
        self.table = table(self.COLS, 520)
        self.table.itemSelectionChanged.connect(self.show_card)
        body.addWidget(self.table, 1)
        self.detail = Card("Card", "image")
        self.detail.setMinimumWidth(300)
        self.detail.setMaximumWidth(380)
        tiles = QHBoxLayout()
        self.tiles = [CardTile(84, 100, caption=True) for _ in range(3)]
        for t in self.tiles:
            tiles.addWidget(t)
        tiles.addStretch(1)
        self.detail.v.addLayout(tiles)
        self.facts = text("Choose a card.", "uMuted", wrap=True)
        self.facts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.detail.v.addWidget(self.facts)
        self.detail.v.addStretch(1)
        body.addWidget(self.detail, 0)
        v.addLayout(body)
        self.rows = []

    def on_show(self):
        if not self.rows:
            self.refresh()

    def refresh(self):
        from royale import card_intel
        m = card_intel.meta()
        self.meta.setText(f"{m['playable']} cards the game shows · game data {m['version']} (RoyaleFish, "
                          f"Apache-2.0), costs checked against CRForge {m['checked_against']} · {m['conflicts']} "
                          "differences between sources, each with the value kept and why (select a card). Numbers are level 1.")
        q = self.query.text().casefold().strip()
        k = self.kind.index
        rows = []
        for c in card_intel.cards():
            if q and q not in c["name"].casefold() and q not in c["key"]:
                continue
            if (k == 1 and c["kind"] != "troop") or (k == 2 and c["kind"] != "spell") or \
                    (k == 3 and c["kind"] != "building") or (k == 4 and not c["evolution"]) or \
                    (k == 5 and not c["hero"]):
                continue
            rows.append(c)
        self.rows = rows
        fill(self.table, [[c["name"], _num(c["cost"]), c["kind"], c["rarity"], _num(c["hitpoints"]),
                           _num(c["damage"]), round(c["hit_ms"] / 1000, 2) if c.get("hit_ms") else None,
                           _num(c["speed"]), c.get("range_tiles"), "yes" if c["evolution"] else "",
                           "yes" if c["hero"] else "", c["id"]] for c in rows])
        self.table.sortItems(0, Qt.AscendingOrder)

    def show_card(self):
        from royale import card_intel
        sel = self.table.selectedItems()
        if not sel:
            return
        cid = int(self.table.item(sel[0].row(), len(self.COLS) - 1).text())
        c = card_intel.by_id(cid)
        name = c.get("vision_name") or c["key"]
        forms = [name] + ([name + ":evo"] if c["evolution"] else []) + ([name + ":hero"] if c["hero"] else [])
        for t, f in zip(self.tiles, forms + [None] * 3):
            t.set_card(f) if f else t.clear()
        lines = [f"{c['name']}  ·  id {c['id']}  ·  internal {c['internal']}",
                 f"{_num(c['cost'])} elixir {c['kind']}, {c['rarity']}"]
        if c.get("cost_by_version"):
            lines.append("cost by game version: " + ", ".join(f"{k}: {_num(v)}" for k, v in
                                                               c["cost_by_version"].items()))
        for label, key in (("hitpoints", "hitpoints"), ("damage", "damage"), ("range (tiles)", "range_tiles"),
                           ("radius (tiles)", "radius_tiles"), ("deploy (ms)", "deploy_ms"),
                           ("duration (ms)", "duration_ms"), ("count", "count")):
            if c.get(key) is not None:
                lines.append(f"{label}: {_num(c[key])}")
        if c.get("projectile"):
            p = c["projectile"]
            lines.append(f"projectile {p['name']}: speed {p.get('speed')}, radius {p.get('radius')}")
        if c.get("evolution"):
            lines.append(f"evolution: {c['evolution'].get('cycles')} cycles")
        if c.get("hero"):
            h = c["hero"]
            lines.append(f"hero ability {h['ability']}: {h.get('elixir')} elixir, cooldown {h.get('cooldown_ms')} ms")
        lines.append("targets: " + ", ".join(x for x, ok in (("air", c.get("attacks_air")),
                                                           ("ground", c.get("attacks_ground"))) if ok))
        conf = [x for x in card_intel.conflicts() if x["card"] == c["key"]]
        for x in conf:
            lines.append(f"source difference ({x['field']}): kept {x['kept']} - {x['why']}")
        lines.append(f"source: {c['source']}, game data {c['version']}")
        self.facts.setText("\n".join(lines))


def _num(v):
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


# ------------------------------------------------------------------------------------------------------ Knowledge
class KnowledgePage(Page):
    title = "Knowledge Center"

    def __init__(self, window):
        super().__init__(window)
        sa, v = scroll_page()
        self.v.addWidget(sa)
        bar = QHBoxLayout()
        self.tabs = Tabs(["Everything", "VERIFIED", "RECORDED", "EXPERIMENTAL", "NOT RUN", "REJECTED"])
        self.tabs.changed.connect(lambda _: self.show_items())
        bar.addWidget(self.tabs)
        bar.addStretch(1)
        r = button("Refresh", "uGhost", "refresh")
        r.clicked.connect(self.load)
        bar.addWidget(r)
        v.addLayout(bar)
        v.addWidget(text("VERIFIED: measured by a script in this repository (CRForge or offline). RECORDED: read from "
                         "real sessions as they were recorded. EXPERIMENTAL: built and tested, not active live. "
                         "NOT RUN: not measured yet. REJECTED: measured, not good enough, kept off.", "uDim",
                         wrap=True))
        self.table = table(["Label", "Area", "What", "Result", "Source"], 460)
        self.table.itemSelectionChanged.connect(self.show_detail)
        v.addWidget(self.table)
        self.detail = text("", "uMuted", wrap=True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.detail)
        v.addStretch(1)
        self.items = []

    def on_show(self):
        self.load()

    def load(self):
        self._bridge = in_background(lambda: __import__("royale.evidence", fromlist=["x"]).items(), self._got)

    def _got(self, items):
        if isinstance(items, Exception):
            self.detail.setText(f"Could not read the evidence: {items}")
            return
        self.items = items
        self.show_items()

    def show_items(self):
        want = self.tabs.buttons[self.tabs.index].text()
        self.shown = [e for e in self.items if want == "Everything" or e["label"] == want]
        fill(self.table, [[e["label"], e["area"], e["what"], e["result"], e.get("source") or ""] for e in self.shown])

    def show_detail(self):
        sel = self.table.selectedItems()
        if not sel:
            return
        what = self.table.item(sel[0].row(), 2).text()
        e = next((x for x in self.shown if x["what"] == what), None)
        if e:
            d = e.get("detail")
            self.detail.setText((e.get("scope") or "") + ("\n" + json.dumps(d.get("summary"), indent=1)[:3000]
                                                          if d else ""))


# ------------------------------------------------------------------------------------------------------ Replays
class ReplayPage(Page):
    title = "Replay Analysis"

    def __init__(self, window):
        super().__init__(window)
        sa, v = scroll_page()
        self.v.addWidget(sa)
        v.addWidget(text("Problems that repeat across the sessions played from this app. A test case gathers the "
                         "sessions and sample frames of one problem for review and a regression test; nothing is "
                         "changed automatically.", "uDim", wrap=True))
        self.table = table(["Problem", "Sessions", "Events", "Models", "Decks", "What to replay"], 280)
        v.addWidget(self.table)
        bar = QHBoxLayout()
        self.make = button("Make test case", "uPrimary", "plus")
        self.make.clicked.connect(self.make_case)
        bar.addWidget(self.make)
        opn = button("Open cases folder", "uGhost", "folder")
        opn.clicked.connect(self.open_folder)
        bar.addWidget(opn)
        bar.addStretch(1)
        r = button("Refresh", "uGhost", "refresh")
        r.clicked.connect(self.load)
        bar.addWidget(r)
        v.addLayout(bar)
        v.addWidget(text("Test cases", "uH2"))
        self.cases = table(["Case", "Problem", "Sessions", "Status", "Made"], 200)
        v.addWidget(self.cases)
        self.note = text("", "uDim", wrap=True)
        v.addWidget(self.note)
        v.addStretch(1)
        self.patterns = []

    def on_show(self):
        self.load()

    def load(self):
        def work():
            from royale import match_history, replay_center
            return replay_center.patterns(match_history.history()), replay_center.cases()
        self._bridge = in_background(work, self._got)

    def _got(self, r):
        if isinstance(r, Exception):
            self.note.setText(f"Sessions could not be read: {r}")
            return
        self.patterns, cases = r
        fill(self.table, [[p["kind"], len(p["sessions"]), p["events"], ", ".join(p["models"]),
                           ", ".join(p["decks"])[:80], p["hint"]] for p in self.patterns])
        fill(self.cases, [[c["id"], c["kind"], len(c["sessions"]), c["status"],
                           time.strftime("%Y-%m-%d %H:%M", time.localtime(c["made"]))] for c in cases])
        self.note.setText(f"{len(self.patterns)} repeated problems, {len(cases)} test cases.")

    def make_case(self):
        from royale import replay_center
        sel = self.table.selectedItems()
        if not sel:
            self.window_.toast.show_msg("Choose a problem first", "warn")
            return
        kind = self.table.item(sel[0].row(), 0).text()
        p = next(x for x in self.patterns if x["kind"] == kind)
        path = replay_center.make_case(p)
        self.window_.toast.show_msg(f"Test case saved: {path.name}", "ok")
        self.load()

    def open_folder(self):
        from royale import replay_center
        replay_center.CASES.mkdir(parents=True, exist_ok=True)
        os.startfile(str(replay_center.CASES))


# ------------------------------------------------------------------------------------------------------ Performance
def gpu_now():
    """(utilisation %, memory used MiB, memory total MiB, name) from nvidia-smi, or None."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,name",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3,
                             creationflags=NO_WINDOW).stdout.strip().splitlines()
        u, used, total, name = [x.strip() for x in out[0].split(",")]
        return float(u), float(used), float(total), name
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def percentiles(values):
    v = sorted(values)
    if not v:
        return None
    return tuple(round(v[min(len(v) - 1, int(q * len(v)))], 1) for q in (.5, .95, .99))


class PerformancePage(Page):
    title = "Performance Monitor"

    def __init__(self, window):
        super().__init__(window)
        sa, v = scroll_page()
        self.v.addWidget(sa)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.k_inf, self.k_inf_sub = kpi(row, "Inference p50 / p95 / p99")
        self.k_fps, self.k_fps_sub = kpi(row, "Decisions a second")
        self.k_cpu, self.k_cpu_sub = kpi(row, "CPU (app + worker)")
        self.k_ram, self.k_ram_sub = kpi(row, "RAM (app + worker)")
        self.k_gpu, self.k_gpu_sub = kpi(row, "GPU")
        v.addLayout(row)
        v.addWidget(text("Live numbers come from the running worker's own answers (inference_ms) and the processes "
                         "of this app; they are measured, not estimated. A sharper clock makes timings more exact; "
                         "it does not make inference faster.", "uDim", wrap=True))
        v.addWidget(text("Recorded sessions", "uH2"))
        self.table = table(["Session", "Model", "Inference p50", "p95", "Decisions", "Stale frames",
                            "Rejected frames"], 300)
        v.addWidget(self.table)
        v.addStretch(1)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self._gpu, self._gpu_at, self._busy = None, 0.0, False
        self._procs = {}

    def on_show(self):
        self.timer.start()
        self.tick()
        self._bridge2 = in_background(lambda: __import__("royale.match_history", fromlist=["x"]).history(),
                                      self._sessions)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def _sessions(self, rows):
        if isinstance(rows, Exception):
            return
        fill(self.table, [[r["started_text"], r["model"] or "", r["inference_ms_p50"], r["inference_ms_p95"],
                           r["decisions"], (r["outcomes"] or {}).get("stale_frame", 0),
                           (r["outcomes"] or {}).get("observation_rejected", 0)] for r in rows])

    def _proc(self, pid):
        import psutil
        p = self._procs.get(pid)
        if p is None:
            p = self._procs[pid] = psutil.Process(pid)
            p.cpu_percent(None)
        return p

    def tick(self):
        import psutil
        m = self.window_.manager
        q = percentiles(list(getattr(m, "inference_ms", ())))
        self.k_inf.setText(" / ".join(f"{x:.0f}" for x in q) + " ms" if q else "–")
        self.k_inf_sub.setText(f"last {len(getattr(m, 'inference_ms', ()))} answers" if q else "no model running")
        fps = m.inference_fps
        self.k_fps.setText(f"{fps:.1f}" if fps else "–")
        cpu = ram = 0.0
        pids = [os.getpid()]
        try:
            wpid = int(m.worker.processId())
            if wpid:
                pids.append(wpid)
        except (AttributeError, TypeError, ValueError):
            pass
        for pid in pids:
            try:
                p = self._proc(pid)
                cpu += p.cpu_percent(None)
                ram += p.memory_info().rss / 2 ** 20
            except psutil.Error:
                self._procs.pop(pid, None)
        self.k_cpu.setText(f"{cpu / psutil.cpu_count():.0f}%")
        self.k_cpu_sub.setText(f"{len(pids)} process(es), {psutil.cpu_count()} threads")
        self.k_ram.setText(f"{ram:.0f} MB")
        self.k_ram_sub.setText(f"system {psutil.virtual_memory().percent:.0f}% used")
        if time.monotonic() - self._gpu_at > 3 and not self._busy:
            self._busy = True
            self._gpu_at = time.monotonic()
            self._bridge = in_background(gpu_now, self._got_gpu)
        g = self._gpu
        self.k_gpu.setText(f"{g[0]:.0f}%" if g else "–")
        self.k_gpu_sub.setText(f"{g[1]:.0f} / {g[2]:.0f} MiB · {g[3]}" if g else "nvidia-smi not available")

    def _got_gpu(self, g):
        self._busy = False
        self._gpu = None if isinstance(g, Exception) else g
