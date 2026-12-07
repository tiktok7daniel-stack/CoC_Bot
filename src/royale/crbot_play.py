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
DRY RUN (6.9.61): with dry_run on, or on a profile not yet verified on a real device (20:9 until the user's REDMAGIC
screenshots confirm it), the play is computed, checked and drawn on the Live picture but NOT sent.
"""
from collections import deque
import subprocess, threading, time

from royale.observation_contract import proposal_target
from royale.screen_geometry import Geometry

MAX_FRAME_AGE = 0.65        # s between the frame the model saw and the tap (as royale.execution_preview)
MIN_GAP = 0.8               # s between two plays
MARK_SECONDS = 1.5          # how long a play / dry-run play stays drawn on the Live picture


def card_key(name):
    from royale.deck_catalog import variant_key
    key = variant_key(str(name or ""))
    return "thelog" if key == "log" else key


def card_costs():
    from royale.brain import cards_db
    return {card_key(name): value.get("cost") for name, value in cards_db().items() if value.get("cost") is not None}


class CrBotPlayer:
    def __init__(self, dispatch, *, clock=time.monotonic, costs=None):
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
        self.last_play_t = -1e9
        self.last_frame = None
        self.plays = 0
        self.last_reason = ""

    def reset(self):
        self.last_play_t, self.last_frame, self.plays, self.last_reason = -1e9, None, 0, ""
        self.marks.clear()
        self.move = None

    def observe(self, event):
        """The play is confirmed by the game itself: another card is in the slot it was played from."""
        move = self.move
        if not move or move["dry"] or move["confirmed"] or time.time() - move["t"] > 4:
            return
        hand = (event.get("battle_evidence") or {}).get("hand") or ()
        if event.get("frame") == self.last_frame or len(hand) != 4:
            return
        item = hand[move["slot"]]
        card = item[0] if isinstance(item, (list, tuple)) and item else None
        if card and card_key(card) != card_key(move["card"]):
            move["confirmed"] = time.time()

    def _send(self, card_at, target, move):
        try:
            if self.halted or self.background and not self.enabled:
                raise RuntimeError("stopped")
            self.dispatch(card_at, target)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            self.last_reason = f"input failed: {error}"[:160]
            if self.move is move:
                self.move = None
            return False
        return True

    def check(self, event, frame):
        """event: one worker line; frame: (received monotonic, width, height[, viewport]) of the frame it answered
        (viewport = the game's rectangle in frame pixels), or None.
        -> (card point, target point, card name, geometry) or a str reason why it is not played."""
        if self.halted:
            return "emergency stop"
        if not self.enabled:
            return "playing is off"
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
        if self._sending is not None and self._sending.is_alive():
            return "the last play is still being sent"
        self._slot = slot
        return geometry.card(slot), target, str(decision.get("card")), geometry

    def offer(self, event, frame):
        """Check one worker event and play it when every rule holds. -> text for the UI or None (not a proposal)."""
        result = self.check(event, frame)
        if isinstance(result, str):
            if result in ("no proposal", "playing is off"):
                return None
            self.last_reason = result
            return f"SKIP · {result}"
        card_at, target, name, geometry = result
        dry = self.dry_run or not geometry.profile.verified
        move = {"t": time.time(), "card": name, "card_at": card_at, "target": target, "tile": None, "slot": self._slot,
                "dry": dry, "confirmed": None}
        where = f"{name} → ({target[0]:.2f}, {target[1]:.2f}) · card ({card_at[0]:.2f}, {card_at[1]:.2f})"
        if dry:
            self.last_play_t, self.last_frame = self.clock(), event.get("frame")
            self.marks.append((self.clock(), card_at, target, True))
            self.move = move
            why = "dry run" if self.dry_run else f"{geometry.profile.name} layout not verified yet"
            return f"DRY · {where} · {why}"
        self.move, self.last_reason = move, ""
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
        return AdbTaps(runtime.adb, address)
    if transport in EMULATORS and app is not None:
        adb, address, _identity = emulator_device(app, account)
        return AdbTaps(adb, address)
    if transport in ("usb", "wifi"):
        from royale.android_phone import adb_executable, selected_phone
        adb = adb_executable()
        chosen, _devices = selected_phone(adb, transport, serial)
        return AdbTaps(adb, chosen)
    raise RuntimeError(f"no input for the live source {transport}")
