"""
6.9.67: "Choose the emulator" - shown when a model is about to play. Lists every emulator copy on this PC
(LDPlayer, MuMu, BlueStacks; gui_server.emu_setup.detect_all), with whether it runs, answers on ADB, its screen
size and whether Clash Royale is installed / open. The user picks the copy the model plays on; it is saved as the
account's emulator + link, so Live, the AI and the taps all use exactly that copy.

6.9.94: what was found and picked is remembered (MEMORY). The next Start goes straight to that copy; the window shows the
remembered list at once, and searches only when asked to.
"""
import json
import threading
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QRadioButton, QScrollArea, QVBoxLayout, QWidget

from .. import icons
from ..i18n import tr
from ..theme import TOKENS
from ..widgets.controls import Box, IconButton, label


MEMORY = Path.home() / ".CoC_Bot/royale_emulators.json"


def memory():
    """{"rows": the copies found last, "chosen": {account: the copy picked}}"""
    try:
        seen = json.loads(MEMORY.read_text(encoding="utf-8"))
        return {"rows": list(seen["rows"]), "chosen": dict(seen["chosen"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"rows": [], "chosen": {}}


def remember(rows=None, account=None, choice=None):
    seen = memory()
    if rows is not None:
        seen["rows"] = rows
    if account and choice:
        seen["chosen"][account] = {k: choice[k] for k in ("emulator", "index", "name", "title")}
    try:
        MEMORY.parent.mkdir(parents=True, exist_ok=True)
        temporary = MEMORY.with_suffix(".tmp")
        temporary.write_text(json.dumps(seen), encoding="utf-8")
        temporary.replace(MEMORY)
    except OSError:
        pass                                  # not remembered: it is searched for again


def remembered(app, account):
    """The copy this account was last given here, while it is still the one its settings name. Else None."""
    from settings import emulator_links_for
    row = memory()["chosen"].get(account) if account else None
    if not row or app.get("royale_emulator") != row["emulator"]:
        return None
    return row if str(emulator_links_for(app, True).get(account, "")) == str(row["index"]) else None


def configured(app, account):
    """The copy the account's own settings already name. Else None."""
    from settings import emulator_links_for
    emulator = app.get("royale_emulator")
    index = str(emulator_links_for(app, True).get(account, "")) if account and emulator else ""
    return {"emulator": emulator, "index": index, "name": emulator, "title": index} if index else None


def only_one(rows):
    """The one copy that is open with Clash Royale on it. None when there is no such copy, or several."""
    ready = [row for row in rows if row["running"] and usable(row)]
    return ready[0] if len(ready) == 1 else None


def describe(row):
    """One line for a copy: what works and what is missing (plain words)."""
    parts = [tr("ep_running") if row["running"] else tr("ep_stopped")]
    if row["adb"] == "device":
        parts.append("ADB ✓")
        if row["size"]:
            parts.append(f"{row['size'][0]}x{row['size'][1]}")
        parts.append(tr("ep_game_open") if row["game_open"] else tr("ep_game_installed") if row["royale"]
                     else tr("ep_no_game"))
    elif row["running"]:
        parts.append(tr("ep_no_adb"))
    if row["linked"]:
        parts.append(tr("ep_linked"))
    return " · ".join(parts)


def usable(row):
    """A copy the model can start on: Clash Royale installed and ADB answering, or stopped (it will be started)."""
    return (row["adb"] == "device" and row["royale"]) or not row["running"]


class EmulatorPicker(QDialog):
    scanned = Signal(object)

    def __init__(self, store, parent=None, *, detect=None):
        super().__init__(parent, Qt.Dialog)
        self.store = store
        self.detect = detect
        self.rows = []
        self.choice = None
        self.alone = False                    # take the only copy that is ready without asking
        self.setModal(True)
        self.setWindowTitle(tr("ep_title"))
        self.setObjectName("emulatorPicker")
        self.setStyleSheet("#emulatorPicker { background: #0E0C12; }")      # the app's dark dialog background
        self.resize(640, 460)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        v.addWidget(label(key="ep_title", role="h2"))
        v.addWidget(label(key="ep_sub", role="sub", wrap=True))
        self.state = label("", "sub", wrap=True)
        v.addWidget(self.state)
        self.list = QVBoxLayout()
        self.list.setSpacing(8)
        holder = QWidget()
        holder.setLayout(self.list)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        scroll.setFrameShape(QScrollArea.NoFrame)
        v.addWidget(scroll, 1)
        self.group = QButtonGroup(self)
        self.group.idToggled.connect(self._picked)
        foot = QHBoxLayout()
        self.refresh_button = IconButton("refresh", "ep_refresh", size=14)
        self.refresh_button.clicked.connect(lambda _c=False: self.search())
        foot.addWidget(self.refresh_button)
        foot.addStretch(1)
        cancel = IconButton("x", "ep_cancel", size=14)
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.go = IconButton("play", "ep_start", kind="go", size=14)
        self.go.setEnabled(False)
        self.go.clicked.connect(self.confirm)
        foot.addWidget(self.go)
        v.addLayout(foot)
        self.scanned.connect(self.show_rows)

    def scan(self):
        """The copies found last time, at once; a search when there are none."""
        from settings import emulator_links_for
        account, rows = getattr(self.store, "account", None), memory()["rows"]
        if not rows:
            self.search()
            return
        for row in rows:
            links = emulator_links_for({**self.store.APP, "royale_emulator": row["emulator"]}, True)
            row["linked"] = bool(account) and row["emulator"] == self.store.APP.get("royale_emulator") and \
                str(links.get(account, "")) == str(row["index"])
        self.show_rows(rows)
        self.state.setText(tr("ep_remembered").format(n=len(rows)))

    def search(self):
        from gui_server import emu_setup
        detect = self.detect or emu_setup.detect_all
        app, account = dict(self.store.APP), getattr(self.store, "account", None)
        self.refresh_button.setEnabled(False)
        self.go.setEnabled(False)
        self.state.setText(tr("ep_searching"))

        def work():
            try:
                rows = detect(app, account)
                if rows:
                    remember(rows=rows)
            except (OSError, RuntimeError, ValueError) as error:
                rows = str(error)
            self.scanned.emit(rows)

        threading.Thread(target=work, daemon=True, name="royale-emulator-scan").start()

    def show_rows(self, rows):
        from gui_server.emu_setup import best_choice
        self.refresh_button.setEnabled(True)
        while self.list.count():
            item = self.list.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for button in self.group.buttons():
            self.group.removeButton(button)
        if isinstance(rows, str) or not rows:
            self.rows = []
            self.state.setText(rows if isinstance(rows, str) else tr("ep_none"))
            return
        self.rows = rows
        self.state.setText(tr("ep_found").format(n=len(rows)))
        best = best_choice(rows)
        for number, row in enumerate(rows):
            box = Box(radius=12)
            h = QHBoxLayout(box)
            h.setContentsMargins(12, 8, 12, 8)
            ok = usable(row)
            mark = QLabel()
            mark.setPixmap(icons.pixmap("ok" if ok and row["adb"] == "device" else "dash_circle" if ok else "bad", 18,
                                        TOKENS["ok"] if ok and row["adb"] == "device" else
                                        TOKENS["warn"] if ok else TOKENS["bad"]))
            h.addWidget(mark)
            radio = QRadioButton(f"{row['name']} · {row['title']}")
            radio.setEnabled(ok)
            self.group.addButton(radio, number)
            text = QVBoxLayout()
            text.setSpacing(0)
            text.addWidget(radio)
            text.addWidget(label(describe(row), "dim", wrap=True))
            h.addLayout(text, 1)
            self.list.addWidget(box)
            if row is best and ok:
                radio.setChecked(True)
        self.list.addStretch(1)
        one = only_one(rows) if self.alone else None
        if one is not None:
            self.choice = one
            self.confirm()

    def _picked(self, number, checked):
        if checked:
            self.choice = self.rows[number]
            self.go.setEnabled(True)

    def confirm(self):
        """Save the chosen copy as this account's emulator + link, then close (accepted)."""
        import settings
        row = self.choice
        if row is None:
            return
        app = self.store.APP
        app["royale_emulator"] = row["emulator"]
        app["royale_live_source"] = "emulator"
        account = getattr(self.store, "account", None)
        if account:
            settings.set_emulator_link(app, account, row["index"], royale=True)
            remember(account=account, choice=row)
        if hasattr(self.store, "changed"):
            self.store.changed()
        if hasattr(self.store, "save"):
            self.store.save()
        self.accept()
