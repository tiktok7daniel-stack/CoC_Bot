"""The pages of Clash Farmer Ultimate.

Every control here drives a system that already exists; nothing is re-implemented:
- Play drives the one RoyaleModelManager of the Live page (model, deck, mode, Start / Stop / F9);
- Decks reads royale.deck_library; Models reads royale.model_manager; History reads royale.match_history;
- Training, Simulation, Live and Diagnostics host the classic screens themselves.
"""
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFileDialog, QSizePolicy, QGridLayout, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QMessageBox, QPushButton, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import icons
from ..theme import TOKENS
from .widgets import (Card, CardTile, DeckRow, StatusRow, Tabs, button, combo, pill, scroll_page, search, set_pill,
                      spin, text)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Page(QWidget):
    title = ""
    subtitle = ""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(0)

    def on_show(self):
        pass


class _Bridge(QObject):
    done = Signal(object)


def in_background(work, then):
    """Run work() on a thread; then(result) on the UI thread."""
    bridge = _Bridge()
    bridge.done.connect(then)
    holder = {"bridge": bridge}

    def run():
        try:
            result = work()
        except Exception as e:                    # shown by the caller, never swallowed silently
            result = e
        try:
            holder["bridge"].done.emit(result)
        except RuntimeError:                      # the page (and its bridge) was closed while this ran
            pass
    threading.Thread(target=run, daemon=True).start()
    return bridge


def heading(v, title, subtitle=""):
    v.addWidget(text(title, "uTitle"))
    if subtitle:
        v.addWidget(text(subtitle, "uSub", wrap=True))


