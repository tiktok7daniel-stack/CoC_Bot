"""Run the selected Native model in the official USB Training Camp only."""
from collections import deque
from datetime import datetime
from logging import getLogger
from pathlib import Path
from subprocess import SubprocessError
from threading import Event, Lock
from time import monotonic, time

from royale import game
from royale.android_phone import adb_executable, adb_output
from royale.deck_catalog import display_cards, variant_key
from royale.execution_preview import PhoneBattleInput, phone_display_point
from royale.observation_contract import proposal_target
from royale.training_deck import verify_training_deck

MIN_PLACEMENT_BUDGET = .16


def admitted_play(event, deck, costs):
    return inspect_play(event, deck, costs)[0]


def inspect_play(event, deck, costs):
    if event.get("outcome") != "proposal" or event.get("native_battle") is not True:
        return None, event.get("wait_reason") or event.get("outcome", "unknown")
    observation = event.get("battle_evidence") or {}
    decision = event.get("decision") or {}
    hand, elixir, slot = observation.get("hand"), observation.get("elixir"), decision.get("slot")
    if not isinstance(hand, list) or len(hand) != 4 or type(slot) is not int or not 0 <= slot < 4:
        return None, "incomplete hand or invalid slot"
    if any(not isinstance(item, list) or len(item) != 2 or not isinstance(item[0], str)
           or type(item[1]) is not bool for item in hand):
        return None, "incomplete hand"
    hand_names = {variant_key(item[0]) for item in hand}
    name = variant_key(decision.get("card"))
    if len(hand_names) != 4 or not hand_names <= deck:
        return None, "duplicate or incompatible cards"
    if variant_key(hand[slot][0]) != name or not hand[slot][1]:
        return None, "proposed card unavailable"
    if type(elixir) not in (int, float) or not costs.get(name, 11) <= elixir <= 10:
        return None, "insufficient or unverified elixir"
    target = proposal_target((decision.get("x"), decision.get("y")), "screen_fraction")
    if target is None or not (.02 <= target[0] <= .98 and .035 <= target[1] <= .84):
        return None, "invalid target geometry"
    # Until tower and bridge legality is observed, troop/building input is
    # confined to our side. Spells retain their separate placement contract.
    if name != "fireball" and not .46 <= target[1] <= .71:
        return None, "troop or building outside the supported side"
    return (slot, target), ""


