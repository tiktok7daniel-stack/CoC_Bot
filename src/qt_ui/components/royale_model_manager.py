"""Model controls hosted by the existing Royale AI screen."""
import json
import time

from royale import fine_clock
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import threading

from PySide6.QtCore import QEvent, QObject, QProcess, QProcessEnvironment, QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QAbstractSocket, QTcpSocket
from PySide6.QtWidgets import (QApplication, QFileDialog, QGridLayout, QHBoxLayout, QLayout, QSizePolicy,
                               QSpinBox, QVBoxLayout, QWidget)

from royale.deck_catalog import display_cards, page, signature, variant_key
from royale.firstlight_decks import load_reviewed_deck
from royale.crbot_play import CrBotPlayer, device_input
from royale.model_manager import SHARED_LIVE_MODELS, analysis_command, compatible_decks, picture_names, reviewed_deck_label

from ..i18n import on_lang, tr
from ..widgets import Combo, GlassCard, IconButton, label


def encode_native_frame(rgb):
    import cv2
    from royale.phone_feed import COMPRESSED, PAYLOAD_SIZE

    height, width = rgb.shape[:2]
    if width > 576:
        rgb = cv2.resize(rgb, (576, round(height * 576 / width)), interpolation=cv2.INTER_AREA)
        height, width = rgb.shape[:2]
    payload = rgb.tobytes()
    if len(payload) > 1024 * 1024:
        packed = zlib.compress(payload, 1)
        if len(packed) < len(payload):
            return width | COMPRESSED, height, PAYLOAD_SIZE.pack(len(packed)) + packed
    return width, height, payload


def roster():
    from royale import model_library, sim_train
    return model_library.roster(sim_train.checkpoints())


class WrapFit(QObject):
    """A word-wrapped label's minimum height follows the lines its width needs. A layout's minimum ignores word
    wrap, so a card held at its minimum gave the wrapped text room taken from its own controls (6.9.66-6.9.77:
    the advanced fields overlapped the Start row)."""

    def eventFilter(self, label, event):
        if event.type() == QEvent.Resize:
            held = label.minimumHeight()
            label.setMinimumHeight(0)      # QLabel measures at least its own minimum: release it to measure
            need = label.heightForWidth(label.width())
            label.setMinimumHeight(max(need, 0) if need != held else held)
        return False


