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
    simulate = Signal(str, str)         # simulation model, checkpoint path or ""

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

    @staticmethod
    def describe(e):
        """The lines under the name: weights, the game, the simulator, what was trained here."""
        no = lambda why: f"{tr('lib_no')} · {tr(why)}"
        lines = [f"{tr('lib_weights')}: " + (e.weights.name if e.has_weights else no("lib_missing")),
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
        actions = QHBoxLayout()
        for name, icon, shown, act in (
                ("play", "play", not e.live, lambda: self.play.emit("original" if e.key == "board" else e.key)),
                ("sim", "film", not e.sim, lambda: self.simulate.emit(e.key, "")),
                ("resume", "school", not e.sim and bool(e.trained),
                 lambda: self.simulate.emit(e.key, e.trained[0]["path"]))):
            if shown:
                button = self.buttons[e.key, name] = IconButton(icon, f"lib_go_{name}", size=14)
                button.clicked.connect(lambda _c=False, act=act: (self.accept(), act()))
                actions.addWidget(button)
        actions.addStretch(1)
        v.addLayout(actions)
        return box