class NativeTraining:
    def __init__(self, video, info, cards, bank, limit):
        self.video, self.info, self.cards, self.bank = video, info, tuple(cards), bank
        self.limit = limit
        self.cancel = Event()
        self.lock = Lock()
        self.events = deque(maxlen=1)
        self.status = "Waiting for Native Brain and Live"
        self.model_ready = False
        self.result = None
        self.move = None                              # the last play, for the Live picture (qt_ui.live_moves)
        # 6.9.64: an emulator copy brings its own ADB and the identity its Live stream carries; a USB phone is
        # identified by its serial as before
        self.adb = info.get("adb") or adb_executable()
        self.target = info["serial"]
        self.identity = info.get("identity") or self.target
        self.device = "USB" if self.identity == self.target else str(self.identity[0])
        self.deck = {variant_key(card) for card in self.cards}
        self.costs = {variant_key(card): cost for card, _, _, _, cost in display_cards(self.cards)
                      if type(cost) in (int, float)}
        self.input = PhoneBattleInput(self.target, self._play, self._geometry)

    def _record(self, message):
        path = Path.home() / ".CoC_Bot" / "native-training.log"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as log:
                log.write(f"{datetime.now().astimezone().isoformat(timespec='seconds')} {message}\n")
        except OSError:
            getLogger(__name__).warning("Could not write the local Native Training Camp log")

    def accept(self, event, captured):
        if event.get("native_ready") is True:
            self.model_ready = True
        if type(captured) in (float, int) and not self.cancel.is_set():
            with self.lock:
                self.events.append((event, captured))

    def _next(self):
        with self.lock:
            return self.events.pop() if self.events else (None, None)

    def _sample(self):
        sample = self.video.latest_array()
        if self.cancel.is_set() or sample is None or self.video.source_identity != self.identity:
            raise ConnectionError(f"The selected {self.device} Live source is unavailable")
        return sample

    def _geometry(self):
        _, frame, captured = self._sample()
        return self.target, (frame.shape[1], frame.shape[0]), self.info["size"], captured

    def _tap_pixels(self, points, *, deadline=None):
        focus = adb_output(self.adb, "-s", self.target, "shell", "dumpsys", "window")
        if not any("mCurrentFocus=" in line and f" {game.PKG}/" in line for line in focus.splitlines()):
            raise RuntimeError(f"Official Clash Royale is not in the foreground on the selected {self.device} device")
        for index, (x, y) in enumerate(points):
            self._sample()
            if self.cancel.is_set():
                raise ConnectionError("The Training Camp session was stopped")
            margin = MIN_PLACEMENT_BUDGET if index == 0 and len(points) > 1 else 0.
            if deadline is not None and monotonic() + margin > deadline:
                if index:
                    raise RuntimeError("Native placement expired after the card tap; session stopped")
                raise TimeoutError("Native proposal expired before any tap")
            adb_output(self.adb, "-s", self.target, "shell", "input", "tap", str(x), str(y))

    def _tap(self, x, y):
        _, frame, display, _ = self._geometry()
        point = phone_display_point((x, y), frame, display)
        if point is None:
            raise ValueError(f"{self.device} gameplay coordinates do not match the live viewport")
        self._tap_pixels((point,))

    def _play(self, target, card, placement):
        if target != self.target:
            raise ValueError("The Native Brain input target changed")
        self._tap_pixels((card, placement), deadline=self.play_deadline)

    def _frame(self):
        return self._sample()[1]

    def _verify_deck(self):
        from royale.account import TAB_Y, TABS

        def is_deck(fr):
            return any(game._training_label(game._training_ocr_frame(fr, w), (.10, .061, .43, .106)) == "decks"
                       for w in (353, 480))

        for _ in range(8):
            fr = self._frame()
            if is_deck(fr):
                break
            if game.training_lobby(fr, game.words(fr)):
                self._tap(TABS["cards"], TAB_Y)
                break
            result = game.training_result(fr)
            if result:
                self._tap(*result[1])
            else:
                # The lobby can reopen with the public profile covering it.
                # Require both profile-specific stats before closing it.
                small = game._training_ocr_frame(fr, 353)
                won = game._training_label(small, (.16, .61, .45, .636), dark_on_light=True)
                streak = game._training_label(small, (.58, .609, .95, .636), dark_on_light=True)
                if won == "battles won" and streak.strip(" .") == "current streak":
                    self._tap(.92, .18)
                elif game.training_confirmation(fr):
                    # A retry starts with fresh deck evidence. Cancel the
                    # positively identified old prompt before inspecting it.
                    self._tap(.315, .562)
            if self.cancel.wait(.75): return
        else:
            raise RuntimeError("Could not identify the Clash Royale lobby or active Decks page")

        for _ in range(6):
            fr = self._frame()
            if is_deck(fr):
                break
            if self.cancel.wait(.5): return
        else:
            raise RuntimeError("Could not identify the active in-game Decks page")
        seen = verify_training_deck(fr, self.cards, self.bank)
        self._record("Verified active deck art identities: " + ", ".join(seen))
        # Selected Decks tab widens; the Battle tab sits to its right.
        self._tap(.59, TAB_Y)
        for _ in range(6):
            if self.cancel.wait(.7):
                return
            fr = self._frame()
            if game.training_lobby(fr, game.words(fr)):
                self._record("Verified lobby after leaving Decks")
                return
        raise RuntimeError("Could not return from the verified Decks page to the Clash Royale lobby")

    def _match(self):
        def click(x, y):
            self._tap(x, y)
            self._record(f"Training Camp navigation at ({x:.3f}, {y:.3f})")

        if not game.enter_training_camp(getLogger(__name__), capture=self._frame, click=click, wait=self.cancel.wait):
            raise RuntimeError("Training Camp confirmation was not verified")
        self._record("Training Camp confirmation accepted")
        self._next()
        self.status = "Training Camp confirmed · waiting for battle"
        started = False
        deadline = monotonic() + 40
        next_result = next_play = 0.
        played_hand = None
        rejected = {}
        last_report = monotonic()
        while not self.cancel.wait(.035):
            event, captured = self._next()
            now = monotonic()
            if now > deadline:
                raise TimeoutError("The Training Camp battle or result could not be verified")
            if now - last_report >= 10:
                if rejected:
                    self._record("Decision diagnostics: " + ", ".join(f"{key}={count}" for key, count in rejected.items()))
                    rejected.clear()
                last_report = now
            if event is None:
                continue
            if not 0 <= now - captured <= .55:
                rejected["stale"] = rejected.get("stale", 0) + 1
                continue
            if event.get("native_battle") is True:
                if not started:
                    started = True
                    deadline = now + 420
                    self.status = "Native Brain · playing Training Camp"
                decision, reason = inspect_play(event, self.deck, self.costs)
                hand = (event.get("battle_evidence") or {}).get("hand") or []
                if played_hand is not None and len(hand) == 4:
                    observed = hand[played_hand[0]]
                    if (isinstance(observed, list) and len(observed) == 2
                            and observed[0] != played_hand[1] and variant_key(observed[0]) in self.deck):
                        self.status = f"Native Brain · hand cycled after {played_hand[1]}"
                        self._record(f"Native Brain hand cycled: slot {played_hand[0]} {played_hand[1]} → {observed[0]}")
                        played_hand = None
                        if self.move:
                            self.move["confirmed"] = time()
                if decision is None:
                    if event.get("outcome") == "proposal":
                        reason = f"rejected: {reason}"
                    rejected[reason] = rejected.get(reason, 0) + 1
                    if played_hand is None:
                        self.status = f"Native Brain · {reason.replace('_', ' ')}"
                elif played_hand is not None:
                    self.status = f"Native Brain · awaiting hand change after {played_hand[1]}"
                if decision is not None and played_hand is None and now >= next_play:
                    slot, target = decision
                    self.play_deadline = captured + .65
                    self.move = {"t": time(), "card": hand[slot][0], "slot": slot, "target": target, "tile": None,
                                 "card_at": ((.311, .498, .687, .875)[slot], .910), "dry": False, "confirmed": None}
                    try:
                        game.perform_battle_play(((.311, .498, .687, .875)[slot], .910), target,
                                                 input_backend=self.input)
                    except TimeoutError:
                        # The transport distinguishes a rejected proposal from a partial play.
                        # Let a fresh observation propose a new action.
                        self.move = None
                        rejected["expired before input"] = rejected.get("expired before input", 0) + 1
                        continue
                    played_hand = (slot, hand[slot][0])
                    next_play = monotonic() + .6
                    self.status = f"Native Brain · input sent for {hand[slot][0]} · waiting for hand change"
                    self._record(f"Native Brain input sent, frame {event['frame']}: slot {slot} {hand[slot][0]} at {event['decision']['tile']}")
            elif started and event.get("outcome") == "outside_battle" and now >= next_result:
                next_result = now + .7
                result = game.training_result(self._frame())
                if result:
                    self._tap(*result[1])
                    return result[0]
        return None

    def run(self):
        try:
            deadline = monotonic() + 45
            while not (self.model_ready and self.video.is_fresh() and self.video.source_identity == self.identity):
                if self.cancel.wait(.05): return
                if monotonic() >= deadline:
                    raise TimeoutError(f"Native Brain or {self.device} Live did not become ready")
            battles = 0
            self._record(f"Native Brain session started on {self.device} · template bank {self.bank.name}")
            while not self.cancel.is_set() and (not self.limit or battles < self.limit):
                self.status = "Verifying the eight active cards and forms"
                self._verify_deck()
                if self.cancel.is_set(): return
                result = self._match()
                if result is None: return
                battles += 1
                self.result = f"Training Camp · {result} · {battles} completed"
                self.status = self.result
                self._record(self.result)
                if self.cancel.wait(2): return
        except (OSError, RuntimeError, ValueError, SubprocessError) as error:
            if not self.cancel.is_set():
                self.result = str(error)
                self._record(f"Session stopped: {error}")
        finally:
            self._record("Native Brain session ended")