# ------------------------------------------------------------------------------------------------------ Play
class PlayPage(Page):
    title = "Play"

    def __init__(self, window):
        super().__init__(window)
        self.m = window.manager
        sa, v = scroll_page()
        self.v.addWidget(sa)

        # session card: what will be played, the device, Start / Stop
        top = Card()
        row = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(4)
        self.headline = text("", "uH2")
        left.addWidget(self.headline)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.device_row = StatusRow("Device")
        line.addWidget(self.device_row)
        self.change_device = button("Choose emulator", "uGhost", "refresh")
        self.change_device.clicked.connect(lambda: self.m.pick_device())
        line.addWidget(self.change_device)
        line.addStretch(1)
        left.addLayout(line)
        row.addLayout(left, 1)
        self.watch = button("Watch only", "uGhost", "eye", "The model reads the screen and shows its decisions; no taps")
        self.watch.clicked.connect(self.m.start.click)
        self.go = button("Start", "uPrimary", "play")
        self.go.setMinimumWidth(150)
        self.go.clicked.connect(self.m.auto_button.click)
        self.halt = button("Stop", "uGhost", "stop")
        self.halt.clicked.connect(self.stop)
        self.estop = button("F9  Emergency stop", "uDanger", "power", "Stops play, the match loop and the analysis "
                                                                         "(F9 works anywhere in Windows)")
        self.estop.clicked.connect(self.m.emergency_stop)
        for b in (self.watch, self.halt, self.estop, self.go):
            row.addWidget(b)
        top.v.addLayout(row)
        self.state = text("", "uMuted", wrap=True)
        top.v.addWidget(self.state)
        v.addWidget(top)

        # choices: model, deck, mode, matches
        pick = Card("Session", "sliders")
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        self.model = combo()
        self.model.setModel(self.m.engine.model())
        self.deck = combo()
        self.deck.setModel(self.m.deck.model())
        self.mode = combo()
        self.mode.setModel(self.m.auto_mode.model())
        self.matches = spin(1, 50, self.m.auto_matches.value(), " matches")
        for col, (cap, w) in enumerate((("AI model", self.model), ("Deck", self.deck), ("Mode", self.mode),
                                        ("Matches", self.matches))):
            grid.addWidget(text(cap, "uDim"), 0, col)
            grid.addWidget(w, 1, col)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 3)
        grid.setColumnStretch(2, 2)
        pick.v.addLayout(grid)
        self.reason = text("", "uMuted", wrap=True)
        pick.v.addWidget(self.reason)
        v.addWidget(pick)
        self._link(self.model, self.m.engine)
        self._link(self.deck, self.m.deck)
        self._link(self.mode, self.m.auto_mode)
        self.matches.valueChanged.connect(self.m.auto_matches.setValue)
        self.m.auto_matches.valueChanged.connect(self.matches.setValue)

        # the deck: eight cards and what they are
        deck_card = Card("Deck", "layers")
        self.facts = QHBoxLayout()
        self.facts.setSpacing(8)
        self.archetype = pill("", "mute")
        self.elixir = pill("", "mute")
        self.cycle = pill("", "mute")
        self.compat = pill("", "ok")
        for p in (self.archetype, self.elixir, self.cycle, self.compat):
            self.facts.addWidget(p)
        self.facts.addStretch(1)
        open_decks = button("Deck library", "uGhost", "list")
        open_decks.clicked.connect(lambda: window.go("decks"))
        self.facts.addWidget(open_decks)
        if deck_card.head:
            deck_card.head.addLayout(self.facts)
        self.cards = DeckRow(96, 116)
        deck_card.v.addWidget(self.cards)
        self.deck_note = text("", "uDim", wrap=True)
        deck_card.v.addWidget(self.deck_note)
        v.addWidget(deck_card)

        # what is happening now
        live = Card("Now", "pulse")
        self.now = text("", "uText", wrap=True)
        self.decision = text("", "uMuted", wrap=True)
        live.v.addWidget(self.now)
        live.v.addWidget(self.decision)
        to_live = button("Open Live view", "uGhost", "eye")
        to_live.clicked.connect(lambda: window.go("live"))
        live.v.addWidget(to_live, 0, Qt.AlignLeft)
        v.addWidget(live)
        v.addStretch(1)

        self.m.deck.currentIndexChanged.connect(self.render)
        self.m.engine.currentIndexChanged.connect(self.render)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.render()

    @staticmethod
    def _link(mine, theirs):
        mine.setCurrentIndex(theirs.currentIndex())

        def to_theirs(i):
            if theirs.currentIndex() != i:
                theirs.setCurrentIndex(i)

        def to_mine(i):
            if mine.currentIndex() != i:
                mine.blockSignals(True)
                mine.setCurrentIndex(i)
                mine.blockSignals(False)
        mine.currentIndexChanged.connect(to_theirs)
        theirs.currentIndexChanged.connect(to_mine)

    def stop(self):
        self.m.play_stop.click()
        if self.m.analyzing:
            self.m.stop.click()

    def render(self, *_):
        from royale import deck_library as L
        cards = list(self.m.deck.currentData() or ())
        self.cards.set_cards(cards)
        mode = self.mode.currentText() or "Training Camp"
        self.headline.setText(f"{mode} · {self.deck.currentText() or 'no deck'}")
        if cards:
            kind, win = L.archetype(cards)
            set_pill(self.archetype, kind + (f" · {win}" if win else ""), "mute")
            avg, cyc = L.average_elixir(cards), L.cycle_cost(cards)
            set_pill(self.elixir, f"{avg} avg elixir" if avg else "elixir unknown", "mute")
            set_pill(self.cycle, f"{cyc} cycle" if cyc else "", "mute")
            self.cycle.setVisible(bool(cyc))
            unknown = [c for c in cards if not L.card(c)]
            self.deck_note.setText(("Cards the app has no data for: " + ", ".join(unknown)) if unknown else
                                   "Set this deck in the game before Start; Start checks it against the screen.")
        model = self.m.engine.value()
        problem = self.m.start_problem() if model else ""
        set_pill(self.compat, f"Plays with {model.name}" if model and not problem else (problem or "No model"),
                 "ok" if model and not problem else "warn")

    def tick(self):
        if not self.isVisible():
            return
        m = self.m
        running = bool(m.autoplay is not None and getattr(m.autoplay, "running", False))
        analyzing = m.analyzing
        self.go.setEnabled(m.auto_button.isEnabled() and not running)
        self.watch.setEnabled(m.start.isEnabled() and not analyzing)
        self.halt.setEnabled(running or analyzing)
        self.reason.setText(m.start_reason.text())
        self.reason.setVisible(bool(m.start_reason.text()))
        self.state.setText(m.auto_status.text() or m.status.text() or
                           ("Playing" if running else "Watching" if analyzing else "Ready. Nothing starts by itself."))
        fps = m.inference_fps
        self.now.setText(f"Model answers {fps:.1f} frames/s" if fps else "The model is not running.")
        self.decision.setText(m.decision.text() or m.last_proposal or "")
        row = None
        try:
            from ..components.emulator_picker import configured, remembered
            row = remembered(m.store.APP, m.store.account) or configured(m.store.APP, m.store.account)
        except Exception:
            row = None
        if row:
            self.device_row.set(f"{row.get('emulator')} #{row.get('index')}", "ok" if analyzing or running else "idle")
        else:
            self.device_row.set("not chosen", "warn")

    def on_show(self):
        self.render()
        self.tick()


