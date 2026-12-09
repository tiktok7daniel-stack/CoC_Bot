"""
CR-Bot plays the match: turn its Live proposals into real card plays on the linked MuMu copy / Android phone.

Until 6.9.60 CR-Bot only proposed moves ("control_disabled"). This is the gate between a proposal and a tap. A play is
sent only when ALL of these hold, otherwise it is skipped with a reason shown in the AI Models card:
  - the user switched "CR-Bot plays" on (off by default) and the session is the Live frame feed of the linked device
  - the event is a proposal for the frame the app sent, and that frame is at most MAX_FRAME_AGE old now
  - the game viewport in the frame matches a measured layout profile (royale.screen_geometry: 9:16 emulators, 20:9
    phones); the hand slot and the arena come from that profile, never from fixed 9:16 fractions
  - the target is a screen fraction inside that profile's arena (never the hand row, the top bar or the margins)
  - the proposed card is one of the 4 visible hand cards, marked ready, and the elixir read covers its cost
  - at least MIN_GAP seconds since the last play, and never twice for the same frame
Input goes through ADB on the exact device the frames come from (`input tap` card, then `input tap` target).
STAGED (6.11): with an input that can tap one point (AdbTaps, FastTaps), a play is made as a player makes it, one decision
at a time: a proposal that passes every rule above taps the card (selected), and the model's NEXT answer decides the rest -
the same card again: its target is taken from that newer answer and tapped (deployed); another card: that card is tapped
(the game moves the selection to it); no proposal twice, or the card no longer playable: the selected card is tapped again
(the game drops the selection). A selection the model does not follow up within SELECT_SECONDS is dropped the same way.
Every tap comes from a decision of the model: nothing is added, delayed on purpose or made to look human. A deployment is
confirmed only by the game (another card in its slot); one not confirmed within CONFIRM_SECONDS is shown as such.
After Stop or F9 nothing more is tapped, a selection included.
DRY RUN (6.9.61): with dry_run on, or on a profile not yet verified on a real device (20:9 until the user's REDMAGIC
screenshots confirm it), the play is computed, checked and drawn on the Live picture but NOT sent.
"""
from collections import deque
import queue, subprocess, threading, time
import uuid

from royale import fine_clock

from royale.observation_contract import proposal_target
from royale.screen_geometry import Geometry

MAX_FRAME_AGE = 0.65        # s between the frame the model saw and the tap (as royale.execution_preview)
MIN_GAP = 0.8               # s between two plays
MARK_SECONDS = 1.5          # how long a play / dry-run play stays drawn on the Live picture
SELECT_SECONDS = 1.2        # a selected card the model does not follow up by then is let go
CONFIRM_SECONDS = 2.5       # a deployed card the game has not taken by then is shown as not confirmed
WAITS_TO_CANCEL = 2         # answers in a row without a proposal that let a selection go
# Reasons that end a selection (the card cannot be played as chosen any more). Any other reason (a stale frame, the hand
# hidden for a moment, a tap still on its way) only waits for the next answer.
CANCELS = ("not in hand", "not ready", "elixir ", "target outside the arena", "has no measured layout", "not portrait")


def card_key(name):
    from royale.deck_catalog import variant_key
    key = variant_key(str(name or ""))
    return "thelog" if key == "log" else key


def card_costs():
    from royale.brain import cards_db
    return {card_key(name): value.get("cost") for name, value in cards_db().items() if value.get("cost") is not None}


