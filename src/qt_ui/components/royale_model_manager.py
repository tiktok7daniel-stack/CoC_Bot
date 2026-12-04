"""Model controls hosted by the existing Royale AI screen."""
import json
import time
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QAbstractSocket, QTcpSocket
from PySide6.QtWidgets import QApplication, QFileDialog, QGridLayout, QLayout, QSizePolicy

from royale.deck_catalog import display_cards, page, signature, variant_key
from royale.firstlight_decks import load_reviewed_deck
from royale.model_manager import SHARED_LIVE_MODELS, analysis_command, compatible_decks, models, reviewed_deck_label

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


class RoyaleModelManager(GlassCard):
    training_event = Signal(object, object)
    training_cancelled = Signal()

    def __init__(self, store=None):
        super().__init__("rm_title", "bolt", pad=10)
        self.store = store
        self.filling_selection = True
        self.review_deck = None
        catalogue = page(limit=0)
        self.catalogue = page(limit=catalogue["total"])["items"]
        self.engine = Combo([(m, m.name) for m in models()])
        self.checkpoint = Combo([])
        self.deck = Combo([])
        self.device = Combo([("cuda", "GPU · CUDA"), ("cpu", "CPU")])
        self.input = Combo([("recording", "rm_clip"), ("live", "rm_usb"), ("simulator", "rm_sim")])
        self.start = IconButton("play", "rm_start", kind="go")
        self.stop = IconButton("stop", "rm_stop")
        self.recording_button = IconButton(key="rm_pick_clip")
        self.evidence_button = IconButton(key="rm_pick_evidence")
        self.info = label("", "sub", wrap=True)
        self.status = label("", "sub", wrap=True)
        self.status.setTextFormat(Qt.PlainText)
        self.decision = label("", "sub", wrap=True)
        self.decision.setTextFormat(Qt.PlainText)
        self.source = self.evidence = self.review = self.session = None
        self.stopping = False
        self.phone_feed = False
        self.native_feed = False
        self.native_encoder = ThreadPoolExecutor(max_workers=1, thread_name_prefix="native-frame")
        self.native_pending = None
        self.native_socket = None
        self.native_inflight = None
        self.training_frames = {}
        self.feed_context = None
        self.phone_boxes = {}
        self.inference_times = deque(maxlen=32)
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

        fields = QGridLayout()
        fields.setHorizontalSpacing(8)
        fields.setVerticalSpacing(6)
        fields.setRowMinimumHeight(1, 42)
        for column, (key, control) in enumerate((
            ("rm_model", self.engine), ("rm_checkpoint", self.checkpoint),
            ("rm_deck", self.deck), ("rm_device", self.device), ("rm_input", self.input),
        )):
            caption = label(key=key, role="sub")
            caption.setBuddy(control)
            fields.addWidget(caption, 0, column)
            fields.addWidget(control, 1, column)
        self.add(fields)
        actions = QGridLayout()
        actions.setHorizontalSpacing(8)
        actions.setRowMinimumHeight(0, 40)
        for column, button in enumerate((self.recording_button, self.evidence_button, self.start, self.stop)):
            button.setStyleSheet("QPushButton { min-height: 24px; }")
            button.setMinimumHeight(40)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            actions.addWidget(button, 0, column)
        self.add(actions)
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
        self.add(self.deck_status)
        self.add(self.info)
        self.add(self.active_engine)
        self.add(self.status)
        self.add(self.decision)

        self.worker = QProcess(self)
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
                if cards and list(signature(cards)) == value.get("deck"):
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

    def save_selection(self):
        if self.store is None or self.store.filling or self.filling_selection or not self.store.APP:
            return
        model = self.engine.value()
        value = {"model": model.key, "deck": list(signature(self.deck.currentData() or ())),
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
        self.review_deck = None
        if model.mode == "reviewed" and self.review:
            try:
                self.set_review_deck(model, self.review)
            except (OSError, ValueError, KeyError, TypeError):
                self.review = None
        self._selected_transport = self.configured_transport()
        self.input.set_value(self.preferred_input(model))
        self.device.set_value("cpu" if model.mode in {"simulator", "reviewed"} else "cuda")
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
        if model.key in SHARED_LIVE_MODELS and self.configured_transport() in {"usb", "wifi", "mumu"}:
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
            details = list(display_cards(self.deck.currentData() or ()))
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
        mode = {"simulator": "rm_deck_sim", "reviewed": "rm_deck_review"}.get(model.mode, "rm_deck_profile")
        summary = tr(mode) if details else ""
        if all_costs:
            summary += f" · {tr('rm_average_elixir').format(value=total / 8)}"
        self.deck_status.setText(summary)

    def describe_model(self):
        for index in range(self.engine.count()):
            option = self.engine.itemData(index)
            self.engine.setItemText(index, f"{option.name} · {tr('rm_state_' + option.status)}")
        model = self.engine.value()
        if model.mode == "simulator":
            description = tr("rm_sim_only")
        elif model.mode == "inventory":
            description = tr("rm_checkpoint_only" if model.available else "rm_missing")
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
        source = self.review if reviewed else self.source
        live = self.input.value() == "live"
        cr_bot = model.key == "cr-bot"
        shared_live = self.preferred_input(model) == "live"
        app = self.store.APP if self.store is not None else {}
        transport = app.get("royale_live_source")
        label = "ra_wifi" if transport == "wifi" else "rm_usb"
        if transport not in {"usb", "wifi"} and app.get("royale_emulator") == "mumu":
            label = "rm_mumu_live"
        self.input.setItemText(self.input.findData("live"), tr(label))
        recording_label = "rm_review_file" if reviewed else "rm_recording_only" if model.key == "native" and not shared_live else "rm_clip"
        self.input.setItemText(self.input.findData("recording"), tr(recording_label))
        # Re-evaluate the selected transport label without changing a running model.
        self.input.setToolTip(self.input.currentText())
        self.engine.setEnabled(idle)
        self.checkpoint.setEnabled(idle and self.checkpoint.count() > 0)
        self.deck.setEnabled(idle and self.deck.count() > 0)
        self.device.setEnabled(idle and runnable and (cr_bot or reviewed))
        self.input.setEnabled(idle and runnable and shared_live)
        self.recording_button.setText(tr("rm_review_file" if reviewed else "rm_pick_clip"))
        self.recording_button.setEnabled(idle and runnable and not (live or simulator))
        self.evidence_button.setEnabled(idle and runnable and cr_bot and not live and self.source is not None)
        self.recording_button.setToolTip(str(source or tr("rm_review_file" if reviewed else "rm_pick_clip")))
        self.evidence_button.setToolTip(str(self.evidence or ""))
        self.start.setEnabled(idle and runnable and (live or simulator or source is not None))
        self.stop.setEnabled(not idle and not self.stopping)

    def pick_recording(self):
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
        if transport == "mumu":
            links = (app.get("royale_emulator_links") or {}).get("mumu") or {}
            return (account, transport, app.get("mumu_path"), links.get(account))
        return None

    def run(self):
        if self.worker.state() != QProcess.NotRunning:
            return
        model = self.engine.value()
        live = self.input.value() == "live"
        evidence = self.evidence if model.key == "cr-bot" and not live else None
        source = self.review if model.mode == "reviewed" else self.source
        try:
            mumu = None
            context = self.live_context() if live else None
            phone_feed = bool(context and model.key in SHARED_LIVE_MODELS)
            expected_identity = None
            if phone_feed and context[1] == "mumu":
                from gui_server.emu_setup import account_copy

                profile, manager, copy = account_copy(self.store.APP, self.store.account)
                if profile["emulator"] != "mumu" or not manager or not copy:
                    raise ValueError(tr("rm_mumu_link"))
                expected_identity = ("mumu", str(manager), str(copy["index"]))
            if live and not phone_feed:
                raise ValueError(tr("rm_live_unavailable"))
            self.session = TemporaryDirectory(prefix="clash-farmer-ai-")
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
        self.status.setText(tr("rm_starting"))
        self.inference_times.clear()
        self.active_engine.setText(tr("rm_engine_pending").format(name=model.name))
        self.decision.clear()
        self.last_proposal = ""
        stop_file = Path(self.session.name) / "stop"
        environment = QProcessEnvironment.systemEnvironment()
        if model.mode != "simulator":
            environment.remove("PYTHONPATH")
            environment.remove("PYTHONHOME")
        self.worker.setProcessEnvironment(environment)
        self.phone_feed = phone_feed
        self.native_feed = phone_feed and model.key == "native"
        self.feed_context = context if phone_feed else None
        self.phone_boxes.clear()
        self._phone_serial = expected_identity  # MuMu is pinned before the first frame
        self._phone_sent = 0, 0
        self.native_pending = None
        self.training_frames.clear()
        if self.native_feed:
            args = [*args, "--local-feed"]
        self.worker.start(python, [*args, "--stop-file", str(stop_file)])
        if not phone_feed or self.native_feed:
            self.worker.closeWriteChannel()
        self.refresh_controls()

    def offer_phone_frame(self, sample, serial):
        if (not self.phone_feed or not serial or not sample or self.stopping
                or self.worker.state() != QProcess.Running):
            return
        if self.feed_context != self.live_context() or (self._phone_serial and self._phone_serial != serial):
            self.stop_analysis()
            return
        self._phone_serial = serial
        if self.native_feed:
            if (self.native_socket is None or self.native_socket.state() != QAbstractSocket.ConnectedState
                    or self.native_socket.bytesToWrite() or self.native_inflight is not None):
                return
        elif self.worker.bytesToWrite():
            return
        seq, rgb, received = sample
        last_seq, last_time = self._phone_sent
        h, w = rgb.shape[:2]
        age = time.monotonic() - received
        if seq == last_seq or received - last_time < .245 or w >= h or not 0 <= age <= .65:
            if not self.native_feed or self.native_pending is None:
                return
        if self.native_feed:
            if self.native_pending is not None:
                pending_seq, pending_received, future = self.native_pending
                if not future.done():
                    return
                self.native_pending = None
                if 0 <= time.monotonic() - pending_received <= .65:
                    self._write_feed_frame(pending_seq, pending_received, *future.result())
                return
            self._phone_sent = seq, received
            self.native_pending = seq, received, self.native_encoder.submit(encode_native_frame, rgb)
            return
        self._phone_sent = seq, received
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
        destination.write(HEADER.pack(seq, time.perf_counter() - (time.monotonic() - received), width, height))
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
            decision = event.get("decision")
            outcome = event.get("outcome")
            if outcome:
                reason = event.get("wait_reason") or outcome
                latency = event.get("inference_ms")
                if isinstance(latency, (int, float)):
                    self.inference_times.append(time.monotonic())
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
                        detail += "\n" + hand_status
                self.decision.setText(detail)

    def read_error(self):
        self.stderr = (self.stderr + bytes(self.worker.readAllStandardError()).decode("utf-8", "replace"))[-4096:]

    @property
    def inference_fps(self):
        times = self.inference_times
        if not self.analyzing or len(times) < 2 or time.monotonic() - times[-1] > 2:
            return 0
        return (len(times) - 1) / max(.001, times[-1] - times[0])

    @property
    def analyzing(self):
        return self.worker.state() != QProcess.NotRunning

    def stop_analysis(self):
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
        if self.session is not None:
            self.session.cleanup()
            self.session = None

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.status.setText(self.worker.errorString())
            self.cleanup()
            self.refresh_controls()

    def finished(self, code, _exit_status):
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