class RoyaleModelManager(GlassCard):
    training_event = Signal(object, object)
    source_changed = Signal()
    training_cancelled = Signal()
    native_device_ready = Signal(object, int)       # 6.9.64: emulator info for the Native Training Camp session
    # the phone worker answers one picture every >= 0.245 s: keep a missed unit's box for about two answers
    PHONE_TRACKING = {"draw_age": 0.6, "max_age": 1.0, "tentative_age": 0.8}

    def __init__(self, store=None):
        super().__init__("rm_title", "bolt", pad=10)
        self.store = store
        self.filling_selection = True
        self.review_deck = None
        catalogue = page(limit=0)
        self.catalogue = page(limit=catalogue["total"])["items"]
        self.engine = Combo([(m, m.name) for m in roster()])
        self.checkpoint = Combo([])
        self.deck = Combo([])
        self.device = Combo([("cuda", "GPU · CUDA"), ("cpu", "CPU")])
        self.input = Combo([("recording", "rm_clip"), ("live", "rm_usb"), ("simulator", "rm_sim")])
        self.start = IconButton("play", "rm_start", kind="go")
        self.stop = IconButton("stop", "rm_stop")
        self.recording_button = IconButton(key="rm_pick_clip")
        self.evidence_button = IconButton(key="rm_pick_evidence")
        self.info = label("", "sub", wrap=True)
        self.player = CrBotPlayer(self._no_input)
        self.player.background = True
        # 6.9.62: one button - lobby -> Training Camp -> the model plays -> result -> again (royale.autoplay)
        self.auto_button = IconButton("play", "rm_autoplay", kind="go")
        self.auto_button.setToolTip(tr("rm_autoplay_tip"))
        self.auto_matches = QSpinBox()
        self.auto_matches.setRange(1, 50)
        self.auto_matches.setValue(3)
        self.auto_matches.setSuffix(" " + tr("rm_autoplay_battles"))
        self.auto_mode = Combo([("training", "rm_autoplay_training"), ("ladder", "rm_autoplay_ladder")])
        self.auto_mode.setToolTip(tr("rm_autoplay_mode_tip"))
        self.auto_status = label("", "sub", wrap=True)
        self.auto_status.setTextFormat(Qt.PlainText)
        self.play_stop = IconButton("stop", "rm_play_stop")
        # 6.9.66: test tools (checkpoint, device, input source, recordings, analysis, dry run) live here, closed
        self.advanced_toggle = IconButton("sliders", "rm_advanced", size=14)
        self.advanced_toggle.setCheckable(True)
        self.library_button = IconButton("bot", "lib_open", size=14)
        self.emulator_button = IconButton("refresh", "rm_change_emulator", size=14)
        self.start_reason = label("", "sub", wrap=True)          # why Start cannot be pressed for this model
        self.advanced_box = QWidget()
        self.advanced_box.setVisible(False)
        self.autoplay = None
        self._auto_text = ""
        self._auto_pending = False
        self._latest_frame = None
        self._prepared = None                 # None = preparing the device, True = ready, str = what failed
        self._input = None                    # the taps of the prepared copy, until the session takes them
        self._display = None                  # its display facts (Native)
        self._device = None                   # (adb, address, identity) of the emulator copy that was prepared
        self._match_dialog = None             # 6.9.89: "which match", open while the loop waits for the answer
        self._play_cards = ()                 # the deck Start was pressed for
        self._match_choice = None             # its answer: None, {"mode", "matches"} or False
        self._chosen = None                   # the copy picked in "choose the emulator" (6.9.67)
        self._hand_outside = 0
        self._analysing = False               # 6.9.87: the worker answered a frame with an outcome (model loaded)
        from royale.model_live import ModelLive
        self.live = ModelLive()               # 6.9.70: what the playing model sees and does (AI Live panel)
        # 6.9.87: F9 anywhere in Windows (also with the emulator in front) stops play, the loop and the analysis.
        from .global_hotkey import GlobalHotkey, VK_F9
        self.estop = GlobalHotkey(0xCF09, VK_F9, self.emergency_stop)
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(300)
        self._auto_timer.timeout.connect(self._autoplay_tick)
        self.status = label("", "sub", wrap=True)
        self.status.setTextFormat(Qt.PlainText)
        self.decision = label("", "sub", wrap=True)
        self.decision.setTextFormat(Qt.PlainText)
        self.source = self.evidence = self.review = self.policy_record = self.session = None
        self.stopping = False
        self.phone_feed = False
        self.native_feed = False
        self.native_encoder = ThreadPoolExecutor(max_workers=1, thread_name_prefix="native-frame")
        self.native_pending = None
        self.native_socket = None
        self.native_inflight = None
        self.training_frames = {}
        self.feed_source = None                # -> (newest frame, its source, its info): set by the Live page
        self._answered, self._answer_lock = {}, threading.Lock()
        self._feeder = None
        self.feed_context = None
        self.phone_boxes = {}
        # 6.9.58: the worker answers ~4 pictures a second; the Live pane draws ~30, so its boxes go through a tracker
        # placed for each shown frame's own time (persistent ids, no blinking between two answers)
        from royale.box_tracker import BoxTracker
        self.phone_tracker = BoxTracker(**self.PHONE_TRACKING)
        self._phone_times = {}
        self.inference_times = deque(maxlen=32)
        self.inference_ms = deque(maxlen=600)             # the worker's own per-answer inference times (Performance)
        self.active_engine = label("", "sub", wrap=True)
        self.active_engine.setTextFormat(Qt.PlainText)
        self.deck_status = label("", "sub", wrap=True)
        self.deck_art = {variant_key(path.stem): path for path in
                         (Path(__file__).resolve().parents[3] / "assets" / "royale" / "cards").glob("*.jpg")}
        self.deck_tiles = []
        self.last_proposal = ""
        # Reserve real layout space for styled controls, including RTL and high-DPI.
        # Keep the card's minimum height tied to its children rather than compressing
        # the selectors into the action row when the Live viewer requests more space.
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.v.setSizeConstraint(QLayout.SetMinimumSize)
        self.body.setSpacing(10)
        for combo in (self.engine, self.checkpoint, self.deck, self.device, self.input):
            combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            # The global QSS min-height can overwrite QWidget.minimumHeight
            # during polish; override only this card's controls.
            combo.setStyleSheet("QComboBox { min-height: 30px; }")
            combo.setMinimumHeight(42)
            combo.setSizeAdjustPolicy(Combo.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)

        def field_grid(items):
            grid = QGridLayout()
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(6)
            grid.setRowMinimumHeight(1, 42)
            for column, (key, control) in enumerate(items):
                caption = label(key=key, role="sub")
                caption.setBuddy(control)
                grid.addWidget(caption, 0, column)
                grid.addWidget(control, 1, column)
            return grid

        # main: which model, its deck (pictures below), how to play, Start / Stop
        self.add(field_grid((("rm_model", self.engine), ("rm_deck", self.deck))))
        advanced = QVBoxLayout(self.advanced_box)
        advanced.setContentsMargins(0, 4, 0, 0)
        advanced.setSpacing(8)
        advanced.addLayout(field_grid((("rm_checkpoint", self.checkpoint), ("rm_device", self.device),
                                       ("rm_input", self.input))))
        actions = QGridLayout()
        actions.setHorizontalSpacing(8)
        actions.setRowMinimumHeight(0, 40)
        for column, button in enumerate((self.recording_button, self.evidence_button, self.start, self.stop)):
            button.setStyleSheet("QPushButton { min-height: 24px; }")
            button.setMinimumHeight(40)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            actions.addWidget(button, 0, column)
        advanced.addLayout(actions)
        play_row = QHBoxLayout()
        play_row.setSpacing(8)
        for control in (self.auto_mode, self.auto_matches, self.auto_button, self.play_stop):
            control.setMinimumHeight(42)
            play_row.addWidget(control, 1 if control in (self.auto_button, self.play_stop) else 0)
        self.add(play_row)
        self.add(self.start_reason)
        self.add(self.auto_status)
        cards = QGridLayout()
        cards.setVerticalSpacing(6)
        for index in range(8):
            picture = label("")
            picture.setFixedSize(48, 58)
            picture.setAlignment(Qt.AlignCenter)
            caption = label("", "sub", wrap=True)
            caption.setAlignment(Qt.AlignCenter)
            cards.addWidget(picture, 0, index, Qt.AlignCenter)
            cards.addWidget(caption, 1, index)
            self.deck_tiles.append((picture, caption))
        self.add(cards)
        toggle_row = QHBoxLayout()
        toggle_row.addWidget(self.library_button)
        toggle_row.addWidget(self.emulator_button)
        toggle_row.addWidget(self.advanced_toggle)
        toggle_row.addStretch(1)
        self.add(toggle_row)
        self.add(self.advanced_box)
        self.advanced_toggle.toggled.connect(self.advanced_box.setVisible)
        self.library_button.clicked.connect(lambda _checked=False: self.open_library())
        self.emulator_button.clicked.connect(lambda _checked=False: self.pick_device())
        self.play_stop.clicked.connect(lambda _checked=False: self.stop_pressed())
        self.add(self.deck_status)
        self.add(self.info)
        self.add(self.active_engine)
        self.add(self.status)
        self.add(self.decision)
        self.wrap_fit = WrapFit(self)
        for text in (self.start_reason, self.auto_status, self.deck_status, self.info, self.active_engine, self.status, self.decision,
                     *(caption for _, caption in self.deck_tiles)):
            text.installEventFilter(self.wrap_fit)

        from ..play_process import PlayProcess
        self.worker = PlayProcess(self, self._model_line)
        self.source_changed.connect(self.stop_analysis)
        self.worker.readyReadStandardOutput.connect(self.read_events)
        self.worker.readyReadStandardError.connect(self.read_error)
        self.worker.errorOccurred.connect(self.process_error)
        self.worker.finished.connect(self.finished)
        self.engine.currentIndexChanged.connect(self.select_model)
        self.device.currentIndexChanged.connect(self.save_selection)
        self.deck.currentIndexChanged.connect(self.save_selection)
        self.deck.currentIndexChanged.connect(self.render_deck)
        self.input.currentIndexChanged.connect(self.refresh_controls)
        self.recording_button.clicked.connect(self.pick_recording)
        self.evidence_button.clicked.connect(self.pick_evidence)
        self.start.clicked.connect(self.run)
        self.stop.clicked.connect(self.stop_analysis)
        self.auto_button.clicked.connect(lambda _checked=False: self.start_pressed())   # clicked(bool) is not a picker
        app = self.store.APP if self.store is not None else {}
        if app.get("royale_autoplay_mode") in ("training", "ladder"):
            self.auto_mode.set_value(app["royale_autoplay_mode"])
        self.auto_mode.currentIndexChanged.connect(self._save_auto_mode)
        QApplication.instance().aboutToQuit.connect(self.shutdown)
        on_lang(self.describe_model)
        self.select_model()
        self.filling_selection = False
        if self.store is not None:
            self.store.bind("app", "royale_model_selection", self.restore_selection)

    def restore_selection(self, value):
        if not isinstance(value, dict) or self.analyzing:
            return
        model_key = value.get("model")
        selected = next((index for index in range(self.engine.count())
                         if self.engine.itemData(index).key == model_key), None)
        if selected is None:
            return
        self.filling_selection = True
        try:
            self.engine.setCurrentIndex(selected)
            for index in range(self.deck.count()):
                cards = self.deck.itemData(index)
                if cards and list(signature(picture_names(cards))) == value.get("deck"):
                    self.deck.setCurrentIndex(index)
                    break
            if self.device.isEnabled() and value.get("device") in ("cpu", "cuda"):
                self.device.set_value(value["device"])
            if self.engine.value().mode == "reviewed" and not self.review:
                deck = value.get("review_deck")
                if isinstance(deck, dict):
                    cards, forms = deck.get("cards"), deck.get("forms")
                    if (isinstance(cards, list) and isinstance(forms, list) and len(cards) == len(forms) == 8
                            and all(type(card) is int and card > 0 for card in cards)
                            and all(type(form) is int and 0 <= form <= 3 for form in forms)):
                        self.deck.setToolTip(reviewed_deck_label(cards, forms))
        finally:
            self.filling_selection = False

    @staticmethod
    def _no_input(card_at, target):
        raise RuntimeError("no input device for this session")

    def save_selection(self):
        if self.store is None or self.store.filling or self.filling_selection or not self.store.APP:
            return
        model = self.engine.value()
        value = {"model": model.key, "deck": list(signature(picture_names(self.deck.currentData() or ()))),
                 "device": self.device.value()}
        if model.mode == "reviewed" and self.review_deck:
            _, cards, forms = self.review_deck
            value["review_deck"] = {"cards": list(cards), "forms": list(forms)}
        self.store.set("royale_model_selection", value, "app")

    def select_model(self):
        model = self.engine.value()
        restore = self.filling_selection
        self.filling_selection = True
        self.checkpoint.clear()
        self.engine.setToolTip(model.name)
        if model.checkpoint:
            self.checkpoint.addItem(model.checkpoint.name, model.checkpoint)
            self.checkpoint.setToolTip(str(model.checkpoint))
        else:
            self.checkpoint.setToolTip("")
        self.deck.clear()
        self.deck.setToolTip("")
        for entry in compatible_decks(model, self.catalogue):
            self.deck.addItem(entry["name"], entry["cards"])
        if model.mode == "policy":
            self.deck.addItem(tr("rm_farmer_current_deck"))
        self.review_deck = None
        if model.mode == "reviewed" and self.review:
            try:
                self.set_review_deck(model, self.review)
            except (OSError, ValueError, KeyError, TypeError):
                self.review = None
        simulator = model.mode == "simulator"
        self.input.set_value("simulator" if simulator else "recording")
        self.device.set_value("cpu" if simulator or model.mode in ("reviewed", "policy") else "cuda")
        self.status.clear()
        self.decision.clear()
        self.last_proposal = ""
        self.describe_model()
        self.refresh_controls()
        self.filling_selection = restore
        self.save_selection()

    def configured_transport(self):
        app = (self.store.APP or {}) if self.store is not None else {}
        source = app.get("royale_live_source")
        return source if source in {"usb", "wifi"} else app.get("royale_emulator")

    def preferred_input(self, model):
        """Default to the configured live device for a shared-frame adapter."""
        if model.mode == "simulator":
            return "simulator"
        if model.key in SHARED_LIVE_MODELS and self.configured_transport() in {"usb", "wifi", "mumu", "ldplayer",
                                                                                "bluestacks"}:
            return "live"
        return "recording"

    def sync_configured_source(self):
        """Refresh after Bot Setup changes, preserving explicit choices on the same device."""
        if self.analyzing:
            return
        transport = self.configured_transport()
        if transport != self._selected_transport:
            self._selected_transport = transport
            self.input.set_value(self.preferred_input(self.engine.value()))
        self.refresh_controls()

    def set_review_deck(self, model, path):
        parsed = load_reviewed_deck(path, model.key)
        self.review_deck = parsed
        self.deck.setToolTip(reviewed_deck_label(parsed[1], parsed[2]))
        if not model.cards:
            self.deck.clear()
            self.deck.addItem(tr("rm_recorded_deck"))
        self.render_deck()

    def render_deck(self):
        model = self.engine.value()
        if model.mode != "reviewed":
            self.deck.setToolTip(self.deck.currentText())
        if self.review_deck and model.mode == "reviewed":
            _, cards, forms = self.review_deck
            details = list(display_cards((), card_ids=cards, forms=forms))
        else:
            details = list(display_cards(picture_names(self.deck.currentData() or ())))
        total = 0
        all_costs = len(details) == 8
        for index, (picture, caption) in enumerate(self.deck_tiles):
            picture.setVisible(index < len(details))
            caption.setVisible(index < len(details))
            if index >= len(details):
                continue
            card, base, name, form, cost = details[index]
            forms = {"-ev1": "rm_evolution", "-ev2": "rm_evolution", "-hero": "rm_hero",
                     "-ev1-hero": "rm_evolution_hero"}
            caption.setText(f"{name}\n{tr(forms[form])}" if form else name)
            picture.setToolTip(caption.text())
            art = self.deck_art.get(variant_key(card)) or self.deck_art.get(variant_key(base))
            if art:
                picture.setPixmap(QPixmap(str(art)).scaled(picture.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            else:
                picture.setText("—")
            if type(cost) in (float, int):
                total += cost
            else:
                all_costs = False
        mode = {"simulator": "rm_deck_sim", "crforge": "rm_deck_sim", "reviewed": "rm_deck_review"}.get(model.mode, "rm_deck_profile")
        summary = tr(mode) if details else ""
        if all_costs:
            summary += f" · {tr('rm_average_elixir').format(value=total / 8)}"
        self.deck_status.setText(summary)

    def describe_model(self):
        for index in range(self.engine.count()):
            option = self.engine.itemData(index)
            self.engine.setItemText(index, f"{option.name} · {tr('rm_state_' + option.status)}")
        model = self.engine.value()
        if model.mode == "crforge":
            description = f"{tr('rm_in_crforge')} \u00b7 {tr(model.reason)}"
        elif model.reason:
            description = tr(model.reason)
        elif model.mode == "simulator":
            description = tr("rm_sim_only")
        elif model.mode == "inventory":
            description = tr("rm_checkpoint_only" if model.available else "rm_missing")
        elif model.mode == "policy":
            description = tr("rm_farmer_replay" if model.available else "rm_missing")
        elif model.mode == "reviewed":
            key = "rm_everlight_review" if model.key == "everlight" else "rm_reviewed"
            description = tr(key if model.available else "rm_missing")
            if model.cards:
                description += " · " + ", ".join(model.cards)
        else:
            description = tr("rm_missing" if not model.available else "rm_base_forms")
            description += " · " + ", ".join(model.cards)
        self.info.setText(f"{tr('rm_state_' + model.status)} · {model.architecture} · {description}")
        if not self.analyzing:
            self.active_engine.setText(tr("rm_engine_idle"))
        self.render_deck()
        self.refresh_controls()

    def refresh_controls(self):
        model = self.engine.value()
        idle = self.worker.state() == QProcess.NotRunning
        reviewed = model.mode == "reviewed"
        simulator = model.mode == "simulator"
        runnable = model.status in ("ready", "experimental")
        source = self.record_source(model)
        live = self.input.value() == "live"
        cr_bot = model.key == "cr-bot"
        shared_live = self.preferred_input(model) == "live"
        app = self.store.APP if self.store is not None else {}
        transport = app.get("royale_live_source")
        label = "ra_wifi" if transport == "wifi" else "rm_usb"
        emulator = app.get("royale_emulator")
        if transport not in {"usb", "wifi"} and emulator == "mumu":
            label = "rm_mumu_live"
        text = tr(label)
        if transport not in {"usb", "wifi"} and emulator in ("ldplayer", "bluestacks"):
            text = tr("rm_emu_live").format(emulator={"ldplayer": "LDPlayer", "bluestacks": "BlueStacks"}[emulator])
        self.input.setItemText(self.input.findData("live"), text)
        recording_label = "rm_review_file" if reviewed else "rm_recording_only" if model.key == "native" and not shared_live else "rm_clip"
        self.input.setItemText(self.input.findData("recording"), tr(recording_label))
        # Re-evaluate the selected transport label without changing a running model.
        self.input.setToolTip(self.input.currentText())
        self.engine.setEnabled(idle)
        self.checkpoint.setEnabled(idle and self.checkpoint.count() > 0)
        self.deck.setEnabled(idle and self.deck.count() > 0)
        self.device.setEnabled(idle and runnable and (cr_bot or reviewed))
        self.input.setEnabled(idle and runnable and model.mode == "replay")
        record_label = ("rm_review_file" if reviewed else
                        "rm_farmer_record" if model.mode == "policy" else "rm_pick_clip")
        self.recording_button.setText(tr(record_label))
        self.recording_button.setEnabled(idle and runnable and not (live or simulator))
        self.evidence_button.setEnabled(idle and runnable and cr_bot and not live and self.source is not None)
        self.recording_button.setToolTip(str(source or tr(record_label)))
        self.evidence_button.setToolTip(str(self.evidence or ""))
        self.start.setEnabled(idle and runnable and (live or simulator or source is not None))
        auto_running = self.autoplay is not None and self.autoplay.running
        problem = self.start_problem()
        # 6.9.64: Native Brain plays too - its own Training Camp session on an emulator (no ladder mode)
        native_auto = model.key == "native" and self.configured_transport() in ("mumu", "ldplayer", "bluestacks")
        for control in (self.auto_button, self.auto_matches, self.auto_mode):
            start = control is self.auto_button
            shown = start or cr_bot or (native_auto and control is not self.auto_mode)
            control.setVisible(shown)               # Start is always there; what stops it is said under it
            control.setEnabled(shown and not problem and not auto_running and not self._auto_pending)
        self.auto_button.setToolTip(problem or tr("rm_autoplay_tip"))
        note = problem or (f"{tr('rm_in_crforge')} \u00b7 {tr(model.reason)}" if model.mode == "crforge" else "")
        self.start_reason.setText(note)
        self.start_reason.setVisible(bool(note))
        self.play_stop.setEnabled(auto_running or self._auto_pending or not idle or model.key == "original")
        self.emulator_button.setEnabled(idle and not auto_running and not self._auto_pending)
        self.stop.setEnabled(not idle and not self.stopping)

    def pick_recording(self):
        if self.engine.value().mode == "policy":
            path, _ = QFileDialog.getOpenFileName(self, tr("rm_farmer_record"), filter="JSON (*.json)")
            if path:
                self.policy_record = Path(path)
                self.status.setText(self.policy_record.name)
                self.refresh_controls()
            return
        if self.engine.value().mode == "reviewed":
            path, _ = QFileDialog.getOpenFileName(self, tr("rm_review_file"), filter="JSON (*.json)")
            if path:
                try:
                    self.set_review_deck(self.engine.value(), Path(path))
                except (OSError, ValueError, KeyError, TypeError) as error:
                    self.status.setText(str(error))
                    return
                self.review = Path(path)
                self.save_selection()
                self.status.setText(self.review.name)
                self.refresh_controls()
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("rm_pick_clip"), filter="Video (*.mp4 *.mkv *.mov *.avi)")
        if path:
            self.source, self.evidence = Path(path), None
            self.status.setText(self.source.name)
            self.refresh_controls()

    def record_source(self, model):
        if model.mode == "reviewed":
            return self.review
        if model.mode == "policy":
            return self.policy_record
        return self.source

    def pick_evidence(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("rm_pick_evidence"), filter="JSON (*.json)")
        if path:
            self.evidence = Path(path)
            self.status.setText(self.evidence.name)
        else:
            self.evidence = None
            self.status.setText(self.source.name)
        self.refresh_controls()

    def start_selected_live(self, expected_model):
        """Start only the selected, admitted live adapter; never substitute a model."""
        model = self.engine.value()
        if model.key != expected_model or self.preferred_input(model) != "live":
            self.status.setText(tr("rm_live_unavailable"))
            return False
        if self.analyzing:
            return True
        self.input.set_value("live")
        self.refresh_controls()
        if not self.start.isEnabled():
            self.status.setText(tr("rm_missing"))
            return False
        self.run()
        return self.analyzing

    def live_context(self):
        app = self.store.APP if self.store is not None else {}
        transport = self.configured_transport()
        account = self.store.account if self.store is not None else None
        if transport in {"usb", "wifi"}:
            return (account, transport, app.get(f"royale_{transport}_serial") or "")
        if transport in ("mumu", "ldplayer", "bluestacks"):
            links = (app.get("royale_emulator_links") or {}).get(transport) or {}
            return (account, transport, app.get(f"{transport}_path"), links.get(account))
        return None

    def run(self):
        if self.worker.state() != QProcess.NotRunning:
            return
        model = self.engine.value()
        live = self.input.value() == "live"
        evidence = self.evidence if model.key == "cr-bot" and not live else None
        source = self.record_source(model)
        try:
            mumu = None
            context = self.live_context() if live else None
            phone_feed = bool(context and model.key in SHARED_LIVE_MODELS)
            expected_identity = None
            prepared = self._input if self._auto_pending else None
            self._input = None
            if phone_feed and prepared is not None:
                expected_identity = self._device[2]         # found in the background: the window does not wait for it
            elif phone_feed and context[1] == "mumu":
                from gui_server.emu_setup import account_copy

                profile, manager, copy = account_copy(self.store.APP, self.store.account, royale=True)
                if profile["emulator"] != "mumu" or not manager or not copy:
                    raise ValueError(tr("rm_mumu_link"))
                expected_identity = ("mumu", str(manager), str(copy["index"]))
            elif phone_feed and context[1] in ("ldplayer", "bluestacks"):
                from gui_server.emu_setup import account_copy

                profile, console, copy = account_copy(self.store.APP, self.store.account, royale=True)
                if profile["emulator"] != context[1] or not copy:
                    raise ValueError(tr("rm_emu_link").format(emulator=context[1]))
                expected_identity = (context[1], str(console), str(copy["index"]))
            if live and not phone_feed:
                raise ValueError(tr("rm_live_unavailable"))
            self.session = TemporaryDirectory(prefix="clash-farmer-ai-")
            # The worker's folder goes at Stop; this record of what it saw and what was played stays.
            from royale.session_log import SessionLog

            self.session_log = SessionLog(model.name, self.deck.currentText(),
                                          context[1] if context else "recording")
            python, args = analysis_command(model, self.deck.currentData(), self.device.value(),
                                            source, evidence, Path(self.session.name), live=live, mumu=mumu,
                                            phone_feed=phone_feed)
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
            self.cleanup()
            self.status.setText(str(error))
            return
        self.pending = b""
        self.stderr = ""
        self.stopping = False
        self._analysing = False
        self.status.setText(tr("rm_starting"))
        self.inference_times.clear()
        self.active_engine.setText(tr("rm_engine_pending").format(name=model.name))
        self.decision.clear()
        self.last_proposal = ""
        stop_file = Path(self.session.name) / "stop"
        environment = QProcessEnvironment.systemEnvironment()
        if model.mode not in ("simulator", "policy"):
            environment.remove("PYTHONPATH")
            environment.remove("PYTHONHOME")
        self.worker.setProcessEnvironment(environment)
        self.phone_feed = phone_feed
        self.native_feed = phone_feed and model.key == "native"
        self.feed_context = context if phone_feed else None
        from royale.live_session import SESSION
        from royale.memory_runtime import RUNTIME
        if phone_feed:
            generation = SESSION.begin(context, model.name, self.auto_mode.currentData(),
                                       self.deck.currentData() or (), record_only=not self._auto_pending)
            self.player.input_guard = lambda: SESSION.input_reason(generation)
            RUNTIME.start(context)
        else:
            SESSION.stop("Recording preview; live input disabled")
            RUNTIME.stop()
            self.player.input_guard = None
        self.player.action_sink = self._action_record
        if phone_feed:
            self.live.reset(model=model.name, deck=self.deck.currentText(), device=str(context[1]))
        else:
            self.live.reset()
        self.player.reset()
        self.player.dispatch, self.player.enabled = self._no_input, False
        if phone_feed and self._auto_pending:
            try:
                if prepared is not None:
                    dispatch = prepared
                elif context[1] == "mumu":
                    dispatch = device_input("mumu", manager=expected_identity[1], index=expected_identity[2])
                elif context[1] in ("ldplayer", "bluestacks"):
                    dispatch = device_input(context[1], app=self.store.APP, account=self.store.account)
                else:
                    dispatch = device_input(context[1], serial=context[2])
                self.player.dispatch, self.player.enabled = dispatch, not self._auto_pending
            except (OSError, RuntimeError, ValueError) as error:
                self.decision.setText(f"{tr('rm_crbot_no_input')}: {error}"[:200])
        self.phone_boxes.clear()
        self.phone_tracker.reset()
        self._phone_times.clear()
        self._phone_serial = expected_identity  # MuMu is pinned before the first frame
        self._phone_sent = 0, 0
        self.native_pending = None
        self.training_frames.clear()
        if self.native_feed:
            args = [*args, "--local-feed"]
        self.player.halted = False
        self._answered.clear()
        self.worker.start(python, [*args, "--stop-file", str(stop_file)])
        if phone_feed:
            self.estop.register()
            self._start_feeder()
        if not phone_feed or self.native_feed:
            self.worker.closeWriteChannel()
        self.refresh_controls()

    # ------------------------------------------------------------------ playing: none of it on the window's thread
    def _start_feeder(self):
        """6.9.98: the newest picture goes to the model as it arrives, not when the window has time for it. (Native's
        frames go through a Qt socket, which belongs to the window: the Live page hands them over.)"""
        if self.native_feed or self.feed_source is None:
            return
        worker = self.worker.process

        def feed():
            while self.phone_feed and self.worker.process is worker and worker is not None:
                source = self.feed_source
                if source is not None:
                    self.offer_phone_frame(*source())
                time.sleep(.004)
        self._feeder = threading.Thread(target=feed, daemon=True, name="royale-model-feed")
        self._feeder.start()

    @property
    def feeds_itself(self):
        return self._feeder is not None and self._feeder.is_alive()

    def _model_line(self, line):
        """The model's answer, on the thread that read it: the play is checked and sent here. The window reads it later."""
        try:
            event = json.loads(line)
        except ValueError:
            return
        if isinstance(event, dict):
            self._answer(event)

    def _answer(self, event):
        """Plays one answer of the model, once. -> text for the UI or None."""
        if not self.phone_feed or self.stopping or "frame" not in event or "outcome" not in event:
            return None
        with self._answer_lock:
            frame = event["frame"]
            if frame in self._answered:
                return self._answered[frame]
            from royale.live_session import SESSION
            from royale.memory_runtime import RUNTIME
            SESSION.annotate(event)
            sample = RUNTIME.sample()
            if sample:
                from royale.game_state import HUB, from_memory_sample
                state = from_memory_sample(sample, frame)
                HUB.publish(state)
                if self.session_log is not None:
                    self.session_log._append("memory_states.jsonl", json.dumps(state))
            played = None
            if self.player.enabled:
                if self._phone_times.get(frame) is not None:
                    self.player.observe(event, self._phone_times[frame])
                played = self.player.offer(event, self._phone_times.get(frame))
            self._answered[frame] = played
            if len(self._answered) > 256:
                del self._answered[next(iter(self._answered))]
            return played

    def _action_record(self, move):
        from royale.live_session import SESSION
        SESSION.action(move)
        if self.session_log is not None:
            self.session_log._append("actions.jsonl", json.dumps(move, default=str))

    def offer_phone_frame(self, sample, serial, info=None):
        if (not self.phone_feed or not serial or not sample or self.stopping
                or self.worker.state() != QProcess.Running):
            return
        if self.feed_context != self.live_context() or (self._phone_serial and self._phone_serial != serial):
            from royale.live_session import SESSION
            SESSION.stop("Selected device or capture identity changed")
            self.player.halted = True
            if threading.current_thread() is threading.main_thread():
                self.stop_analysis()
            else:
                self.source_changed.emit()
            return
        self._phone_serial = serial
        if self.native_feed:
            if self.autoplay is not None and self.autoplay.running:
                self._latest_frame = sample[1], sample[2], None       # the loop's menus, also while Native thinks
            if (self.native_socket is None or self.native_socket.state() != QAbstractSocket.ConnectedState
                    or self.native_socket.bytesToWrite() or self.native_inflight is not None):
                return
        elif self.worker.bytesToWrite():
            return
        seq, rgb, received = sample
        from royale.live_session import SESSION
        from royale.android_phone import viewport_bounds
        bounds = viewport_bounds(info, rgb.shape[1], rgb.shape[0]) if info else None
        if not SESSION.capture(seq, received, rgb, self.feed_context,
                               (info or {}).get("source", "selected device feed"), bounds):
            self.player.cancel_pending(SESSION.reason)
            return
        last_seq, last_time = self._phone_sent
        h, w = rgb.shape[:2]
        if self.autoplay is not None and self.autoplay.running:
            from royale.android_phone import viewport_bounds
            viewport = viewport_bounds(info, w, h) if info else None
            self._latest_frame = rgb, received, viewport
            if self.native_feed:
                self._phone_times[seq] = received, w, h, viewport
                while len(self._phone_times) > 128:
                    del self._phone_times[next(iter(self._phone_times))]
        age = fine_clock.now() - received
        if seq == last_seq or received - last_time < .245 or w >= h or not 0 <= age <= .65:
            if not self.native_feed or self.native_pending is None:
                return
        if self.native_feed:
            if self.native_pending is not None:
                pending_seq, pending_received, future = self.native_pending
                if not future.done():
                    return
                self.native_pending = None
                if 0 <= fine_clock.now() - pending_received <= .65:
                    self._write_feed_frame(pending_seq, pending_received, *future.result())
                return
            self._phone_sent = seq, received
            self.native_pending = seq, received, self.native_encoder.submit(encode_native_frame, rgb)
            return
        self._phone_sent = seq, received
        viewport = None
        if info:                                   # the game's own rectangle inside the frame (insets, cutouts)
            from royale.android_phone import viewport_bounds
            viewport = viewport_bounds(info, w, h)
        self._phone_times[seq] = received, w, h, viewport     # CR-Bot play gate: monotonic time, size, viewport
        if len(self._phone_times) > 32:
            del self._phone_times[next(iter(self._phone_times))]
        self._write_feed_frame(seq, received, w, h, rgb.tobytes())

    def _write_feed_frame(self, seq, received, width, height, payload):
        from royale.phone_feed import HEADER

        self.training_frames[seq] = received
        if len(self.training_frames) > 24:
            del self.training_frames[next(iter(self.training_frames))]
        # Windows Python can give monotonic() and perf_counter() different
        # epochs. Preserve the age when crossing into the analysis clock.
        destination = self.worker
        if self.native_feed:
            destination = self.native_socket
            self.native_inflight = seq
        destination.write(HEADER.pack(seq, time.perf_counter() - (fine_clock.now() - received), width, height))
        destination.write(payload)

    def _connect_native_feed(self, event):
        if not self.native_feed or self.stopping or self.native_socket is not None:
            return
        port, token = event.get("feed_port"), event.get("feed_token")
        if type(port) is not int or not 1 <= port <= 65535 or not isinstance(token, str):
            return
        socket = QTcpSocket(self)
        self.native_socket = socket
        socket.connected.connect(lambda: socket.write(token.encode("ascii")))
        socket.connectToHost("127.0.0.1", port)

    def read_events(self):
        self.pending += bytes(self.worker.readAllStandardOutput())
        lines = self.pending.split(b"\n")
        self.pending = lines.pop()
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if "feed_port" in event:
                self._connect_native_feed(event)
                continue
            if self.native_feed and event.get("frame") == self.native_inflight:
                self.native_inflight = None
            if self.phone_feed and not self.stopping:
                self.training_event.emit(event, self.training_frames.get(event.get("frame")))
            if "status" in event and not self.stopping:
                self.status.setText(event["status"])
            if self.phone_feed and "phone_boxes" in event:
                self.phone_boxes[event["frame"]] = tuple(event["phone_boxes"])
                if len(self.phone_boxes) > 18:
                    del self.phone_boxes[next(iter(self.phone_boxes))]
                sent = self._phone_times.get(event["frame"])
                if sent is not None:
                    self.phone_tracker.update([dict(box, c=box.get("c", 1.0)) for box in event["phone_boxes"]],
                                              sent[0])
            decision = event.get("decision")
            outcome = event.get("outcome")
            if outcome and outcome != "stale_frame":
                self._analysing = True
            if self.session_log is not None:
                self.session_log.event(line)
            played = self._answer(event)
            if played is not None and self.session_log is not None:
                self.session_log.play(event, played)
            if outcome:
                reason = event.get("wait_reason") or outcome
                latency = event.get("inference_ms")
                if isinstance(latency, (int, float)):
                    self.inference_times.append(fine_clock.now())
                    self.inference_ms.append(float(latency))
                if isinstance(latency, (int, float)) or self.engine.value().mode == "simulator" and outcome == "proposal":
                    self.active_engine.setText(tr("rm_engine_active").format(
                        name=self.engine.value().name, device=self.device.currentText()))
                if outcome == "neural_wait":
                    reason = f"WAIT · {reason}"
                detail = f"{reason} · {latency:.1f} ms" if latency is not None else reason
                if outcome == "proposal":
                    if isinstance(decision, dict):
                        target = decision.get("tile") or tuple(round(decision[k], 3) for k in ("x", "y"))
                        detail = f"{decision.get('card')} · {target}"
                    else:
                        detail = " / ".join(
                            f"{action['kind']} {action.get('card_id') or ''} {action.get('target_grid') or ''}".strip()
                            for action in event.get("actions", ())
                        )
                    if latency is not None:
                        detail += f" · {latency:.1f} ms"
                    detail = f"PLAY · {detail}"
                    self.last_proposal = detail
                elif self.last_proposal:
                    detail = f"{detail} · {tr('rm_last_proposal')} {self.last_proposal}"
                evidence = event.get("battle_evidence") or {}
                clock = evidence.get("clock_s")
                if type(clock) is int:
                    detail = f"{clock // 60}:{clock % 60:02} · {detail}"
                if self.phone_feed:
                    from royale.observation_contract import visible_hand_match
                    match = visible_hand_match(evidence.get("hand"), self.deck.currentData() or ())
                    if match is not None:
                        matched, outside = match
                        hand_status = tr("rm_visible_hand").format(count=matched)
                        if outside:
                            hand_status += " · " + tr("rm_hand_outside") + ": " + ", ".join(outside)
                        # the game's deck is not the model's: the model would play cards it never learned
                        self._hand_outside = self._hand_outside + 1 if outside else 0
                        if self._hand_outside >= 3 and self.autoplay is not None and self.autoplay.running:
                            self.autoplay.stop(tr("rm_autoplay_wrong_deck") + ": " + ", ".join(outside))
                        detail += "\n" + hand_status
                if played:
                    detail = f"{played}\n{detail}"
                self.decision.setText(detail)
            if self.live.active and outcome:
                self.live.mode, self.live.mode_note = self.play_mode()
                self.live.update(event, played)
            elif self.live.active and "status" in event:
                self.live.update(event)

    def read_error(self):
        self.stderr = (self.stderr + bytes(self.worker.readAllStandardError()).decode("utf-8", "replace"))[-4096:]

    @property
    def inference_fps(self):
        times = self.inference_times
        if not self.analyzing or len(times) < 2 or fine_clock.now() - times[-1] > 2:
            return 0
        return (len(times) - 1) / max(.001, times[-1] - times[0])

    @property
    def analyzing(self):
        return self.worker.state() != QProcess.NotRunning

    # ------------------------------------------------------------------------------------------------ all models
    def open_library(self):
        from royale import model_library, sim_train
        from .model_library import ModelLibrary
        dialog = ModelLibrary(model_library.entries(sim_train.checkpoints()), self.window())
        dialog.play.connect(self.choose_model)
        dialog.simulate.connect(self.open_simulation)
        dialog.resume.connect(self.open_training)
        dialog.compare.connect(self.compare)
        dialog.open()
        return dialog

    def choose_model(self, key):
        """Select it here (Start stays the user's press). A running session keeps its own model. -> True when selected."""
        if self.analyzing or self._auto_pending or (self.autoplay is not None and self.autoplay.running):
            self.status.setText(tr("lib_busy"))
            return False
        self.reload_models()
        for index in range(self.engine.count()):
            if self.engine.itemData(index).key == key:
                self.engine.setCurrentIndex(index)
                return True
        return False

    def reload_models(self):
        """A model trained since is in the list. The one that is chosen stays chosen."""
        if self.analyzing or self._auto_pending:
            return
        found = roster()
        if found == [self.engine.itemData(n) for n in range(self.engine.count())]:
            return
        key, deck = self.engine.value().key, self.deck.currentText()
        restore, self.filling_selection = self.filling_selection, True
        self.engine.blockSignals(True)
        self.engine.clear()
        self.engine._items = [(m, m.name) for m in found]
        for m in found:
            self.engine.addItem(m.name, m)
        self.engine.setCurrentIndex(next((n for n, m in enumerate(found) if m.key == key), 0))
        self.engine.blockSignals(False)
        self.select_model()
        if self.deck.findText(deck) >= 0 and self.engine.value().key == key:
            self.deck.setCurrentIndex(self.deck.findText(deck))
        self.filling_selection = restore

    def open_simulation(self, key):
        """Select it here, and let it play in CRForge."""
        if self.choose_model(key):
            self.play_in_crforge()

    def play_in_crforge(self):
        """The selected model with the selected deck, in CRForge, against FirstLight General with a deck of its own."""
        window, model = self.window(), self.engine.value()
        if not hasattr(window, "show_screen"):
            return
        from royale import bridge
        known = bridge.decks()
        rival = next((d for n, d in known.items() if n.startswith("builtin:")), known["hog"])
        window.show_screen("royale_crforge")
        original = model.key == "original"
        window.screens["royale_crforge"].battle({
            "seat0": "board" if original else model.plays, "checkpoint0": model.trained,
            "deck0": list(self.deck.currentData() or known["hog"]) if not original else known["hog"],
            "seat1": "general", "checkpoint1": "", "deck1": list(rival), "source": "models"})

    def open_training(self, key, run):
        window = self.window()
        if hasattr(window, "show_screen"):
            window.screens["royale_firstlight"].open_training(run=run)

    def compare(self, checkpoint):
        window = self.window()
        if hasattr(window, "show_screen"):
            window.show_screen("royale_crforge")
            window.screens["royale_crforge"].compare(checkpoint)

    # ------------------------------------------------------------------------------------------------ auto play
    def _save_auto_mode(self):
        if self.store is not None and self.store.APP is not None and not self.store.filling:
            self.store.set("royale_autoplay_mode", self.auto_mode.value(), "app")

    def _refused(self, why):
        """Start did not start: why stays under the button, and is said once on the window too."""
        self.auto_status.setText(why)
        self.refresh_controls()
        toast = getattr(self.window(), "toast", None)
        if toast is not None:
            toast.show_msg(why, "warn")

    def start_problem(self):
        """Why the selected model cannot be started, or ''."""
        model = self.engine.value()
        if model.status == "needs_files":
            return tr("rm_missing")
        return tr(model.reason) if model.mode == "inventory" else ""

    def start_pressed(self):
        """The Start of this page, for whichever model is selected."""
        window = self.window()
        key = self.engine.value().key
        if self.engine.value().mode == "crforge":
            self.play_in_crforge()
            return
        if (key == "original" or key == "native" and self.configured_transport() in ("usb", "wifi")) \
                and hasattr(window, "run_action"):
            window.run_action("start")              # the Original bot, or Native on a phone: the app's own Start
            return
        self.choose_device_then_play()

    def stop_pressed(self):
        window = self.window()
        if self.engine.value().key == "original" and not self.analyzing and hasattr(window, "run_action"):
            window.run_action("stop")
            return
        self.stop_analysis()

    def known_device(self):
        """The emulator copy picked before or named in the settings, the only one that is open, or one picked now.
        -> True when there is one."""
        from .emulator_picker import configured, remembered
        row = None
        if self.store is not None:
            app, account = self.store.APP, self.store.account
            row = remembered(app, account) or configured(app, account)
        if row is None:
            return self.pick_device(alone=True)
        self._chosen = row
        return True

    def pick_device(self, picker=None, *, alone=False):
        """Open "choose the emulator" (every emulator copy on this PC). -> True when a copy was picked and saved."""
        if not hasattr(picker, "exec"):         # None, or the bool a Qt clicked signal would pass
            picker = None
        if picker is None:
            from .emulator_picker import EmulatorPicker
            picker = EmulatorPicker(self.store, self.window())
            picker.alone = alone
            picker.search() if alone else picker.scan()
        from PySide6.QtWidgets import QDialog
        if picker.exec() != QDialog.Accepted:
            return False
        self._chosen = picker.choice
        self.sync_configured_source()
        self.refresh_controls()
        return True

    def choose_device_then_play(self, picker=None):
        """6.9.67: Start playing on an emulator first asks which copy (every emulator on this PC is listed), saves it
        as the account's emulator + link, then prepares exactly that copy and plays. A USB / Wi-Fi phone starts at
        once. -> True when the session started."""
        if self.configured_transport() in ("usb", "wifi"):
            self.start_autoplay()
            return True
        if not (self.pick_device(picker) if picker is not None else self.known_device()):
            return False
        self.start_autoplay()
        return True

    def start_autoplay(self):
        """The one button (and the main Start for an imported model on MuMu): start MuMu and the game, then CR-Bot
        Live with its input, put the model's deck in, and run the battle loop (Training Camp or ladder)."""
        if self._auto_pending or (self.autoplay is not None and self.autoplay.running):
            return
        key = self.engine.value().key
        if key not in ("cr-bot", "native") or (key == "native" and self.configured_transport()
                                                not in ("mumu", "ldplayer", "bluestacks")):
            self.auto_status.setText(tr("rm_live_unavailable"))
            return
        if key == "cr-bot" and self.worker.state() != QProcess.NotRunning and self.player.dispatch is self._no_input:
            self.auto_status.setText(tr("rm_autoplay_restart"))
            return
        self.input.set_value("live")
        self._auto_pending, self._prepared, self._hand_outside = True, None, 0
        self._play_cards = tuple(self.deck.currentData() or self.engine.value().cards)
        self.auto_status.setText(tr("rm_autoplay_starting"))
        self.refresh_controls()
        if self.configured_transport() in ("mumu", "ldplayer", "bluestacks"):
            import threading
            threading.Thread(target=self._prepare_emulator, args=(dict(self.store.APP), self.store.account),
                             daemon=True, name="royale-autoplay-emulator").start()
        else:
            self._prepared = True
        self._auto_timer.start()

    def _prepare_emulator(self, app, account):
        """Background: the account's emulator copy (MuMu, LDPlayer or BlueStacks) running, its ADB ready, the game
        in front."""
        import subprocess
        from gui_server.emu_setup import account_copy, adb_state, launch
        from royale.crbot_play import emulator_device
        from royale.touch import FastTaps
        emulator = self.configured_transport()
        self._device = self._input = self._display = None
        try:
            profile, manager, copy = account_copy(app, account, royale=True)
            chosen = self._chosen
            if chosen and (profile.get("emulator"), str(copy["index"]) if copy else None) != (
                    chosen["emulator"], chosen["index"]):
                # never start another copy than the one picked in "choose the emulator"
                self._prepared = tr("rm_emu_link").format(emulator=chosen["name"])
                return
            if copy is None or launch(app, account, royale=True) != "ok":
                self._prepared = tr("rm_emu_link").format(emulator=emulator)
                return
            if profile.get("emulator") == "mumu":
                from mumu_runtime import MuMuRuntime
                runtime = MuMuRuntime(manager)
                adb, address = runtime.adb, runtime.wait_address(copy["index"], timeout=150)
            else:
                adb, address, _identity = emulator_device(app, account)
                deadline = fine_clock.now() + 150
                while adb_state(adb, address) != "device":
                    if fine_clock.now() > deadline:
                        raise RuntimeError(f"{emulator} copy {copy['index']} did not start ({address})")
                    time.sleep(2)
            device = FastTaps(adb, address)
            deadline = fine_clock.now() + 120
            while device._call("getprop", "sys.boot_completed").strip() != "1":    # Android itself ready
                if fine_clock.now() > deadline:
                    raise RuntimeError(f"{emulator}: Android did not finish starting")
                time.sleep(2)
            device.start_game()
            device.warm()                         # the touch channel opens while the rest is prepared
            identity = (profile.get("emulator"), str(manager), str(copy["index"]))
            device.display_size()
            from royale.android_phone import emulator_info
            self._device, self._input = (adb, address, identity), device
            self._display = emulator_info(adb, address, identity)
            import royale.autoplay, royale.deck_check, royale.eyes  # noqa: E401, F401 - loaded here, not in the window
            self._prepare_deck(account)
        except Exception as error:        # whatever it is, the window is told: it would wait for ever
            self._prepared = f"{emulator}: {error}"[:200]

    def _prepare_deck(self, account):
        """The account owns the model's eight cards (official API; without it the game itself is the check)."""
        from royale.deck_check import missing_cards
        missing = missing_cards(account, self._play_cards) if self._play_cards else None
        self._prepared = tr("rm_missing_cards").format(cards=", ".join(missing)) if missing else True

    def _ask_match(self):
        """Main thread: the loop verified the deck and waits - show "which match" once."""
        if self._match_dialog is not None or self._match_choice is not None:
            return
        from .match_dialog import MatchDialog
        self._match_dialog = dialog = MatchDialog(self.engine.value().name, self.deck.currentText(),
                                                  self.auto_matches.value(), parent=self.window(),
                                                  verified=bool(self.autoplay.verified),
                                                  battle=self.engine.value().key != "native")
        dialog.finished.connect(self._match_answered)
        dialog.open()
        dialog.raise_()                       # the emulator may be in front
        dialog.activateWindow()

    def _match_answered(self, _code=None):
        if self._match_dialog is not None:
            self._match_choice = self._match_dialog.choice
            self._match_dialog = None

    def _launch_native(self):
        """Native Brain on an emulator: its own guarded Training Camp session (royale.native_training), bound to the
        copy that was just prepared - the same session the USB phone uses."""
        import subprocess
        self._auto_pending = False
        self._auto_timer.stop()
        try:
            if self._device is None or self._display is None:
                raise RuntimeError(tr("rm_autoplay_no_device"))
            info = self._display
            from royale.screen_geometry import profile_for
            profile = profile_for(*info["size"])
            if profile is None:
                raise RuntimeError(tr("rm_native_layout"))
        except (OSError, RuntimeError, ValueError, TypeError, subprocess.SubprocessError) as error:
            self._refused(f"Native: {error}"[:200])
            return
        if profile.name == "9:16":
            # 6.9.92: its frames are laid out as its phone (royale.native_layout) and the same loop and play gate as
            # CR-Bot run it: the deck checked, the match asked, Training Camp only, dry run respected
            self._launch_loop()
            if self.autoplay is not None and self.autoplay.running:
                self._auto_timer.start()                    # it asks which match, and shows how it goes
            return
        from .match_dialog import MatchDialog
        # its session plays Training Camp only, and checks the eight cards itself before every match
        self._match_dialog = dialog = MatchDialog(self.engine.value().name, self.deck.currentText(),
                                                  self.auto_matches.value(), battle=False, verified=False,
                                                  parent=self.window())

        def answered(_code):
            self._match_dialog = None
            if dialog.choice:
                self.auto_status.setText(tr("rm_autoplay_training"))
                self.native_device_ready.emit(info, dialog.choice["matches"])
            else:
                self.auto_status.setText(tr("rm_stopped"))
            self.refresh_controls()
        dialog.finished.connect(answered)
        dialog.open()

    def _launch_loop(self):
        """Main thread, once the device is ready: Live analysis with input, then the loop."""
        self._auto_pending = True
        if self.worker.state() == QProcess.NotRunning:
            self.run()
        self._auto_pending = False
        if not self.phone_feed or self.player.dispatch is self._no_input:
            self._refused(self.decision.text() or self.status.text() or tr("rm_autoplay_no_device"))
            return
        from royale.autoplay import MatchLoop, model_deck_link, read_words, trainer_battle
        from royale.eyes import in_battle
        from royale.screen_geometry import Geometry

        def frames():
            return self._latest_frame

        def dry():
            sample = self._latest_frame
            if sample is None:
                return True
            rgb, _t, viewport = sample
            geometry = Geometry(rgb.shape[1], rgb.shape[0], viewport)
            return not geometry.supported or not geometry.profile.verified

        def report(text):
            self._auto_text = text

        def mark(point, is_dry):
            self.player.marks.append((self.player.clock(), point, point, is_dry))

        device = self.player.dispatch
        self.player.enabled = False
        cards = self._play_cards
        self._match_choice = None

        def verify_deck(rgb):
            from royale.deck_check import check
            from royale.model_manager import CLASH_AI
            try:
                return check(rgb, cards, CLASH_AI / "assets/card_templates.npz")
            except ValueError:
                import cv2                      # the page it refused, to see why
                picture = Path.home() / ".CoC_Bot" / "royale_deck_refused.png"
                cv2.imencode(".png", rgb[:, :, ::-1])[1].tofile(picture)
                raise

        self.autoplay = MatchLoop(frames, read_words, device.tap, in_battle, self.player,
                                  matches=self.auto_matches.value(), dry=dry, report=report, mark=mark,
                                  mode="training" if self.engine.value().key == "native" else self.auto_mode.value(),
                                  deck_link=model_deck_link(cards), verify_deck=verify_deck,
                                  choose=lambda: self._match_choice,
                                  open_link=getattr(device, "open_link", None),
                                  ready=lambda: self._analysing,
                                  restart_game=getattr(device, "restart_game", None),
                                  trainer_battle=trainer_battle)
        self._results_logged = 0
        self._latest_frame = None
        self.autoplay.start()
        self.refresh_controls()

    def _autoplay_tick(self):
        if self._auto_pending:
            if self._prepared is None:
                return
            if self._prepared is not True:
                self._auto_pending = False
                self._auto_timer.stop()
                self._refused(str(self._prepared))
                return
            self._prepared = None
            if self.engine.value().key == "native":
                self._launch_native()
            else:
                self._launch_loop()
        if self._auto_text:
            self.auto_status.setText(self._auto_text)
        self._log_results()
        if self.autoplay is not None and self.autoplay.running and self.autoplay.state == "choose":
            self._ask_match()
        if self.autoplay is None or not self.autoplay.running:
            self._auto_timer.stop()
            self.refresh_controls()

    def _log_results(self):
        """6.9.88: every finished battle (and its result, when the result screen said it) into the session log."""
        loop = self.autoplay
        if loop is None or self.session_log is None:
            return
        done = getattr(self, "_results_logged", 0)
        for record in list(loop.results)[done:]:
            if record["result"] is None and loop.running and record is loop.results[-1]:
                break                                   # its result screen may still be read
            self.session_log.result({**record, "stats": loop.stats()})
            done += 1
        self._results_logged = done

    def stop_autoplay(self):
        if self._auto_pending:                       # still preparing the device: the loop never starts
            self._auto_pending, self._prepared = False, None
            self._auto_timer.stop()
            self.auto_status.setText(tr("rm_stopped"))
        if self.autoplay is not None:
            self.autoplay.stop(tr("rm_stopped"))
        if self._match_dialog is not None:
            self._match_dialog.reject()

    def play_mode(self):
        """("play" | "dry" | "watch", why it does not tap) - what a proposal of the model leads to right now.
        Only reports: dry run and the play gate stay exactly as the user set them."""
        player = self.player
        if player.enabled:
            return "play", ""
        if self._auto_pending or (self.autoplay is not None and self.autoplay.running):
            return "watch", "waiting for the battle (Start playing)"
        if player.dispatch is self._no_input:
            return "watch", "no input on this device"
        return "watch", "playing is off"

    def emergency_stop(self):
        """F9: no tap from now on (the play gate refuses even if the battle loop enables it), then stop everything."""
        self.player.halted = True
        self.player.enabled = False
        if self.session_log is not None:
            self.session_log.play({}, "STOP · emergency stop (F9)")
        self.stop_analysis()
        self.auto_status.setText(tr("rm_estop_done"))
        self.status.setText(tr("rm_estop_done"))

    def stop_analysis(self):
        from royale.live_session import SESSION
        from royale.memory_runtime import RUNTIME
        SESSION.stop()
        RUNTIME.stop()
        self.player.cancel_pending("Stopped")
        self.stop_autoplay()
        self.training_cancelled.emit()
        if self.stopping or self.worker.state() == QProcess.NotRunning:
            return
        self.stopping = True
        self.status.setText(tr("rm_stopping"))
        try:
            (Path(self.session.name) / "stop").touch()
        except OSError:
            self.worker.kill()
        if self.native_socket is not None:
            self.native_socket.abort()
        elif self.phone_feed:
            self.worker.closeWriteChannel()
        job = self.session
        QTimer.singleShot(5000, lambda: self.worker.kill() if self.session is job else None)
        self.refresh_controls()

    def shutdown(self):
        if self.worker.state() != QProcess.NotRunning:
            self.stop_analysis()
            if not self.worker.waitForFinished(600):
                self.worker.kill()
                self.worker.waitForFinished(1000)
        self.native_encoder.shutdown(wait=False, cancel_futures=True)

    def cleanup(self):
        self.active_engine.setText(tr("rm_engine_idle"))
        self.inference_times.clear()
        self.phone_feed = False
        self.native_feed = False
        self.native_inflight = None
        if self.native_socket is not None:
            self.native_socket.abort()
            self.native_socket.deleteLater()
            self.native_socket = None
        if self.native_pending is not None:
            self.native_pending[2].cancel()
            self.native_pending = None
        self.feed_context = None
        self.phone_boxes.clear()
        self.phone_tracker.reset()
        self.player.enabled = False
        if hasattr(self.player.dispatch, "close"):
            self.player.dispatch.close()
        self.player.dispatch = self._no_input
        self._phone_times.clear()
        if self.session is not None:
            self.session.cleanup()
            self.session = None
        if self.session_log is not None:
            self.session_log.close()
            self.session_log = None
        self.estop.unregister()

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.status.setText(self.worker.errorString())
            self.cleanup()
            self.refresh_controls()

    def finished(self, code, _exit_status):
        self.live.stop()
        self.read_events()
        self.read_error()
        if self.stopping:
            self.status.setText(tr("rm_stopped"))
        elif code:
            lines = [line for line in self.stderr.splitlines() if line.strip()]
            self.status.setText(lines[-1] if lines else tr("rm_failed"))
        self.stopping = False
        self.cleanup()
        self.training_cancelled.emit()
        self.refresh_controls()
