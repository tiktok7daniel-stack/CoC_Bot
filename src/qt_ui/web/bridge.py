"""The Qt WebChannel object the web face talks to (``window.cf`` in the page).

``request(rid, name, args_json)`` answers through the ``answered(rid, json)`` signal:
  - data calls (``api.CALLS``) run on a worker thread, so a slow read never freezes the window;
  - actions that touch the running window (Start, Stop, F9, model / deck choice, Training Lab buttons) run on the
    Qt thread, through the same widgets the Qt faces use: nothing that starts, stops or plays is written twice.
``pushed(json)`` sends the live status once a second (model, device, game, decision, inference timing).
"""
import json
import threading
import time
import traceback

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from . import api


class Bridge(QObject):
    answered = Signal(str, str)
    pushed = Signal(str)
    window = Signal(str)                              # the window's state (maximized, full screen) for the title bar
    _done = Signal(str, str)                          # worker thread -> Qt thread

    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.ready_at = None
        self._last_push = None
        self.notices = []
        self._emulator_snapshot = ("", ())
        self._saving_emulator = False
        from royale.screen_record import ScreenRecorder
        self.recorder = ScreenRecorder()
        self.m.store.loaded.connect(self._restore_play_deck)
        self.shown = {}                                # page -> perf_counter when the page said it is drawn
        self._done.connect(self.answered)
        self.actions = {f.__name__: f for f in (
            self.state, self.set_model, self.set_deck, self.set_mode, self.set_matches, self.start_play,
            self.watch, self.stop, self.emergency_stop, self.pick_device, self.open_library, self.use_deck,
            self.record_screen, self.open_game_deck, self.scan_collection, self.set_language,
            self.train_deck, self.train_eyes, self.stop_eyes, self.train_self, self.stop_self, self.run_health,
            self.open_workbench, self.copy, self.set_theme, self.perf, self.page_shown, self.page_ready,
            self.toast, self.win_state, self.win_min, self.win_max, self.win_fullscreen, self.win_close,
            self.win_move, self.win_resize, self.crforge_open, self.crforge_place, self.crforge_command,
            self.crforge_close, self.crforge_status, self.update_apply)}
        self._first_shown = False
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.push)
        self.timer.start()

    # ------------------------------------------------------------------ the channel
    @Slot(str, str, str)
    def request(self, rid, name, args_json):
        try:
            args = json.loads(args_json or "[]")
        except ValueError:
            args = []
        if name in self.actions:
            self.answered.emit(rid, self._wrap(lambda: self.actions[name](*args)))
        elif name == "setup_check":
            account = self.m.store.account or ""
            preview = len(args) == 2 and args[1] is True
            threading.Thread(target=lambda: self._done.emit(rid, self._wrap(lambda: self._check_setup(account, preview))),
                             daemon=True, name="cf-web-setup").start()
        elif name == "select_emulator":
            self._select_emulator(rid, *args)
        elif name in api.CALLS:
            threading.Thread(target=lambda: self._done.emit(rid, self._wrap(lambda: api.CALLS[name](*args))),
                             daemon=True, name=f"cf-web-{name}").start()
        else:
            self.answered.emit(rid, json.dumps({"error": f"unknown call '{name}'"}))

    @staticmethod
    def _wrap(fn):
        try:
            return json.dumps({"data": fn()}, default=str)
        except Exception as e:                          # shown in the page, with the place it failed
            return json.dumps({"error": f"{type(e).__name__}: {e}",
                               "where": traceback.format_exc(limit=3).splitlines()[-3:]})

    def push(self):
        if self.ready_at is None:
            return
        try:
            body = json.dumps(self.state(), default=str)
        except Exception as e:                          # a status line never takes the window down
            body = json.dumps({"error": str(e)})
        if body != self._last_push:                     # unchanged state: nothing sent, the page does not redraw
            self._last_push = body
            self.pushed.emit(body)

    # ------------------------------------------------------------------ status
    @property
    def m(self):
        return self.w.manager

    def state(self):
        m = self.m
        running = bool(m.autoplay is not None and getattr(m.autoplay, "running", False))
        model = m.engine.value()
        problem = m.start_problem() if model else "no model"
        device = None
        try:
            from ..components.emulator_picker import configured, remembered
            row = remembered(m.store.APP, m.store.account) or configured(m.store.APP, m.store.account)
            if row:
                account, copies = self._emulator_snapshot
                seen = next((copy for copy in copies if copy["emulator"] == row["emulator"]
                             and str(copy["index"]) == str(row["index"])), None) if account == m.store.account else None
                device = {"emulator": row["emulator"], "index": row["index"],
                          "name": seen["name"] if seen else row.get("name"),
                          "title": seen["title"] if seen else row.get("title"),
                          "running": seen["running"] if seen else None,
                          "adb_ready": seen["adb"] == "device" if seen else None,
                          "game_open": seen["game_open"] if seen else None}
        except Exception:
            device = None
        online = getattr(self.w.api, "online", None)
        inf = list(getattr(m, "inference_ms", ()) or ())
        from royale.live_session import SESSION
        from royale.memory_runtime import capabilities
        session = SESSION.snapshot()
        if session['active'] and not session['record_only'] and session['frame'] and session['frame']['age_ms'] > 650:
            m.player.cancel_pending("Capture lost or stale")
        session['recording'] = {"running": self.recorder.running, "reason": self.recorder.reason,
                                "folder": self.recorder.folder}
        from royale import deck_library
        active = deck_library.active()
        if active:
            active["playable"] = self.deck_signature(active["cards"]) == self.deck_signature(m.deck.currentData() or ())
        return {
            "active_deck": active,
            "app": True,
            "models": [{"index": i, "name": m.engine.itemData(i).name, "key": m.engine.itemData(i).key}
                       for i in range(m.engine.count()) if m.engine.itemData(i) is not None],
            "model_index": m.engine.currentIndex(), "model": model.name if model else None,
            "model_problem": problem or "",
            "decks": [{"index": i, "name": m.deck.itemText(i), "cards": list(m.deck.itemData(i) or ())}
                      for i in range(m.deck.count())],
            "deck_index": m.deck.currentIndex(),
            "modes": [{"index": i, "name": m.auto_mode.itemText(i), "key": m.auto_mode.itemData(i)}
                      for i in range(m.auto_mode.count())
                      if not model or model.key != "native" or m.auto_mode.itemData(i) == "training"],
            "account": m.store.account, "language": m.store.APP.get("crownlab_language", "en"),
            "notices": self.notices,
            "can_record": bool(device and not running and not m.analyzing and not self.recorder.running),
            "session": session, "memory_backend": capabilities(),
            "mode_index": m.auto_mode.currentIndex(), "matches": m.auto_matches.value(),
            "running": running, "analyzing": bool(m.analyzing or self.recorder.running),
            "can_start": bool(m.auto_button.isEnabled()) and not running and not self.recorder.running,
            "can_watch": bool(m.start.isEnabled()) and not m.analyzing,
            "start_reason": m.start_reason.text(), "status": m.auto_status.text() or m.status.text(),
            "fps": m.inference_fps, "decision": m.decision.text() or m.last_proposal or "",
            "device": device, "server_online": online is not False,
            "inference": api.percentiles(inf[-300:]),
            "theme": self.w.theme,
        }

    # ------------------------------------------------------------------ the window (the page's title bar)
    def push_window(self):
        self.window.emit(json.dumps(self.w.window_state()))

    def win_state(self):
        return self.w.window_state()

    def win_min(self):
        self.w.showMinimized()
        return self.w.window_state()

    def win_max(self):
        return self.w.toggle_maximized()

    def win_fullscreen(self):
        return self.w.toggle_fullscreen()

    def win_close(self):
        self.recorder.stop()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self.w.close)               # after this answer has gone back to the page
        return {"ok": True}

    def update_apply(self):
        """Hand the update to its own process (royale.updater), then close: it opens Crownlab again when done."""
        from PySide6.QtCore import QTimer
        from royale import updater
        if self.m.autoplay is not None and getattr(self.m.autoplay, "running", False):
            return {"error": "Stop the session first."}
        out = updater.start()
        if out.get("ok"):
            QTimer.singleShot(400, self.w.close)         # after this answer has gone back to the page
        return out

    def win_move(self):
        return {"ok": self.w.start_move()}

    def win_resize(self, edges):
        edges = [e for e in (edges or []) if e in ("left", "right", "top", "bottom")]
        return {"ok": self.w.start_resize(edges)}

    # ------------------------------------------------------------------ CRForge's own window in the CRForge section
    def crforge_open(self, options):
        return self.w.crforge.open(options)

    def crforge_place(self, rect, shown):
        return self.w.crforge.place(rect, shown)

    def crforge_command(self, text):
        return self.w.crforge.command(text)

    def crforge_close(self):
        return self.w.crforge.close()

    def crforge_status(self):
        return self.w.crforge.status()

    def perf(self):
        return api.performance(getattr(self.m, "inference_ms", ()) or ())

    # ------------------------------------------------------------------ choices and actions (Qt thread)
    def set_model(self, i):
        self.m.engine.setCurrentIndex(int(i))
        return self.state()

    def set_deck(self, i):
        self.m.deck.setCurrentIndex(int(i))
        return self.state()

    def set_mode(self, i):
        self.m.auto_mode.setCurrentIndex(int(i))
        return self.state()

    def set_matches(self, n):
        self.m.auto_matches.setValue(int(n))
        return self.state()

    def start_play(self, cards=None, mode=None):
        if self.recorder.running:
            return {"error": "Stop recording before starting control."}
        if cards is not None and self.deck_signature(cards) != self.deck_signature(self.m.deck.currentData() or ()):
            return {"error": "Select a model that supports the exact forms in this deck."}
        model = self.m.engine.value()
        if model is None:
            return {"error": "Select an AI model first."}
        if mode is not None:
            if model.key == "native" and mode != "training":
                return {"error": "Native Brain supports Training Camp only."}
            index = self.m.auto_mode.findData(mode)
            if index < 0:
                return {"error": "This mode is unavailable."}
            self.m.auto_mode.setCurrentIndex(index)
        if not self.m.auto_button.isEnabled():
            return {"error": self.m.start_reason.text() or "Start is not possible now"}
        if (model.mode != "crforge" and self.m.configured_transport() not in ("usb", "wifi")
                and not self.state()["device"]):
            return {"error": "Choose an emulator in Setup & settings first.", "code": "needs_device"}
        if self._saving_emulator:
            return {"error": "Wait for the emulator selection to be saved."}
        self.m.auto_button.click()
        return {"ok": True}

    def watch(self):
        if not self.m.start.isEnabled():
            return {"error": self.m.start_reason.text() or "Watch is not possible now"}
        self.m.start.click()
        return {"ok": True}

    def stop(self):
        self.recorder.stop()
        self.m.play_stop.click()
        if self.m.analyzing:
            self.m.stop.click()
        return {"ok": True}

    def emergency_stop(self):
        self.recorder.stop()
        self.m.emergency_stop()
        return {"ok": True}

    def pick_device(self):
        self.w.show_web()
        self.w.view.page().runJavaScript("window.cfGo && window.cfGo('setup')")
        return self.state()

    def _check_setup(self, account, preview=False):
        result = api.setup_check(account, preview=preview)
        self._emulator_snapshot = (account, tuple(result["devices"]))
        return result

    def _select_emulator(self, rid, emulator=None, index=None, *extra):
        from copy import deepcopy
        from ..components.emulator_picker import remember, usable
        from settings import set_emulator_link
        m, status = self.m, self.state()
        store = m.store
        account, rows = self._emulator_snapshot
        row = next((copy for copy in rows if copy["emulator"] == emulator
                    and str(copy["index"]) == str(index)), None)
        error = ""
        if self._saving_emulator or status["running"] or status["analyzing"] or m._auto_pending:
            error = "Stop the current session before changing the emulator."
        elif extra or not store.account or account != store.account or not row:
            error = "Refresh the emulator list for the current account and try again."
        elif not usable(row):
            error = "This running copy needs an ADB connection and Clash Royale."
        if error:
            self.answered.emit(rid, json.dumps({"data": {"error": error}}))
            return

        self._saving_emulator = True
        keys = ("royale_emulator", "royale_live_source", "royale_emulator_links", "emulator_links")
        previous = {key: deepcopy(store.APP[key]) for key in keys if key in store.APP}
        store.APP["royale_emulator"] = row["emulator"]
        store.APP["royale_live_source"] = "emulator"
        set_emulator_link(store.APP, account, row["index"], royale=True)
        store.changed()

        def saved(ok):
            self._saving_emulator = False
            if ok:
                remember(account=account, choice=row)
                if store.account == account:
                    m._chosen = row
                    m.sync_configured_source()
                    m.refresh_controls()
                self.push()
            else:
                for key in keys:
                    store.APP.pop(key, None)
                store.APP.update(previous)
                store.changed()
            self.answered.emit(rid, json.dumps({"data": {"ok": ok, **({} if ok else {"error": "Could not save the emulator selection."})}}))

        store.save(silent=True, done=saved)

    def record_screen(self):
        """Capture the selected device without a model or any input driver."""
        m = self.m
        if not self.state()["can_record"] or not m.live_context():
            return {"error": "Select a connected device and stop the current session first."}
        self.recorder.start(m.store.APP, m.store.account, m.live_context(), m.deck.currentData() or ())
        return {"ok": True}

    def open_game_deck(self, cards):
        from royale import deck_library, deck_pick
        from royale.crbot_play import AdbTaps, emulator_device
        status = self.state()
        if status["running"] or status["analyzing"]:
            return {"error": "Stop the current session first."}
        deck = deck_library.describe(cards)
        if not deck["copy_url"]:
            return {"error": "Choose a complete deck first."}
        adb, serial, _ = emulator_device(self.m.store.APP, self.m.store.account)
        AdbTaps(adb, serial).open_link(deck_pick.deck_link(deck["card_ids"]))
        return {"ok": True}

    def scan_collection(self):
        self.w.screens["royale"].scan_cards_now()
        return {"ok": True}

    def set_language(self, language):
        if language not in ("en", "ar"):
            return {"error": "Unknown language."}
        self.m.store.set("crownlab_language", language, "app")
        self.m.store.save(silent=True)
        return self.state()

    @staticmethod
    def deck_signature(cards):
        from royale import deck_library
        return sorted((deck_library.key(card), deck_library.form_of(card)) for card in cards)

    def notify(self, text, kind, persistent=False):
        notice_id = self.notices[-1]["id"] + 1 if self.notices else 1
        self.notices = [*self.notices[-15:], {"id": notice_id, "text": text, "kind": kind, "persistent": persistent}]
        self.push()

    def open_library(self):
        self.m.open_library()
        return {"ok": True}

    def _deck(self, deck_id):
        from royale import deck_library as L
        rows, _ = L.all_decks(source="everything")
        for d in rows:
            if d["id"] == deck_id:
                return d
        raise KeyError(f"no deck '{deck_id}'")

    def _restore_play_deck(self):
        from royale import deck_library
        active = deck_library.active()
        if not active or not active.get("model"):
            return
        engine = self.m.engine
        index = next((i for i in range(engine.count()) if getattr(engine.itemData(i), "key", None) == active["model"]), -1)
        if index >= 0:
            engine.setCurrentIndex(index)
            self._match_deck(active["cards"])

    def _match_deck(self, cards):
        deck = self.m.deck
        wanted = self.deck_signature(cards)
        for i in range(deck.count()):
            if self.deck_signature(deck.itemData(i) or ()) == wanted:
                deck.setCurrentIndex(i)
                return True
        return False

    def use_deck(self, deck_id):
        """The deck's first model and the deck itself in Play (same rule as the Qt Deck Library)."""
        from royale import deck_library
        d = self._deck(deck_id)
        m = self.m
        model_set = False
        for i in range(m.engine.count()):
            if m.engine.itemData(i).name in d["models"]:
                m.engine.setCurrentIndex(i)
                model_set = True
                break
        deck_set = self._match_deck(d["cards"])
        deck_library.select(d, m.engine.value().key if deck_set and m.engine.value() else None)
        self.push()
        return {"model_set": model_set, "deck_set": deck_set,
                "note": "" if deck_set else "This deck is not in Play's deck list (no model plays it yet)."}

    def train_deck(self, deck_id):
        from royale import card_intel
        d = self._deck(deck_id)
        names = [(card_intel.get(c) or {}).get("vision_name") for c in d["cards"]]
        if None in names:
            return {"error": "This deck has a card the training engine does not know."}
        lab = self.w.screens.get("royale_training")
        box = getattr(lab, "training_deck", None)
        if box is None:
            return {"error": "The Training Lab is not available in this build."}
        value = tuple(names)
        i = box.findData(value)
        if i < 0:
            box.addItem(d["name"], value)
            i = box.count() - 1
        box.setCurrentIndex(i)
        return {"ok": True, "deck": d["name"]}

    def _lab(self):
        lab = self.w.screens.get("royale_training")
        if lab is None:
            raise api.NeedsApp("the Training Lab screen is not in this window")
        return lab

    def train_eyes(self):
        self._lab().train_eyes()
        return {"ok": True}

    def stop_eyes(self):
        self._lab().stop_eyes()
        return {"ok": True}

    def train_self(self):
        lab = self._lab()
        box = getattr(lab, "training_deck", None)
        lab.train_self()
        return {"ok": True, "deck": box.currentText() if box is not None else None}

    def stop_self(self):
        self._lab().stop_self()
        return {"ok": True}

    def run_health(self):
        self._lab().run_health()
        return {"ok": True}

    def open_workbench(self, page):
        """The full Qt tool for a page (Training Lab, CRForge / FirstLight, Live view, Settings and logs)."""
        self.w.show_workbench(page)
        return {"ok": True}

    def copy(self, text):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(str(text))
        return {"ok": True}

    def set_theme(self, mode):
        self.w.save_theme("dark" if mode == "dark" else "light")
        return {"ok": True}

    def toast(self, text, kind="ok"):
        self.w.toast.show_msg(str(text), kind)
        return {"ok": True}

    # ------------------------------------------------------------------ timing marks from the page
    def page_ready(self):
        if self.ready_at is None:
            self.ready_at = time.perf_counter()
            import startup_status
            startup_status.stage("Almost ready…")
        return {"ok": True}

    def page_shown(self, page):
        self.shown[str(page)] = time.perf_counter()
        if not self._first_shown:
            self._first_shown = True
            self.w.finish_startup()
            import startup_status
            startup_status.ready()
        return {"ok": True}