# ------------------------------------------------------------------------------------------------------ Decks
class DeckCard(Card):
    def __init__(self, page, deck):
        super().__init__(margins=14, spacing=8)
        self.deck = deck
        head = QHBoxLayout()
        head.setSpacing(8)
        name = text(deck["name"], "uH2")
        name.setToolTip(deck["name"])
        name.setMinimumWidth(80)
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(name, 1)
        star = QPushButton("Favourite" if deck.get("favorite") else "Add to favourites")
        star.setObjectName("uGhost")
        star.setCheckable(True)
        star.setChecked(bool(deck.get("favorite")))
        star.setIcon(icons.icon("check" if deck.get("favorite") else "plus", TOKENS["text"], 14))
        star.clicked.connect(lambda: page.toggle_favorite(deck))
        head.addWidget(star)
        self.v.addLayout(head)
        facts = QHBoxLayout()
        facts.setSpacing(6)
        facts.addWidget(pill(deck["archetype"] + (f" · {deck['win_condition']}" if deck.get("win_condition") else ""),
                             "mute"))
        if deck.get("average_elixir"):
            facts.addWidget(pill(f"{deck['average_elixir']} elixir", "mute"))
        src = {"model": "AI model deck", "custom": "Custom", "featured": "Featured", "archive": "Replay archive",
               "meta": "Meta set"}
        facts.addWidget(pill(src.get(deck["source"], deck["source"]), "mute"))
        if deck.get("variants", 1) > 1:
            facts.addWidget(pill(f"{deck['variants']} variants", "mute"))
        facts.addStretch(1)
        self.v.addLayout(facts)
        sup = deck.get("support") or {}
        level = sup.get("level", "Not Tested")
        kind = {"Fully Supported": "ok", "Experimentally Supported": "warn", "Requires Training": "mute",
                "Unsupported": "bad"}.get(level, "mute")
        status = QHBoxLayout()
        status.setSpacing(6)
        lv = pill(level, kind)
        lv.setToolTip(sup.get("why", "") + (f" · game data {deck['game_version']}" if deck.get("game_version") else ""))
        status.addWidget(lv)
        ev = sup.get("evidence", "not tested")
        if ev.startswith("CRForge"):
            short = f"CRForge: {ev.count('CRForge')} model run(s)"
        elif ev == "simulates":
            short = "Runs in CRForge"
        else:
            short = ev.capitalize()
        evp = pill(short, "ok" if ev.startswith("CRForge") else "mute")
        evp.setToolTip("Simulation evidence (not real matches): " + ev)
        status.addWidget(evp)
        if deck.get("games") and deck.get("win_rate") is not None:
            rec = pill(f"Recorded {deck['win_rate'] * 100:.0f}%", "mute")
            rec.setToolTip(f"{deck['win_rate'] * 100:.1f}% of {deck['games']} games recorded in the replay archive")
            status.addWidget(rec)
        status.addStretch(1)
        self.v.addLayout(status)
        row = DeckRow(56, 67, caption=False, spacing=5)
        row.set_cards(deck["cards"])
        self.v.addWidget(row)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        if deck.get("models"):
            use = button("Use in Play", "uPrimary")
            use.clicked.connect(lambda: page.use(deck))
            actions.addWidget(use)
        if deck.get("copy_url"):
            copy = button("Copy link", "uGhost", "copy")
            copy.clicked.connect(lambda: page.copy_link(deck))
            actions.addWidget(copy)
        if (deck.get("support") or {}).get("level") == "Requires Training":
            tr_ = button("Train", "uGhost", "school", "Open the Training Lab to train a model on this deck")
            tr_.clicked.connect(lambda: page.train(deck))
            actions.addWidget(tr_)
        if deck["source"] == "custom":
            rm = button("Delete", "uGhost", "trash")
            rm.clicked.connect(lambda: page.delete(deck))
            actions.addWidget(rm)
        actions.addStretch(1)
        if deck.get("models"):
            who = text("Played by: " + ", ".join(deck["models"]), "uDim", wrap=True)
            who.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.v.addWidget(who)
        if deck.get("notes"):
            n = text("Not verified: " + "; ".join(deck["notes"]), "uDim", wrap=True)
            n.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.v.addWidget(n)
        self.v.addLayout(actions)


