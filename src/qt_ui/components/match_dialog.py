"""Which match the model plays: asked once its deck is in the game and verified. Nothing is chosen in advance."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QRadioButton, QSpinBox, QVBoxLayout

from ..i18n import tr
from ..widgets.controls import IconButton, label


class MatchDialog(QDialog):
    """`choice`: None while open, {"mode": "training" | "ladder", "matches"} after Start, False after Cancel."""

    def __init__(self, model, deck, matches=1, battle=True, verified=True, dry=False, parent=None):
        super().__init__(parent, Qt.Dialog)
        self.choice = None
        self.setWindowTitle(tr("md_title" if verified else "md_title_plain"))
        self.setObjectName("matchDialog")
        self.setStyleSheet("#matchDialog { background: #0E0C12; }")
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        v.addWidget(label(key="md_title" if verified else "md_title_plain", role="h2"))
        ready = label(tr("md_ready").format(model=model, deck=deck) if verified else f"{model} · {deck}", "sub", wrap=True)
        ready.setTextFormat(Qt.PlainText)
        v.addWidget(ready)
        if dry:
            v.addWidget(label(key="md_dry", role="sub", wrap=True))
        self.training = QRadioButton(tr("md_training"))
        self.battle = QRadioButton(tr("md_battle"))
        self.risk = QCheckBox(tr("md_risk_ok"))
        self.warning = label(key="md_risk", role="sub", wrap=True)
        v.addWidget(self.training)
        v.addWidget(self.battle)
        v.addWidget(self.warning)
        v.addWidget(self.risk)
        self.battle.setVisible(battle)
        row = QHBoxLayout()
        row.addWidget(label(key="md_matches"))
        self.matches = QSpinBox()
        self.matches.setRange(1, 50)
        self.matches.setValue(matches)
        row.addWidget(self.matches)
        row.addStretch(1)
        v.addLayout(row)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.cancel = IconButton("x", "md_cancel", size=14)
        self.go = IconButton("play", "md_start", kind="go", size=14)
        self.cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.accept)
        self.go.setAutoDefault(False)
        foot.addWidget(self.cancel)
        foot.addWidget(self.go)
        v.addLayout(foot)
        self.training.toggled.connect(self._picked)
        self.battle.toggled.connect(self._picked)
        self.risk.toggled.connect(self._refresh)
        self._picked()

    def _picked(self):
        self.risk.setChecked(False)                 # the risk is accepted for this choice only
        self._refresh()

    def _refresh(self):
        players = self.battle.isChecked()
        self.risk.setVisible(players)
        self.warning.setVisible(players)
        self.go.setEnabled(self.training.isChecked() or players and self.risk.isChecked())

    def accept(self):
        if self.go.isEnabled():
            self.choice = {"mode": "ladder" if self.battle.isChecked() else "training",
                           "matches": self.matches.value()}
            super().accept()

    def reject(self):
        if self.choice is None:
            self.choice = False
        super().reject()
