"""
CR-Bot plays the match: turn its Live proposals into real card plays on the linked MuMu copy / Android phone.

Until 6.9.60 CR-Bot only proposed moves ("control_disabled"). This is the gate between a proposal and a tap. A play is
sent only when ALL of these hold, otherwise it is skipped with a reason shown in the AI Models card:
  - the user switched "CR-Bot plays" on (off by default) and the session is the Live frame feed of the linked device
  - the event is a proposal for the frame the app sent, and that frame is at most MAX_FRAME_AGE old now
  - the frame is a 9:16 portrait picture (the hand-card layout the farmer knows: royale.eyes.card_xy)
  - the target is a screen fraction inside the arena (never the hand row, the top bar or outside the picture)
  - the proposed card is one of the 4 visible hand cards, marked ready, and the elixir read covers its cost
  - at least MIN_GAP seconds since the last play, and never twice for the same frame
Input goes through ADB on the exact device the frames come from (`input tap` card, then `input tap` target).
"""
import subprocess, time

from royale.observation_contract import proposal_target

MAX_FRAME_AGE = 0.65        # s between the frame the model saw and the tap (as royale.execution_preview)
MIN_GAP = 0.8               # s between two plays
ARENA_Y = (0.06, 0.80)      # screen fractions: below the top bar, above the hand row (card_xy row is ~0.89)
PORTRAIT = 9 / 16


def card_key(name):
    from royale.deck_catalog import variant_key
    key = variant_key(str(name or ""))
    return "thelog" if key == "log" else key


def card_costs():
    from royale.brain import cards_db
    return {card_key(name): value.get("cost") for name, value in cards_db().items() if value.get("cost") is not None}


def hand_point(slot):
    from royale.eyes import card_xy
    return card_xy(slot)


class CrBotPlayer:
    def __init__(self, dispatch, *, clock=time.monotonic, costs=None):
        self.dispatch = dispatch            # dispatch((card_x, card_y), (target_x, target_y)) in screen fractions
        self.clock = clock
        self.costs = costs
        self.enabled = False
        self.last_play_t = -1e9
        self.last_frame = None
        self.plays = 0
        self.last_reason = ""

    def reset(self):
        self.last_play_t, self.last_frame, self.plays, self.last_reason = -1e9, None, 0, ""

    def check(self, event, frame):
        """event: one worker line; frame: (received monotonic, width, height) of the frame it answered, or None.
        -> (card point, target point, card name) or a str reason why it is not played."""
        if not self.enabled:
            return "playing is off"
        decision = event.get("decision")
        if event.get("outcome") != "proposal" or not isinstance(decision, dict):
            return "no proposal"
        if frame is None:
            return "unknown frame"
        received, width, height = frame
        if event.get("frame") == self.last_frame:
            return "frame already played"
        if not 0 <= self.clock() - received <= MAX_FRAME_AGE:
            return "stale frame"
        if not (type(width) is int and type(height) is int and width < height
                and abs(width / height - PORTRAIT) <= 0.03):
            return f"screen {width}x{height} is not 9:16"
        target = proposal_target((decision.get("x"), decision.get("y")), "screen_fraction")
        if target is None or not ARENA_Y[0] <= target[1] <= ARENA_Y[1]:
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
        return hand_point(slot), target, str(decision.get("card"))

    def offer(self, event, frame):
        """Check one worker event and play it when every rule holds. -> text for the UI or None (not a proposal)."""
        result = self.check(event, frame)
        if isinstance(result, str):
            if result in ("no proposal", "playing is off"):
                return None
            self.last_reason = result
            return f"SKIP · {result}"
        card_at, target, name = result
        try:
            self.dispatch(card_at, target)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            self.last_reason = f"input failed: {error}"[:160]
            return f"SKIP · {self.last_reason}"
        self.last_play_t, self.last_frame = self.clock(), event.get("frame")
        self.plays += 1
        self.last_reason = ""
        return f"PLAYED · {name} → ({target[0]:.2f}, {target[1]:.2f}) · #{self.plays}"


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

    def __call__(self, card_at, target):
        w, h = self.display_size()
        cx, cy = round(card_at[0] * (w - 1)), round(card_at[1] * (h - 1))
        tx, ty = round(target[0] * (w - 1)), round(target[1] * (h - 1))
        self._call("input", "tap", str(cx), str(cy), ";", "input", "tap", str(tx), str(ty))


def device_input(transport, *, manager=None, index=None, serial=""):
    """The ADB input for the Live feed's own device (the MuMu copy linked to the account, or the selected phone)."""
    if transport == "mumu":
        from mumu_runtime import MuMuRuntime, adb_address
        runtime = MuMuRuntime(manager)
        address = adb_address(runtime.info(index))
        if not runtime.adb or not address:
            raise RuntimeError(f"MuMu copy {index} has no ADB address: start it first")
        return AdbTaps(runtime.adb, address)
    if transport in ("usb", "wifi"):
        from royale.android_phone import adb_executable, selected_phone
        adb = adb_executable()
        chosen, _devices = selected_phone(adb, transport, serial)
        return AdbTaps(adb, chosen)
    raise RuntimeError(f"no input for the live source {transport}")