class DecksPage(Page):
    title = "Decks"
    PAGE = 24

    def __init__(self, window):
        super().__init__(window)
        sa, v = scroll_page()
        self.v.addWidget(sa)
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.tabs = Tabs(["Supported", "All decks", "Meta set", "Custom", "Favourites"])
        self.tabs.changed.connect(lambda _: self.refresh(reset=True))
        bar.addWidget(self.tabs)
        bar.addStretch(1)
        v.addLayout(bar)
        bar2 = QHBoxLayout()
        bar2.setSpacing(10)
        self.query = search("Search decks, cards or archetypes")
        self.query.setMinimumWidth(160)
        self.query.textChanged.connect(lambda _: self._debounce.start())
        bar2.addWidget(self.query, 1)
        new = button("Build deck", "uGhost", "plus")
        new.clicked.connect(self.build)
        imp = button("Import link", "uGhost", "link")
        imp.clicked.connect(self.import_link)
        bar2.addWidget(new)
        bar2.addWidget(imp)
        v.addLayout(bar2)
        self.summary = text("", "uDim")
        v.addWidget(self.summary)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(14)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        v.addWidget(self.grid_host)
        self.more = button("Show more", "uGhost")
        self.more.clicked.connect(lambda: self.refresh(reset=False))
        v.addWidget(self.more, 0, Qt.AlignHCenter)
        v.addStretch(1)
        self.shown = 0
        self.decks = []
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(lambda: self.refresh(reset=True))
        self._loaded = False

    def on_show(self):
        if not self._loaded:
            self._loaded = True
            self.summary.setText("Reading the deck sources…")
            self._bridge = in_background(lambda: __import__("royale.deck_library", fromlist=["x"]).all_decks(),
                                         lambda _r: self.refresh(reset=True))

    def refresh(self, reset=True):
        from royale import deck_library as L
        source = {0: "supported", 1: None, 2: "meta", 3: "custom", 4: "favorites"}[self.tabs.index]
        if reset:
            self.decks, notes = L.all_decks(self.query.text(), source)
            self.shown = 0
            while self.grid.count():
                w = self.grid.takeAt(0).widget()
                if w:
                    w.deleteLater()
            note = (" · " + "; ".join(notes)) if notes else ""
            self.summary.setText(f"{len(self.decks)} decks{note}")
        start, end = self.shown, min(len(self.decks), self.shown + self.PAGE)
        for i in range(start, end):
            self.grid.addWidget(DeckCard(self, self.decks[i]), i // 2, i % 2)
        self.shown = end
        self.more.setVisible(self.shown < len(self.decks))

    def toggle_favorite(self, deck):
        from royale import deck_library as L
        L.set_favorite(deck["id"], not deck.get("favorite"))
        self.refresh(reset=True)

    def use(self, deck):
        """Select the deck's first model and the deck in Play."""
        m = self.window_.manager
        from royale import deck_library as L
        wanted = sorted(L.key(c) for c in deck["cards"])
        for i in range(m.engine.count()):
            if m.engine.itemData(i).name in deck["models"]:
                m.engine.setCurrentIndex(i)
                break
        for i in range(m.deck.count()):
            if sorted(L.key(c) for c in (m.deck.itemData(i) or ())) == wanted:
                m.deck.setCurrentIndex(i)
                break
        self.window_.go("play")

    def train(self, deck):
        """Put this deck (its base cards: the trainer plays base cards) in the Training Lab's deck list, chosen."""
        from royale import card_intel
        names = [(card_intel.get(c) or {}).get("vision_name") for c in deck["cards"]]
        if None in names:
            QMessageBox.warning(self, "Train", "This deck has a card the training engine does not know.")
            return
        lab = self.window_.screens.get("royale_training")
        box = getattr(lab, "training_deck", None)
        if box is None:
            QMessageBox.warning(self, "Train", "The Training Lab is not available in this build.")
            return
        value = tuple(names)
        i = box.findData(value)
        if i < 0:
            box.addItem(deck["name"], value)
            i = box.count() - 1
        box.setCurrentIndex(i)
        self.window_.go("training")
        self.window_.toast.show_msg(f"Training Lab: '{deck['name']}' chosen - press Train to start", "ok")

    def copy_link(self, deck):
        QApplication.clipboard().setText(deck["copy_url"])
        self.window_.toast.show_msg("Deck link copied", "ok")

    def delete(self, deck):
        from royale import deck_library as L
        L.delete_custom(deck["id"])
        self.refresh(reset=True)

    def import_link(self):
        from royale import deck_library as L
        link, ok = QInputDialog.getText(self, "Import deck", "Paste a Clash Royale deck link or 8 card ids:")
        if not ok or not link.strip():
            return
        try:
            cards = L.parse_link(link)
        except ValueError as e:
            QMessageBox.warning(self, "Import deck", str(e))
            return
        name, ok = QInputDialog.getText(self, "Import deck", "Deck name:", text=" · ".join(cards[:2]))
        if ok:
            L.save_custom(name, cards)
            self.tabs.select(3)

    def build(self):
        from royale import deck_library as L
        dlg = DeckBuilder(self)
        if dlg.exec() and dlg.result_cards:
            try:
                L.save_custom(dlg.name.text(), dlg.result_cards)
            except ValueError as e:
                QMessageBox.warning(self, "Build deck", str(e))
                return
            self.tabs.select(3)


class DeckBuilder(QDialog):
    """Pick eight cards from the app's card table (with their form)."""

    def __init__(self, parent):
        super().__init__(parent)
        from royale import deck_library as L
        from royale.brain import cards_db
        self.setWindowTitle("Build a deck")
        self.resize(880, 640)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.name = search("Deck name")
        top.addWidget(self.name, 1)
        self.filter = search("Filter cards")
        top.addWidget(self.filter, 1)
        v.addLayout(top)
        self.chosen = DeckRow(70, 84)
        v.addWidget(self.chosen)
        self.pick = []
        sa, inner = scroll_page((0, 0, 0, 0), 8)
        host = QWidget()
        self.board = QGridLayout(host)
        self.board.setSpacing(6)
        inner.addWidget(host)
        v.addWidget(sa, 1)
        names = sorted(cards_db() or {})
        self.buttons = []
        for i, n in enumerate(names):
            forms = [n] + [f"{n}:{f}" for f in ("evo", "hero")
                           if L.picture(f"{n}:{f}")[1] == f]
            for f in forms:
                tile = CardTile(62, 74, caption=False)
                tile.set_card(f)
                b = QPushButton()
                b.setObjectName("uGhost")
                b.setFixedSize(72, 84)
                lay = QVBoxLayout(b)
                lay.setContentsMargins(4, 4, 4, 4)
                lay.addWidget(tile)
                b.clicked.connect(lambda _=False, c=f: self.add(c))
                self.buttons.append((f, b))
        for i, (_, b) in enumerate(self.buttons):
            self.board.addWidget(b, i // 10, i % 10)
        self.filter.textChanged.connect(self.apply_filter)
        row = QHBoxLayout()
        undo = button("Remove last", "uGhost", "undo")
        undo.clicked.connect(self.remove_last)
        ok = button("Save deck", "uPrimary", "check")
        ok.clicked.connect(self.accept)
        row.addWidget(undo)
        row.addStretch(1)
        row.addWidget(ok)
        v.addLayout(row)
        self.result_cards = None

    def apply_filter(self, q):
        q = q.casefold().strip()
        for i, (n, b) in enumerate(self.buttons):
            b.setVisible(not q or q in n.casefold())

    def add(self, card):
        from royale import deck_library as L
        if len(self.pick) >= 8 or any(L.key(c) == L.key(card) for c in self.pick):
            return
        self.pick.append(card)
        self.chosen.set_cards(self.pick)

    def remove_last(self):
        if self.pick:
            self.pick.pop()
            self.chosen.set_cards(self.pick)

    def accept(self):
        if len(self.pick) != 8:
            QMessageBox.information(self, "Build a deck", "Pick 8 different cards.")
            return
        self.result_cards = list(self.pick)
        super().accept()


# ------------------------------------------------------------------------------------------------------ Models
class ModelsPage(Page):
    title = "AI Models"

    def __init__(self, window):
        super().__init__(window)
        sa, self.body = scroll_page()
        self.v.addWidget(sa)
        bar = QHBoxLayout()
        self.summary = text("", "uSub")
        bar.addWidget(self.summary, 1)
        lib = button("Model library", "uGhost", "bot")
        lib.clicked.connect(lambda: window.manager.open_library())
        reload_ = button("Reload", "uGhost", "refresh")
        reload_.clicked.connect(self.reload)
        bar.addWidget(lib)
        bar.addWidget(reload_)
        self.body.addLayout(bar)
        self.list_host = QWidget()
        self.list = QVBoxLayout(self.list_host)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(12)
        self.body.addWidget(self.list_host)
        self.body.addStretch(1)
        self._built = False

    def on_show(self):
        if not self._built:
            self.reload()

    def reload(self):
        self._built = True
        m = self.window_.manager
        while self.list.count():
            w = self.list.takeAt(0).widget()
            if w:
                w.deleteLater()
        ready = 0
        provider = _provider()
        for i in range(m.engine.count()):
            model = m.engine.itemData(i)
            if model is None:
                continue
            card = Card(margins=16, spacing=6)
            head = QHBoxLayout()
            head.addWidget(text(model.name, "uH2"), 1)
            problem = ""
            try:
                status = model.status
            except Exception as e:
                status = f"error: {e}"
            if status == "needs_files":
                problem = "weights missing"
            elif model.mode == "inventory":
                problem = "listed, not playable from here"
            kind = "ok" if not problem else "warn"
            ready += not problem
            head.addWidget(pill("Ready" if not problem else problem, kind))
            use = button("Select", "uGhost")
            use.clicked.connect(lambda _=False, k=i: (m.engine.setCurrentIndex(k), self.window_.go("play")))
            head.addWidget(use)
            card.v.addLayout(head)
            facts = [model.architecture, {"crforge": "plays in CRForge", "simulator": "simulator network",
                                          "reviewed": "reviewed checkpoint", "inventory": "inventory"}.get(
                model.mode, model.mode)]
            if model.trained:
                facts.append("trained on this PC")
            card.v.addWidget(text(" · ".join(f for f in facts if f), "uMuted", wrap=True))
            ck = model.checkpoint
            if ck:
                size = f"{ck.stat().st_size / 1e6:.1f} MB" if ck.is_file() else "missing"
                card.v.addWidget(text(f"Weights: {ck}  ({size})", "uDim", wrap=True))
            if model.cards:
                row = DeckRow(44, 53, caption=False, spacing=4)
                row.set_cards(model.cards)
                card.v.addWidget(row)
            self.list.addWidget(card)
        lat = m.inference_fps
        self.summary.setText(f"{ready} of {m.engine.count()} models ready · inference provider: {provider}"
                             + (f" · running at {lat:.1f} answers/s" if lat else ""))


def _provider():
    try:
        import onnxruntime as ort
        ps = ort.get_available_providers()
        return "CUDA (GPU)" if "CUDAExecutionProvider" in ps else ps[0] if ps else "none"
    except Exception:
        return "onnxruntime not in this Python (the model worker has its own)"


# ------------------------------------------------------------------------------------------------------ hosts
class HostPage(Page):
    """A page made of one or more classic screens (they keep all their behaviour), with tabs when there are two."""

    def __init__(self, window, screens, names=None):
        super().__init__(window)
        self.screens = screens
        outer = QVBoxLayout()
        outer.setContentsMargins(20, 4, 12, 10)
        outer.setSpacing(10)
        self.v.addLayout(outer)
        self.stack = QStackedWidget()
        if names and len(screens) > 1:
            self.tabs = Tabs(names)
            self.tabs.changed.connect(self.select)
            outer.addWidget(self.tabs, 0, Qt.AlignLeft)
        for s in screens:
            self.stack.addWidget(s)
        from PySide6.QtWidgets import QScrollArea, QFrame
        holder = QScrollArea()
        holder.setObjectName("uScroll")
        holder.setFrameShape(QFrame.NoFrame)
        holder.setWidgetResizable(True)
        holder.setWidget(self.stack)
        outer.addWidget(holder, 1)

    def select(self, i):
        self.stack.setCurrentIndex(i)
        self.screens[i].on_show()

    def on_show(self):
        self.stack.currentWidget().on_show()


# ------------------------------------------------------------------------------------------------------ History
class HistoryPage(Page):
    title = "Match History"

    def __init__(self, window):
        super().__init__(window)
        sa, v = scroll_page()
        self.v.addWidget(sa)
        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        self.kpi = {}
        for key, name in (("sessions", "Sessions"), ("wins", "Wins"), ("losses", "Losses"), ("draws", "Draws"),
                          ("win_rate", "Win rate"), ("crowns", "Crowns +/-"), ("plays", "Plays proposed")):
            c = Card(margins=14, spacing=2)
            c.v.addWidget(text(name, "uDim"))
            val = text("–", "uTitle")
            c.v.addWidget(val)
            self.kpi[key] = val
            tiles.addWidget(c)
        v.addLayout(tiles)
        bar = QHBoxLayout()
        self.note = text("", "uDim", wrap=True)
        bar.addWidget(self.note, 1)
        for caption, kind in (("Export CSV", "csv"), ("Export JSON", "json")):
            b = button(caption, "uGhost", "download")
            b.clicked.connect(lambda _=False, k=kind: self.export(k))
            bar.addWidget(b)
        r = button("Refresh", "uGhost", "refresh")
        r.clicked.connect(self.load)
        bar.addWidget(r)
        v.addLayout(bar)
        self.table = QTableWidget(0, 9)
        self.table.setObjectName("uTable")
        self.table.setHorizontalHeaderLabels(["Started", "Model", "Deck", "Result", "Crowns", "Duration",
                                              "Plays", "Problems", "Inference p50/p95"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMinimumHeight(420)
        v.addWidget(self.table, 1)
        self.rows = []

    def on_show(self):
        self.load()

    def load(self):
        self._bridge = in_background(lambda: __import__("royale.match_history", fromlist=["x"]).history(),
                                     self.show_rows)

    def show_rows(self, rows):
        from royale import match_history as H
        if isinstance(rows, Exception):
            self.note.setText(f"History could not be read: {rows}")
            return
        self.rows = rows
        t = H.totals(rows)
        self.kpi["sessions"].setText(str(t["sessions"]))
        for k in ("wins", "losses", "draws", "plays"):
            self.kpi[k].setText(str(t[k]))
        self.kpi["win_rate"].setText(f"{t['win_rate'] * 100:.0f}%" if t["win_rate"] is not None else "–")
        self.kpi["crowns"].setText(f"{t['crowns_for']} / {t['crowns_against']}" if t["with_result"] else "–")
        self.note.setText(f"{t['with_result']} of {t['sessions']} sessions have a read result; the others say "
                          "'unknown' (no result screen was read). Sessions kept: the latest 20.")
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            dur = r["duration_s"]
            cells = [r["started_text"], r["model"] or "", r["deck"] or "", r["result"],
                     f"{r['crowns_for']}-{r['crowns_against']}" if r["crowns_for"] is not None else "",
                     f"{int(dur // 60)}:{int(dur % 60):02d}" if dur is not None else "",
                     str(r["plays_proposed"]), ", ".join(f"{k} {v}" for k, v in r["errors"].items()),
                     f"{r['inference_ms_p50']} / {r['inference_ms_p95']} ms" if r["inference_ms_p50"] else ""]
            for j, c in enumerate(cells):
                item = QTableWidgetItem(c)
                if j == 3:
                    item.setForeground(Qt.darkGreen if c == "win" else Qt.red if c == "loss" else Qt.gray)
                self.table.setItem(i, j, item)

    def export(self, kind):
        from royale import match_history as H
        path, _ = QFileDialog.getSaveFileName(self, "Export match history",
                                              str(Path.home() / f"clash-farmer-history.{kind}"),
                                              "CSV (*.csv)" if kind == "csv" else "JSON (*.json)")
        if not path:
            return
        Path(path).write_text(H.to_csv(self.rows) if kind == "csv" else H.to_json(self.rows), encoding="utf-8")
        self.window_.toast.show_msg(f"Saved {Path(path).name}", "ok")


# ------------------------------------------------------------------------------------------------------ Device
GAME = "com.supercell.clashroyale"
EMULATORS = {"dnplayer.exe": "LDPlayer", "ld9boxheadless.exe": "LDPlayer (engine)", "mumuplayer.exe": "MuMu",
             "mumunxmain.exe": "MuMu", "mumunxdevice.exe": "MuMu (engine)", "hd-player.exe": "BlueStacks"}


def adb_path():
    for p in (os.environ.get("CLASH_FARMER_ADB"), r"C:\LDPlayer\LDPlayer9\adb.exe", shutil.which("adb")):
        if p and Path(p).is_file():
            return p
    return None


def detect():
    """Running emulators, adb devices, and whether Clash Royale is installed on each. Read-only."""
    out = {"emulators": [], "devices": [], "adb": adb_path()}
    try:
        lines = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=8,
                               creationflags=NO_WINDOW).stdout.splitlines()
        names = {ln.split('","')[0].strip('"').lower() for ln in lines if ln}
        out["emulators"] = sorted({v for k, v in EMULATORS.items() if k in names})
    except (OSError, subprocess.SubprocessError) as e:
        out["emulators_error"] = str(e)
    if out["adb"]:
        try:
            res = subprocess.run([out["adb"], "devices", "-l"], capture_output=True, text=True, timeout=8,
                                 creationflags=NO_WINDOW).stdout.splitlines()[1:]
            for ln in res:
                parts = ln.split()
                if len(parts) >= 2:
                    dev = {"serial": parts[0], "state": parts[1],
                           "model": next((p.split(":", 1)[1] for p in parts if p.startswith("model:")), "")}
                    if parts[1] == "device":
                        try:
                            pm = subprocess.run([out["adb"], "-s", parts[0], "shell", "pm", "path", GAME],
                                                capture_output=True, text=True, timeout=6,
                                                creationflags=NO_WINDOW).stdout
                            dev["game"] = "installed" if "package:" in pm else "not installed"
                            size = subprocess.run([out["adb"], "-s", parts[0], "shell", "wm", "size"],
                                                  capture_output=True, text=True, timeout=6,
                                                  creationflags=NO_WINDOW).stdout.strip().split(":")[-1].strip()
                            dev["resolution"] = size
                        except (OSError, subprocess.SubprocessError):
                            dev["game"] = "unknown"
                    out["devices"].append(dev)
        except (OSError, subprocess.SubprocessError) as e:
            out["adb_error"] = str(e)
    return out


class DevicePage(Page):
    title = "Device & Settings"

    def __init__(self, window, diagnostics=None, settings_screen=None):
        super().__init__(window)
        sa, v = scroll_page()
        self.v.addWidget(sa)
        dev = Card("Devices", "monitor")
        row = QHBoxLayout()
        self.summary = text("Not checked yet.", "uMuted", wrap=True)
        row.addWidget(self.summary, 1)
        scan = button("Detect", "uPrimary", "search")
        scan.clicked.connect(self.scan)
        pick = button("Choose emulator for play", "uGhost", "usb")
        pick.clicked.connect(lambda: window.manager.pick_device())
        row.addWidget(pick)
        row.addWidget(scan)
        dev.v.addLayout(row)
        self.table = QTableWidget(0, 5)
        self.table.setObjectName("uTable")
        self.table.setHorizontalHeaderLabels(["ADB serial", "State", "Model", "Clash Royale", "Resolution"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMinimumHeight(150)
        dev.v.addWidget(self.table)
        dev.v.addWidget(text("Clash Farmer reads the screen and taps through ADB only. It never reads game memory, "
                             "injects code or changes the game.", "uDim", wrap=True))
        v.addWidget(dev)

        prefs = Card("Preferences", "palette")
        line = QHBoxLayout()
        line.addWidget(text("Theme", "uText"))
        self.theme = Tabs(["Light", "Dark"])
        self.theme.select(0 if window.theme == "light" else 1, emit=False)
        self.theme.changed.connect(lambda i: window.set_theme("light" if i == 0 else "dark"))
        line.addWidget(self.theme)
        line.addStretch(1)
        prefs.v.addLayout(line)
        keys = Card("Keyboard shortcuts", "key", inset=True, margins=12, spacing=4)
        for k, what in (("F9", "Emergency stop, anywhere in Windows"), ("Ctrl+1 … Ctrl+8", "Open a page"),
                        ("Ctrl+T", "Switch light / dark")):
            r = QHBoxLayout()
            r.addWidget(text(k, "uStatusValue"))
            r.addWidget(text(what, "uMuted"), 1)
            keys.v.addLayout(r)
        prefs.v.addWidget(keys)
        prefs.v.addWidget(text("The classic Clash Farmer window (Clash of Clans too) opens with "
                               "'Clash Farmer Classic.bat' in this folder.", "uDim", wrap=True))
        v.addWidget(prefs)
        if settings_screen is not None:
            v.addWidget(text("Bot settings", "uH2"))
            settings_screen.setMinimumHeight(560)
            v.addWidget(settings_screen)
        if diagnostics is not None:
            v.addWidget(text("Diagnostics and logs", "uH2"))
            diagnostics.setMinimumHeight(560)
            v.addWidget(diagnostics)
        self.screens = [s for s in (settings_screen, diagnostics) if s is not None]
        self._bridge = None

    def on_show(self):
        for s in self.screens:
            s.on_show()
        if self.table.rowCount() == 0:
            self.scan()

    def scan(self):
        self.summary.setText("Detecting…")
        self._bridge = in_background(detect, self.show_result)

    def show_result(self, d):
        if isinstance(d, Exception):
            self.summary.setText(f"Detection failed: {d}")
            return
        em = ", ".join(d["emulators"]) or "none running"
        self.summary.setText(f"Emulators running: {em} · ADB: {d['adb'] or 'not found'}"
                             + (f" · {d.get('adb_error')}" if d.get("adb_error") else ""))
        self.table.setRowCount(len(d["devices"]))
        for i, dev in enumerate(d["devices"]):
            for j, k in enumerate(("serial", "state", "model", "game", "resolution")):
                self.table.setItem(i, j, QTableWidgetItem(str(dev.get(k, ""))))