class CrBotPlayer:
    def __init__(self, dispatch, *, clock=fine_clock.now, costs=None):
        self.dispatch = dispatch            # dispatch((card_x, card_y), (target_x, target_y)) in screen fractions
        self.clock = clock
        self.costs = costs
        self.enabled = False
        self.halted = False                 # 6.9.87 emergency stop (F9): no tap until a new session, whatever enables it
        self.dry_run = False
        self.background = False             # 6.9.96: send on a thread of its own (two ADB touches take ~0.23 s, and the
        self._sending = None                # window stood still for it)
        self.move = None                    # the last play, for the Live picture (qt_ui.live_moves)
        self.marks = deque(maxlen=8)        # (monotonic, card point, target, dry) for the Live picture
        self.moves = deque(maxlen=6)        # every move with its state, for the Live picture: planned (card selected),
        #                                     doing (target tapped), done (the game took it), cancelled, unconfirmed
        self.selected = None                # {card, slot, card_at, at (clock), move, waits} while a card is selected
        self.staged = True                  # select, then deploy on the next answer, when the input can tap one point
        self._taps, self._tapper = queue.Queue(), None
        self.last_play_t = -1e9
        self.last_frame = None
        self.plays = 0
        self.last_reason = ""
        self.input_guard = None
        self.action_sink = None
        self._input_epoch = 0
        self._input_received = None
        self._decision_context = {}
        try:                                # 6.12.0: the ABI action contract watches every move (never gates or taps)
            from royale.abi.move_contract import MoveContract
            self.contract = MoveContract()
        except ImportError:
            self.contract = None

    def reset(self):
        self.cancel_pending("New session")
        self.last_play_t, self.last_frame, self.plays, self.last_reason = -1e9, None, 0, ""
        self.marks.clear()
        self.moves.clear()
        self.move = self.selected = None

    def cancel_pending(self, reason):
        """Invalidate queued input without sending a deselection tap."""
        self._input_epoch += 1
        self.last_reason = reason
        self._let_go(reason, tap=False)

    def _input_reason(self, epoch=None, received=None):
        if self.halted or not self.enabled:
            return "stopped"
        if epoch is not None and epoch != self._input_epoch:
            return "pending input cancelled"
        if received is not None and not 0 <= self.clock() - received <= MAX_FRAME_AGE:
            return "stale queued input"
        return self.input_guard() if self.input_guard else ""

    # ------------------------------------------------------------------ one tap at a time, in order
    def can_stage(self):
        return self.staged and callable(getattr(self.dispatch, "tap", None))

    def _tap(self, point, why, move=None):
        """One tap of a decision, in order with the others; never after Stop or F9."""
        if self.background:
            self._taps.put((point, why, self._input_epoch, self._input_received, move))
            if self._tapper is None or not self._tapper.is_alive():
                self._tapper = threading.Thread(target=self._tapping, daemon=True, name="royale-taps")
                self._tapper.start()
            return True
        return self._one(point, why, self._input_epoch, self._input_received, move)

    def _tapping(self):
        while True:
            try:
                point, why, epoch, received, move = self._taps.get(timeout=5)
            except queue.Empty:
                return
            try:
                self._one(point, why, epoch, received, move)
            finally:
                self._taps.task_done()

    def _one(self, point, why, epoch=None, received=None, move=None):
        try:
            reason = self._input_reason(epoch, received)
            if reason:
                raise RuntimeError(reason)
            self.dispatch.tap(point)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            self.last_reason = f"input failed ({why}): {error}"[:160]
            if move is not None:
                self._state(move, "cancelled", self.last_reason)
            return False
        if move is not None and why == "deploy":
            move["sent"] = time.time()
            self._state(move, "doing")
        return True

    def tapping(self):
        return self._taps.unfinished_tasks > 0

    def _state(self, move, state, why=""):
        for key, value in self._decision_context.items():
            move.setdefault(key, value)
        move.setdefault("action_id", uuid.uuid4().hex)
        move["lifecycle"] = {"planned": "proposed", "doing": "sent", "done": "confirmed",
                             "dry": "proposed", "unconfirmed": "uncertain"}.get(state, state)
        move["state"], move["why"], move["changed"] = state, why, time.time()
        if self.contract is not None:
            self.contract(move, state, why)
        if self.action_sink:
            self.action_sink(dict(move))

    def _let_go(self, why, tap=True):
        """The selected card is let go: tapped again (the game drops the selection), unless input has stopped."""
        chosen, self.selected = self.selected, None
        if chosen is None:
            return None
        self._state(chosen["move"], "cancelled", why)
        if tap and not self.halted and self.enabled:
            self._tap(chosen["card_at"], "let go")
        return f"CANCEL · {chosen['card']} · {why}"

    def _age(self):
        """Deployments the game did not confirm in time are shown as such."""
        now = time.time()
        for move in self.moves:
            if move.get("state") == "doing" and now - move.get("sent", now) > CONFIRM_SECONDS:
                self._state(move, "unconfirmed", "the game did not show the card leaving the hand")

    def observe(self, event, frame=None):
        """The play is confirmed by the game itself: another card is in the slot it was played from."""
        hand = (event.get("battle_evidence") or {}).get("hand") or ()
        if frame is not None and not 0 <= self.clock() - frame[0] <= MAX_FRAME_AGE:
            return
        if event.get("frame") == self.last_frame or len(hand) != 4:
            return
        for move in [m for m in self.moves if m.get("state") in ("doing", "unconfirmed")]:   # never a mere selection
            if move["confirmed"] or time.time() - move.get("sent", move["t"]) > 4:
                continue
            if isinstance(event.get('frame'), int) and isinstance(move.get('frame'), int) and event['frame'] <= move['frame']:
                continue
            item = hand[move["slot"]]
            card = item[0] if isinstance(item, (list, tuple)) and item else None
            if card and card_key(card) != card_key(move["card"]):
                if event.get("device") != move.get("device") or event.get("generation") != move.get("generation"):
                    continue
                move["confirmed"] = time.time()
                move["evidence"] = {"kind": "hand_slot_changed", "frame": event.get("frame"),
                                    "before": move["card"], "after": card}
                self._state(move, "done", "Hand slot changed on a subsequent frame")

    def _send(self, card_at, target, move):
        try:
            reason = self._input_reason(move.get("input_epoch"), move.get("received"))
            if reason:
                raise RuntimeError(reason)
            self.dispatch(card_at, target)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            self.last_reason = f"input failed: {error}"[:160]
            self._state(move, "cancelled", self.last_reason)
            if self.move is move:
                self.move = None
            return False
        move["sent"] = time.time()
        self._state(move, "doing")
        return True

    def check(self, event, frame):
        """event: one worker line; frame: (received monotonic, width, height[, viewport]) of the frame it answered
        (viewport = the game's rectangle in frame pixels), or None.
        -> (card point, target point, card name, geometry) or a str reason why it is not played."""
        if self.halted:
            return "emergency stop"
        if not self.enabled:
            return "playing is off"
        if self.input_guard:
            reason = self.input_guard()
            if reason:
                return reason
        decision = event.get("decision")
        if event.get("outcome") != "proposal" or not isinstance(decision, dict):
            return "no proposal"
        if frame is None:
            return "unknown frame"
        received, width, height = frame[:3]
        viewport = frame[3] if len(frame) > 3 else None
        if event.get("frame") == self.last_frame:
            return "frame already played"
        if not 0 <= self.clock() - received <= MAX_FRAME_AGE:
            return "stale frame"
        if not (type(width) is int and type(height) is int and width < height):
            return f"screen {width}x{height} is not portrait"
        geometry = Geometry(width, height, viewport)
        if not geometry.supported:
            x0, y0, x1, y1 = geometry.viewport
            return f"screen {x1 - x0}x{y1 - y0} has no measured layout (9:16 or 20:9 only)"
        target = proposal_target((decision.get("x"), decision.get("y")), "screen_fraction")
        if target is None or not geometry.in_arena(target):
            return "target outside the arena"
        evidence = event.get("battle_evidence") or {}
        hand = evidence.get("hand") or ()
        if len(hand) != 4:
            return "hand not visible"
        want = card_key(decision.get("card"))
        slots = [i for i, item in enumerate(hand)
                 if isinstance(item, (list, tuple)) and len(item) == 2 and card_key(item[0]) == want]
        if not want or not slots:
            return f"{decision.get('card')} not in hand"
        slot = decision.get("slot") if decision.get("slot") in slots else slots[0]
        if hand[slot][1] is False:
            return f"{decision.get('card')} not ready"
        costs = self.costs if self.costs is not None else card_costs()
        elixir, cost = evidence.get("elixir"), costs.get(want)
        if isinstance(elixir, (int, float)) and cost is not None and elixir + 0.05 < cost:
            return f"elixir {elixir:.1f} < {cost}"
        if self.clock() - self.last_play_t < MIN_GAP:
            return "too soon after the last play"
        if self._sending is not None and self._sending.is_alive() or self.tapping():
            return "the last play is still being sent"
        self._slot = slot
        return geometry.card(slot), target, str(decision.get("card")), geometry

    def offer(self, event, frame):
        """Check one worker event and play it when every rule holds. -> text for the UI or None (not a proposal)."""
        self._input_received = frame[0] if frame else float('-inf')
        self._age()
        self._decision_context = {key: event[key] for key in ("action_id", "session_id", "model", "device", "generation", "frame")
                                  if key in event}
        if self.selected is not None and (self.halted or not self.enabled):
            self._let_go("input stopped", tap=False)      # nothing is tapped after Stop or F9
        elif self.selected is not None and self.clock() - self.selected["at"] > SELECT_SECONDS:
            self._let_go("the model did not follow it up")
        result = self.check(event, frame)
        if isinstance(result, str):
            if self.selected is not None:
                if result == "no proposal":
                    self.selected["waits"] += 1
                    if self.selected["waits"] >= WAITS_TO_CANCEL:
                        return self._let_go("the model chose to wait")
                elif any(word in result for word in CANCELS):
                    return self._let_go(result)
            if result in ("no proposal", "playing is off"):
                return None
            self.last_reason = result
            return f"SKIP · {result}"
        card_at, target, name, geometry = result
        self._input_received = frame[0]
        dry = self.dry_run or not geometry.profile.verified
        if not dry and self.can_stage():
            return self._staged(event, card_at, target, name, geometry)
        move = {"t": time.time(), "card": name, "card_at": card_at, "target": target, "tile": None, "slot": self._slot,
                "dry": dry, "confirmed": None}
        where = f"{name} → ({target[0]:.2f}, {target[1]:.2f}) · card ({card_at[0]:.2f}, {card_at[1]:.2f})"
        if dry:
            self.last_play_t, self.last_frame = self.clock(), event.get("frame")
            self.marks.append((self.clock(), card_at, target, True))
            self._state(move, "dry")
            self.moves.append(move)
            self.move = move
            why = "dry run" if self.dry_run else f"{geometry.profile.name} layout not verified yet"
            return f"DRY · {where} · {why}"
        self.move, self.last_reason = move, ""
        move.update(input_epoch=self._input_epoch, received=self._input_received)
        self._state(move, "planned")
        self.moves.append(move)
        if self.background:
            self._sending = threading.Thread(target=self._send, args=(card_at, target, move), daemon=True,
                                             name="royale-play")
            self._sending.start()
        elif not self._send(card_at, target, move):
            return f"SKIP · {self.last_reason}"
        self.last_play_t, self.last_frame = self.clock(), event.get("frame")
        self.marks.append((self.clock(), card_at, target, False))
        self.plays += 1
        return f"PLAYED · {where} · {geometry.profile.name} · #{self.plays}"

    def _staged(self, event, card_at, target, name, geometry):
        """A proposal that passed every rule, while playing one decision at a time."""
        where = f"{name} → ({target[0]:.2f}, {target[1]:.2f})"
        chosen = self.selected
        if chosen is not None and chosen["slot"] == self._slot and card_key(chosen["card"]) == card_key(name):
            move, self.selected = chosen["move"], None    # the same card again: its newest target is tapped
            move.update(target=target)
            if not self._tap(target, "deploy", move):
                self._state(move, "cancelled", self.last_reason)
                return f"SKIP · {self.last_reason}"
            self.move = move
            self.last_play_t, self.last_frame = self.clock(), event.get("frame")
            self.marks.append((self.clock(), card_at, target, False))
            self.plays += 1
            return f"PLAYED · {where} · {geometry.profile.name} · #{self.plays}"
        switched = ""
        if chosen is not None:                            # another card: tapping it moves the selection there
            self._state(chosen["move"], "cancelled", f"switched to {name}")
            self.selected, switched = None, f" · instead of {chosen['card']}"
        if not self._tap(card_at, "select"):
            return f"SKIP · {self.last_reason}"
        move = {"t": time.time(), "card": name, "card_at": card_at, "target": target, "tile": None, "slot": self._slot,
                "dry": False, "confirmed": None}
        self._state(move, "planned")
        self.moves.append(move)
        self.move = move
        self.selected = {"card": name, "slot": self._slot, "card_at": card_at, "at": self.clock(), "move": move,
                         "waits": 0}
        return f"{'SWITCH' if switched else 'SELECT'} · {where}{switched}"

    def recent_marks(self):
        """[(card point, target, dry)] of the plays of the last MARK_SECONDS, for the Live picture."""
        now = self.clock()
        return [(card, target, dry) for t, card, target, dry in self.marks if now - t <= MARK_SECONDS]


