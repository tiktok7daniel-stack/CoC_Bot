"""All models: weights, deck pictures and what each one can really do. Opens the right place to play, watch or train."""
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from royale.deck_catalog import display_cards, variant_key
from royale.simulation import DECK_NAMES

from ..i18n import tr
from ..widgets.controls import Box, IconButton, label

ART = Path(__file__).resolve().parents[3] / "assets/royale/cards"


class ModelLibrary(QDialog):
    play = Signal(str)                  # the model manager's key
    simulate = Signal(str)              # the same, to play in CRForge now
    compare = Signal(str)               # the file of a version trained here
    resume = Signal(str, str)           # the same, and the training to go on with

    def __init__(self, entries, parent=None):
        super().__init__(parent, Qt.Dialog)
        self.setWindowTitle(tr("lib_title"))
        self.setObjectName("modelLibrary")
        self.setStyleSheet("#modelLibrary { background: #0E0C12; }")
        self.resize(820, 640)
        self.buttons, self.pictures = {}, 0
        self.art = {variant_key(p.stem): p for p in ART.glob("*.jpg")}
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.addWidget(label(key="lib_title", role="h2"))
        v.addWidget(label(key="lib_sub", role="sub", wrap=True))
        holder = QWidget()
        rows = QVBoxLayout(holder)
        rows.setSpacing(8)
        for title, part in (("lib_part_live", [e for e in entries if not e.live]),
                            ("lib_part_sim", [e for e in entries if e.live and not e.sim]),
                            ("lib_part_none", [e for e in entries if e.live and e.sim])):
            if part:
                rows.addWidget(label(key=title, role="h3"))
            for entry in part:
                rows.addWidget(self._row(entry))
        rows.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(holder)
        v.addWidget(scroll, 1)
        close = IconButton("x", "lib_close", size=14)
        close.clicked.connect(self.reject)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(close)
        v.addLayout(foot)

    SHOWN = 8                           # trained versions listed under their model

    @staticmethod
    def version_line(c, best):
        """One trained version: how it was trained, how much, and how it did against the weights it started from."""
        words = [c["name"]] if not c.get("title") else [c["title"], c["name"]]
        if c.get("engine"):
            words.append(c["engine"])
        rival = c.get("against")
        words.append(tr("lib_v_against").format(name=rival) if rival else tr("lib_v_self"))
        if c.get("battles"):
            words.append(tr("lib_v_battles").format(n=c["battles"]))
        ev = c.get("evaluation")
        words.append(tr("lib_v_score").format(wins=ev["wins"], games=ev["games"]) if ev else tr("lib_v_unmeasured"))
        return ("★ " if c is best else "") + " · ".join(words)

    @staticmethod
    def best_version(trained):
        """The one that did best against the weights it started from, or None. Better than half is not enough: the
        whole of its range has to be."""
        good = [c for c in trained if (c.get("evaluation") or {}).get("games")
                and c["evaluation"]["win_rate_95"][0] > 0.5]
        return max(good, key=lambda c: c["evaluation"]["win_rate_95"][0], default=None)

    def _versions(self, e, v):
        best = self.best_version(e.trained)
        from royale.model_library import chosen_versions
        shown, keys = list(e.trained[:self.SHOWN]), {id(c): key for key, c in chosen_versions(e).items()}
        shown += [c for c in e.trained[self.SHOWN:] if id(c) in keys]
        if best is not None and not any(c is best for c in shown):
            shown.append(best)
        for c in shown:
            v.addWidget(label(self.version_line(c, best), "dim", wrap=True))
            if c.get("deck"):
                v.addLayout(self._deck([x.replace(":evo", "-ev1").replace(":hero", "-hero") for x in c["deck"]
                                        if not x.startswith("tower:")]))
            key = keys.get(id(c))
            if key is None:
                continue
            row = QHBoxLayout()
            for name, icon, act in (("play", "check", lambda key=key: self.play.emit(key)),
                                    ("sim", "film", lambda key=key: self.simulate.emit(key)),
                                    ("resume", "school", lambda key=key, run=c["run"]: self.resume.emit(key, run)),
                                    ("compare", "chart", lambda path=c["path"]: self.compare.emit(path)),
                                    ("folder", "folder", lambda path=c["path"]: self.open_folder(path))):
                if name == "resume" and ("#" in key or not c.get("goes_on")):
                    continue
                b = self.buttons[key, name] = IconButton(icon, f"lib_go_{name}", size=14)
                b.clicked.connect(lambda _c=False, act=act, name=name: (name != "folder" and self.accept(), act()))
                row.addWidget(b)
            row.addStretch(1)
            v.addLayout(row)
            v.addWidget(label(str(self.file_of(c)), "dim", wrap=True))

    @staticmethod
    def file_of(c):
        from royale import sim_train
        return sim_train.published(c["run"]) or Path(c["path"])

    def open_folder(self, path):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from royale import sim_train
        found = sim_train.published(Path(path).parent.parent.name) or Path(path)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(found.parent)))

    @staticmethod
    def describe(e):
        """The lines under the name: weights, the game, the simulator, what was trained here."""
        no = lambda why: f"{tr('lib_no')} · {tr(why)}"
        lines = [f"{tr('lib_project')}: {e.project}",
                 f"{tr('lib_weights')}: " + (e.weights.name if e.has_weights else no("lib_missing")),
                 f"{tr('lib_live')}: " + (no(e.live) if e.live else f"{tr('lib_yes')} · {tr(e.live_note)}"),
                 f"{tr('lib_sim')}: " + (no(e.sim) if e.sim else f"{tr('lib_yes')} · {tr('lib_sim_yes')}")]
        if e.trained:
            lines.append(f"{tr('lib_trained')}: {len(e.trained)} · {e.trained[0]['name']}")
        return lines

    def _deck(self, deck):
        """The eight cards, as pictures."""
        cards = QHBoxLayout()
        cards.setSpacing(4)
        for card, base, name, _form, _cost in display_cards(deck):
            picture = QLabel()
            picture.setFixedSize(44, 53)
            picture.setToolTip(name)
            path = self.art.get(variant_key(card)) or self.art.get(variant_key(base))
            if path:
                picture.setPixmap(QPixmap(str(path)).scaled(picture.size(), Qt.KeepAspectRatio,
                                                            Qt.SmoothTransformation))
                self.pictures += 1
            else:
                picture.setText(name[:6])
            cards.addWidget(picture)
        cards.addStretch(1)
        return cards

    def _row(self, e):
        box = Box(radius=12)
        v = QVBoxLayout(box)
        v.setContentsMargins(12, 10, 12, 10)
        v.addWidget(label(f"{e.name} · {e.version}" if e.version else e.name, "h3", wrap=True))
        v.addWidget(label(key=e.about, role="sub", wrap=True))
        v.addWidget(label(key=e.speciality, role="sub", wrap=True))
        if e.cards:
            v.addLayout(self._deck(e.cards))
        elif e.best:
            by = tr("lib_best_by").format(name=e.measured) if e.measured else ""
            v.addWidget(label(tr("lib_best_decks") + by, "sub", wrap=True))
        for key, cards, battles, score in e.best:
            v.addWidget(label(tr("lib_deck_score").format(name=DECK_NAMES.get(key, key), score=f"{score:.0%}",
                                                          battles=battles), "dim"))
            v.addLayout(self._deck(cards))
        for line in self.describe(e):
            v.addWidget(label(line, "dim", wrap=True))
        actions, own = QHBoxLayout(), "original" if e.key == "board" else e.key
        for name, icon, shown, act in (
                ("play", "check", True, lambda: self.play.emit(own)),
                ("sim", "film", not e.sim, lambda: self.simulate.emit(own))):
            if shown:
                button = self.buttons[e.key, name] = IconButton(icon, f"lib_go_{name}", size=14)
                button.clicked.connect(lambda _c=False, act=act: (self.accept(), act()))
                actions.addWidget(button)
        actions.addStretch(1)
        v.addLayout(actions)
        if e.trained:
            self._versions(e, v)
        return box