class AdbTaps:
    """Two `input tap`s on one device in one ADB call. Fractions are mapped onto the device's own display size."""

    def __init__(self, adb, serial, run=subprocess.run):
        self.adb, self.serial, self.run = str(adb), str(serial), run
        self.size = None

    def _call(self, *words, timeout=4):
        result = self.run([self.adb, "-s", self.serial, "shell", *words], capture_output=True, text=True,
                          timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout or "adb failed").strip()[:120])
        return result.stdout

    def display_size(self):
        if self.size is None:
            out = self._call("wm", "size")
            sizes = [line.split(":")[-1].strip() for line in out.splitlines() if "size" in line.lower()]
            if not sizes:
                raise RuntimeError(f"could not read the display size of {self.serial}")
            w, h = map(int, sizes[-1].split("x"))          # the override size wins when there is one
            self.size = (min(w, h), max(w, h))
        return self.size

    def open_link(self, url):
        """The game's own copy-deck link (royale.deck_pick.deck_link), as the share button would open it."""
        if '"' in url or not url.startswith(("clashroyale://", "https://link.clashroyale.com/")):
            raise ValueError("only the game's own links are opened")
        self._call(f'am start -a android.intent.action.VIEW -d "{url}"', timeout=10)

    def start_game(self):
        from royale.game import ACT
        self._call("am", "start", "-n", ACT, timeout=10)

    def restart_game(self):
        """6.9.88: close the game and open it again (the session's bounded recovery from a screen it cannot leave)."""
        from royale.game import ACT
        self._call("am", "force-stop", ACT.split("/")[0], timeout=10)
        self._call("am", "start", "-n", ACT, timeout=10)

    def tap(self, point):
        """One tap at a frame fraction (menus: Training Camp, OK)."""
        w, h = self.display_size()
        self._call("input", "tap", str(round(point[0] * (w - 1))), str(round(point[1] * (h - 1))))

    def __call__(self, card_at, target):
        w, h = self.display_size()
        cx, cy = round(card_at[0] * (w - 1)), round(card_at[1] * (h - 1))
        tx, ty = round(target[0] * (w - 1)), round(target[1] * (h - 1))
        self._call("input", "tap", str(cx), str(cy), ";", "input", "tap", str(tx), str(ty))


class IpcTaps:
    """MuMu IPC touch injection -- same interface as AdbTaps, shell operations delegated to ADB."""

    def __init__(self, ipc_client, adb_fallback):
        self._ipc = ipc_client
        self._adb = adb_fallback

    def display_size(self):
        return self._ipc.display_size()

    def open_link(self, url):
        return self._adb.open_link(url)

    def start_game(self):
        return self._adb.start_game()

    def restart_game(self):
        return self._adb.restart_game()

    def tap(self, point):
        from royale.mumu_touch_motion import play_tap
        w, h = self.display_size()
        play_tap(self._ipc, round(point[0] * (w - 1)), round(point[1] * (h - 1)))

    def __call__(self, card_at, target):
        from royale.mumu_touch_motion import play_tap
        w, h = self.display_size()
        play_tap(self._ipc, round(card_at[0] * (w - 1)), round(card_at[1] * (h - 1)))
        play_tap(self._ipc, round(target[0] * (w - 1)), round(target[1] * (h - 1)))


class PcTaps:
    """Official PC (Google Play Games) touch via Win32 mouse input from pc_window.PCDevice."""

    def __init__(self, pc_device):
        self._dev = pc_device

    def display_size(self):
        return self._dev.display_size()

    def open_link(self, url):
        return self._dev.open_link(url)

    def start_game(self):
        return self._dev.start_game()

    def restart_game(self):
        return self._dev.restart_game()

    def tap(self, point):
        w, h = self.display_size()
        self._dev.tap((point[0] * w, point[1] * h))

    def __call__(self, card_at, target):
        w, h = self.display_size()
        self._dev.tap((card_at[0] * w, card_at[1] * h))
        self._dev.tap((target[0] * w, target[1] * h))


EMULATORS = ("mumu", "ldplayer", "bluestacks")


def emulator_device(app, account):
    """(adb, address, identity) of the emulator copy linked to the account - MuMu, LDPlayer or BlueStacks alike
    (gui_server.emu_setup knows each one's console, copies, adb and address). Raises with what is missing."""
    from gui_server.emu_setup import account_copy, adb_exe, address
    profile, console, copy = account_copy(app, account, royale=True)
    emulator = profile.get("emulator")
    if emulator not in EMULATORS:
        raise RuntimeError(f"no supported emulator selected ({emulator})")
    if copy is None:
        raise RuntimeError(f"link this account to its {emulator} copy in Setup")
    adb, serial = adb_exe(profile, console), address(profile, copy)
    if not adb or not serial:
        raise RuntimeError(f"{emulator} copy {copy['index']}: ADB address not found (start it first)")
    return adb, serial, (emulator, str(console), str(copy["index"]))


def device_input(transport, *, manager=None, index=None, serial="", app=None, account=None):
    """The ADB input for the Live feed's own device (the MuMu copy linked to the account, or the selected phone)."""
    if transport == "mumu":
        from mumu_runtime import MuMuRuntime, adb_address
        runtime = MuMuRuntime(manager)
        address = adb_address(runtime.info(index))
        if not runtime.adb or not address:
            raise RuntimeError(f"MuMu copy {index} has no ADB address: start it first")
        adb_taps = AdbTaps(runtime.adb, address)
        try:
            from royale.mumu_ipc_client import MuMuIpcClient
            ipc = MuMuIpcClient.try_connect(runtime.manager.parent, index)
            if ipc is not None:
                return IpcTaps(ipc, adb_taps)
        except Exception:
            pass
        return adb_taps
    if transport in EMULATORS and app is not None:
        adb, address, _identity = emulator_device(app, account)
        return AdbTaps(adb, address)
    if transport in ("usb", "wifi"):
        from royale.android_phone import adb_executable, selected_phone
        adb = adb_executable()
        chosen, _devices = selected_phone(adb, transport, serial)
        return AdbTaps(adb, chosen)
    if transport == "pc":
        from royale import memory_runtime
        PCDevice = memory_runtime.module("pc_window").PCDevice
        dev = PCDevice()
        return PcTaps(dev)
    raise RuntimeError(f"no input for the live source {transport}")

