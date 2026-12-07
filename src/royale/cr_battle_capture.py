"""Clash Farmer's conservative additions to the CR-Bot screen adapter."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from contextlib import nullcontext
import json
import re
from pathlib import Path
import sys
import time

import cv2

# The external interpreter is selected by the model manager.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clashai import battle, neural as neural_module, neural_telemetry
from clashai.neural import CrBotPolicy, HogRecognition, NeuralAnalysis, ReviewedTelemetry, TOWER_LABELS
from clashai.neural_telemetry import TOWERS, TOWER_TEXT_ROIS, AutomaticTelemetry, MAX_HISTORY_GAP, ObservedCountdown, _fixed_timer_text, _ocr_white_text
from royale.crbot_contract import MEMORY_GAP_S, ElixirGuard, LastSeen, known_unit
from royale.perception.unit_health import PAINT_PIXELS, bar_paint, enemy_fill, full_health, seat, seated, seated_bars, unmarked
from royale.perception.towers import SUPPORT, FallenTowers
from royale.perception.hand import REFERENCES, GreyedHand, NextPreview
from royale.health import bar_fraction
from royale.perception.clocks import guard_clock_claims
from royale.perception.history import PlayAges, SwarmCount, withdraw_plays
from royale.perception.card_forms import CardForms
from royale.perception.card_recognition import CardReader
from royale.perception.identity import SpawnIdentity
from royale.perception.king_hp import KingHealth, read_king_hp
from royale.perception.board_space import CrBotBoard, PhoneLayout, phone_layout_tracker
from royale.perception.teams import TeamMarks, marker_colour
from royale.perception import elixir as shared_elixir, timer as shared_timer
from scripts.analyze_readonly import Analysis, Detector, KataHud, live_frames, offline_frames, usb_devices, verify_models


_released_timer = neural_telemetry._visible_timer
_released_observation = neural_module.visual_observation
_released_bar = neural_telemetry._verified_bar_elixir


def visible_elixir(img):
    """Own elixir from the meter's fill edge, kept inside the visible digit (royale.perception.elixir)."""
    return shared_elixir.reconcile(shared_elixir.fill_level(img), shared_elixir.read_digit(img))


def visible_timer(frame):
    return shared_timer.visible_timer(frame, _released_timer)


def corroborate_timer(img, executable):
    fixed = _fixed_timer_text(img, executable)
    if fixed is not None:
        return fixed

    from cr_bot.vision.timer import _locate_timer

    located = _locate_timer(cv2.resize(img, (1080, 2400), interpolation=cv2.INTER_LINEAR))
    if located["frame_bbox"] is None:
        return None
    enlarged = cv2.resize(located["timer_frame"], None, fx=2, fy=2)
    text = _ocr_white_text(enlarged, executable, "7")
    return text if re.fullmatch(r"[0-3]:[0-5][0-9]", text) else None


class ReviewedScreenCountdown(ObservedCountdown):
    """Use a localized independent OCR read to break competing visible readings."""

    def __init__(self):
        super().__init__()
        self.sample = None
        self.corroborated = None

    def choose(self, readings, elapsed):
        readings = tuple(readings)
        if self.sample is None or len(readings) < 2 or not all(120 < value <= 300 for value in readings):
            return super().choose(readings, elapsed)
        possible = [value for value in readings if self._matches_origin(value, elapsed)
                    and (self.anchor is None or elapsed - self.anchor[1] > MAX_HISTORY_GAP
                         or self._consistent(self.anchor, value, elapsed))]
        if len(possible) == 1:
            return super().choose(readings, elapsed)
        from cr_bot.vision.timer import parse_time_left_s, total_remaining_seconds

        img, executable = self.sample
        corroboration = corroborate_timer(img, executable)
        if corroboration is not None:
            seconds = int(parse_time_left_s(corroboration))
            candidate = total_remaining_seconds(seconds, False)
            if candidate in readings:
                self.corroborated = corroboration
                if candidate not in possible:
                    # Only before opening is confirmed, restart a disproven provisional clock.
                    self.anchor = self.pending = self.origin = self.last_change = None
                return super().choose((candidate,), elapsed)
        return super().choose(readings, elapsed)


class LevelHud(KataHud):
    """KataCR HUD worker that also reports troop level badges (royale.perception.katacr_levels)."""

    def __init__(self, runtime, device="cuda:0"):
        super().__init__(runtime, device)
        root = str(Path(sys.modules[KataHud.__module__].__file__).resolve().parents[1])
        self.command[2:3] = [str(Path(__file__).parent / "perception" / "katacr_levels.py"), root]


ART_AGREEMENT = 0.70
KING_SETTLE_S = 1.5         # s a King activation without a detected King HP bar must hold (a deploy clock lasts ~1 s)


# 6.9.87: the first clear battle frame may already be past 3:00. On LDPlayer (720x1280) Training Camp the VS banner
# covers the arena until the clock reads 2:57 (recording 2026-12-06: banner at 68.57 s, 2:57 at 68.61 s). A play made in
# those seconds is still on screen (a troop walks for seconds, a building stays, a clock marks a deploy), so an empty
# arena at 2:56 or later with a steady clock is the opening; later than that, a fast spell could have come and gone.
OPENING_LATEST_S = 176
LATE_STEADY_S = 1.0


def unit_kind(name):
    """CR-Bot's card kind of a detected unit: troop, building, spell or None (no card)."""
    from cr_bot.domain.card_metadata import CARD_METADATA
    from clashai.neural import UNIT_ALIASES

    name = {"the-log": "log"}.get(name, name)
    return (CARD_METADATA.get(UNIT_ALIASES.get(name, name)) or {}).get("kind")


def arena_units(units, shape):
    """6.9.86: the units the policy can be given -> (kept, [[name, track, why]]). CR-Bot's policy never saw a spell as
    a unit (its simulator leaves spells out of the units it shows: simulator/soa.py), so a detected Arrows or Log is
    left out instead of asking it for a health bar; a detection whose feet are over a tile beyond the arena is screen
    furniture (a sign beside the timer read as a Heal Spirit for 51 s of one recording)."""
    from clashai.tiles import PHONE

    h, w = shape[:2]
    board = CrBotBoard(w, h)
    kept, excluded = [], []
    for unit in units:
        x1, y1, x2, y2 = board.policy_box(unit.box)
        column = ((x1 + x2) / 2 / w - PHONE.x0) / PHONE.tw
        row = (y2 / h - PHONE.y0) / PHONE.th
        if unit_kind(unit.name) == "spell":
            excluded.append([unit.name, unit.track_id, "spell"])
        elif not (-1 <= column <= 19 and -1 <= row <= 33):
            excluded.append([unit.name, unit.track_id, "off_arena"])
        else:
            kept.append(unit)
    return kept, excluded


def opening_activity(units):
    """6.9.87: the detections that say a card may already have been played before the opening is confirmed. Left out:
    towers; spells (the same rule as arena_units: on LDPlayer Training Camp the left bridge read as The Log at 0.45);
    and anything whose middle sits on a tower (the enemy king's gate read as Tesla Evolution and Dark Prince on an
    empty arena, recording 2026-12-06 69-70 s): no card can be placed on a tower and a troop needs seconds to walk
    onto one, while the opening is decided within 4 s of 3:00."""
    towers = [item for item in units if item.name in TOWER_LABELS]
    return [item for item in units if not item.coasted and item.name not in TOWER_LABELS
            and unit_kind(item.name) != "spell" and not on_tower(item, towers)]


def on_tower(item, towers):
    """The towers (detections) the middle of item is on. A tower's detected box stops short of its picture (the
    King's gate is below it), so each is grown by a quarter of its height."""
    x, y = (item.box[0] + item.box[2]) / 2, (item.box[1] + item.box[3]) / 2
    found = []
    for tower in towers:
        x1, y1, x2, y2 = tower.box
        grow = (y2 - y1) / 4
        if x1 - grow <= x <= x2 + grow and y1 - grow <= y <= y2 + grow:
            found.append(tower)
    return found


class TowerFurniture:
    """6.9.87: a detection that stays still on a tower of its own side is part of the tower's picture, not a unit:
    the enemy King's gate read as Dark Prince (conf ~0.4) for 22 s of an empty-handed Training Camp opening
    (recording 2026-12-06 69.6-92 s) and the policy rejected every frame for its missing health. No card is placed on
    a tower and a troop keeps walking, so one that has not moved for STILL_S on its own tower, with no opponent there
    to fight, is left out of the policy's units; it is reported, and anything that moves is a unit again."""
    STILL_S = 2.0
    STILL_PX = 8.0

    def __init__(self):
        self.first = {}                   # track -> (elapsed, middle) when it was first seen there

    def split(self, units, all_units, elapsed):
        towers = [item for item in all_units if item.name in TOWER_LABELS]
        others = [item for item in all_units if not item.coasted and item.name not in TOWER_LABELS]
        kept, furniture, seen = [], [], set()
        for unit in units:
            middle = ((unit.box[0] + unit.box[2]) / 2, (unit.box[1] + unit.box[3]) / 2)
            own = [tower for tower in on_tower(unit, towers) if tower.enemy == unit.enemy]
            contested = any(other.enemy != unit.enemy and on_tower(other, own) for other in others)
            if not own or contested:
                kept.append(unit)
                continue
            seen.add(unit.track_id)
            since, start = self.first.setdefault(unit.track_id, (elapsed, middle))
            if abs(middle[0] - start[0]) > self.STILL_PX or abs(middle[1] - start[1]) > self.STILL_PX:
                self.first[unit.track_id] = (elapsed, middle)
                kept.append(unit)
            elif elapsed - since >= self.STILL_S:
                furniture.append(unit)
            else:
                kept.append(unit)
        for track in set(self.first) - seen:
            del self.first[track]
        return kept, furniture


class FarmerRecognition(HogRecognition):
    """CR-Bot's released classifiers, plus the greyed cards they cannot read (royale.perception.hand)."""

    def __init__(self):
        super().__init__()
        self.greyed = GreyedHand()
        self.preview = NextPreview()
        self.forms = CardForms()
        self.cards = CardReader(self.forms)
        self._reading_frame = self.reading = None
        self._form_frame, self._form_slot = None, 0

    def read(self, img):
        from cr_bot.domain.rois import ROIS

        tiles = [self._scaled(img, ROIS[f"hand_card_slot_{i}"]) for i in range(1, 5)]
        # HogRecognition.read checks the form of hand slots 1-4 in order.
        self._form_frame, self._form_slot = img, 1
        try:
            slots = super().read(img)
        finally:
            self._form_frame = None
        return self._card_reader(img, self._art_agreed(img, self.greyed.read(tiles, slots)))

    def card_reading(self, img):
        """The shared card reader's reading of this frame (royale.perception.card_recognition), once per frame."""
        from clashai.neural import DECK

        if img is not self._reading_frame:
            self.reading, self._reading_frame = self.cards.read(img, DECK), img
        return self.reading

    def _card_reader(self, img, slots):
        """6.9.88: the shared card reader fills the hand slots CR-Bot's classifier left unread (measured on the
        labelled LDPlayer frames: the gold-framed Log, Hog Rider and the Ice Golem, 44 of 283 cards, 0 wrong) and
        overrules nothing by itself: where both read a card and disagree the slot is not read at all. An evolved
        form stays unsupported (CR-Bot's policy knows base forms only)."""
        reading = self.card_reading(img)
        if not reading.present:
            return slots
        out = list(slots)
        for i, (slot, card) in enumerate(zip(slots, reading.slots)):
            if not card.read:
                continue
            if card.form == "evolved":
                if slot.card is not None:
                    out[i] = replace(slot, card=None, status="unsupported_form")
            elif slot.card is None and slot.status == "unknown_card":
                out[i] = replace(slot, card=card.card, status="recognized_card_reader")
            elif slot.card is not None and slot.card != card.card:
                out[i] = replace(slot, card=None, status="card_reader_conflict")
        return out

    def _art_agreed(self, img, slots):
        """6.9.85: a deck card our classifier names below its 0.95 bar (at least ART_AGREEMENT) is read when its art
        is closest to that same card too (royale.perception.card_forms; deck cards, their evolved arts and the empty
        slot compared). Recorded Hog 2.6 match: 34 such slots (17 Ice Golem at 0.79-0.85, 17 raised or greyed cards);
        the 17 others all right by eye, the Ice Golem on 8 sampled frames; the 2 in that score range where the two
        disagreed stay unread, as do empty slots (our classifier below 0.3 there)."""
        from clashai.neural import DECK

        out = list(slots)
        for i, slot in enumerate(slots):
            if slot.status != "unknown_card" or not slot.candidates:
                continue
            name, score = slot.candidates[0]
            if name in DECK and score >= ART_AGREEMENT and self.forms.nearest(self.forms.face(img, i + 1), DECK) == name:
                out[i] = replace(slot, card=name, status="recognized_art_agreed")
        return out

    def _unsupported_form(self, name, tile):
        """6.9.83: a hand card is an evolution when its art says so (royale.perception.card_forms), not when the
        slot only carries the purple evolution header: that header shows over the base card while its pips fill.
        Explicit evolution or hero labels stay unsupported; cards without a known evolved art keep cr-bot's rule
        (header AND filled pips). The next card keeps the released check (not measured)."""
        if self._form_frame is None:
            return super()._unsupported_form(name, tile)
        slot, self._form_slot = self._form_slot, self._form_slot + 1
        if not name or name.startswith("evo-") or name.endswith(("-ev1", "-evolution", "-hero")):
            return bool(name)
        verdict = self.forms.evolved(self._form_frame, slot, name)
        if verdict is not None:
            return verdict
        return all(self.hud._is_evolved_slot(tile))

    def next_card_state(self, img):
        from cr_bot.domain.rois import ROIS

        accepted, unsupported = super().next_card_state(img)
        if not unsupported:
            # 6.9.88: the shared card reader (royale.perception.card_recognition); measured on the labelled LDPlayer
            # frames 73/73 next cards, 0 wrong (CR-Bot's next classifier: 66/71). A disagreement reads nothing.
            card = self.card_reading(img).next
            if card is not None and card.read:
                if accepted is None:
                    return card.card, False
                if accepted != card.card:
                    return None, False
        # Classify a second time only while the preview is doubted or this card still lacks references.
        if unsupported or (accepted and len(self.preview.references.get(accepted, ())) >= REFERENCES):
            return accepted, unsupported
        tile = self._scaled(img, ROIS["next_card_slot"])
        label, confidence = self.hud._classify_card_with_model(tile, self.hud.NEXT_CLASSIFIER_PATH)
        label = "log" if label == "the-log" else label
        return self.preview.read(tile, label, (confidence or 0) / 100, accepted), False


class OnceHud:
    """One KataCR HUD call per frame, shared by the team check and the released reader."""

    def __init__(self, hud):
        self.hud = hud
        self.image = self.result = self.begun = None
        self.thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hud")

    def begin(self, image, sequence):
        """6.9.98: the HUD reader (a process of its own, ~75 ms) works while the hand and the units are read."""
        self.begun = image, self.thread.submit(self.hud, image, sequence)

    def __call__(self, image, sequence):
        if image is not self.image:
            begun, self.begun = self.begun, None
            if begun is not None and begun[0] is image:
                self.result = begun[1].result()
            else:
                if begun is not None:
                    begun[1].result()                     # one at a time: it is one pipe
                self.result = self.hud(image, sequence)
            self.image = image
        return self.result


class FarmerTelemetry(AutomaticTelemetry):
    identities = None   # the detector's per-track identity votes, when the detector exposes them
    _status = "match_opening_not_observed"
    late = None         # (elapsed, clock) of the first steady look of a match whose opening went by
    partial = None      # why the opponent's history does not cover the whole match, or None
    hand_bar = None     # img -> True when the battle hand bar is on screen (the shared card reader's check)

    def __init__(self, supplement=None, opening_ocr=None, **options):
        super().__init__(OnceHud(supplement) if supplement is not None else None, opening_ocr, **options)

    @property
    def history_status(self):
        return self._status

    @history_status.setter
    def history_status(self, value):
        """6.9.97: a history with a gap goes on (CR-Bot's own session does, royale.crbot_contract); the released reader
        refused every look to the end of the match. The gap is kept in self.partial and written in each row."""
        if value == "partial_after_gap":
            self.partial, value = self.partial or value, "screen_since_opening"
        elif value == "match_opening_not_observed":
            self.partial = None
        self._status = value

    def full_elixir_hud(self, img, elapsed):
        """6.9.88: the game's "Elixir bar is full!" message covers the elixir bar that clashai.battle.in_battle reads,
        and the released continuation also needs both timer readers to agree on that frame; when it did not, the
        frames under the message were taken as outside the battle, the next battle frame came > 1 s later and the
        rest of the match was rejected as partial_after_gap (live session 2026-12-06 15:48: 3 frames, 56.55-57.07 s;
        recording tc1 76.51-76.84 s). Here the hand bar itself (the shared card reader's elixir drop) continues a match
        whose history is live and whose clock was confirmed less than MAX_HISTORY_GAP ago; the frame is then read
        like any other (a timer it cannot read still rejects it)."""
        if super().full_elixir_hud(img, elapsed):
            return True
        anchor = self.clock.anchor
        return bool(self.hand_bar is not None and self.history_status in {"screen_since_opening", "partial_after_gap"}
                    and anchor is not None and 0 < elapsed - anchor[1] <= MAX_HISTORY_GAP and self.hand_bar(img))

    def _corrected_teams(self, img, units, row):
        """Detector teams replaced where a troop's own badge colour says otherwise (royale.perception.teams)."""
        start = time.perf_counter()
        extra = self.supplement(img, row["frame"])
        row["farmer_hud_ms"] = (time.perf_counter() - start) * 1000
        visible = [unit for unit in units if not unit.coasted and unit.name not in TOWER_LABELS]
        self.team_marks.read(img, [(unit.track_id, unit.name, unit.enemy, unit.box) for unit in visible],
                             [unit.box for unit in extra if unit.name == "bar-level" and unit.conf >= .75],
                             [unit.box for unit in units if unit.name in TOWER_LABELS])
        teams = self.team_marks.teams
        changed = {unit.track_id: teams[unit.track_id] for unit in units
                   if unit.name not in TOWER_LABELS and teams.get(unit.track_id, unit.enemy) != unit.enemy}
        if changed:
            row["farmer_team_corrections"] = {str(track): enemy for track, enemy in changed.items()}
        return [replace(unit, enemy=changed[unit.track_id]) if unit.track_id in changed else unit for unit in units]

    @staticmethod
    def _box(unit, img):
        """The opponent-card tracker and its unit tables are keyed by detector unit names. The released telemetry
        gave it the policy's card names (skeleton -> skeletons, bat -> bats, archer -> archers, minion -> minions),
        which map to no card, so those plays never reached the opponent history. The policy still renames for its own
        lookup."""
        box = AutomaticTelemetry._box(unit, img)
        box["class_name"] = unit.name
        return box

    def _split_spawns(self, img, elapsed, units, row):
        """A unit handed a lost, older identity on a fresh deploy clock gets its own (royale.perception.identity)."""
        # The clock's own fill colour (red theirs, blue ours) outranks the HUD reader's team where it is clear.
        clocks = [(colour > 0 if (colour := marker_colour(img, unit.box)) else unit.enemy, unit.box)
                  for unit in self.supplement(img, row["frame"]) if unit.name == "clock" and unit.conf >= .5]
        units, splits = self.spawns.update(elapsed, units, clocks, img.shape[1])
        identities = self.identities() if self.identities is not None else {}
        for track, _ in splits:
            # The names voted so far belong to the unit the tracker lost, not to the newborn.
            if track in identities:
                identities[track].names.clear()
        if splits:
            row["farmer_spawn_splits"] = [list(split) for split in splits]
        return units

    def reset(self):
        super().reset()
        self.team_marks = TeamMarks()
        self.spawns = SpawnIdentity()
        self.swarms = SwarmCount()
        self.play_ages = PlayAges()
        self.clock = ReviewedScreenCountdown()
        self.pending_opening = None
        self.farmer_health = {}
        self.marked = set()               # tracks once seen with a bar over them
        self.fallen = FallenTowers()
        self.king_health = KingHealth()
        self.furniture = TowerFurniture()
        self.king_signal = {}             # king index -> elapsed when its unconfirmed activation signal began
        self.now = None
        self.late = None
        self.last_seen = LastSeen()
        self.elixir_guard = ElixirGuard()
        self.layout = None                # PhoneLayout of the frame being read (royale.perception.board_space)
        phone_layout_tracker(self.tracker, lambda: self.layout)

    def _king_hp(self, frame, hud, hp, details):
        """6.9.84: each active King's HP from BuildABot's digit model on the King's detected bar, combined with the
        released reading (royale.perception.king_hp). hp and details are changed in place."""
        from cr_bot.domain.rois import ROIS

        covered = any(box["class_name"] == "emote" and box["center_y"] > 1000 for box in hud)
        for i, (name, enemy) in ((1, ("own_king", False)), (4, ("enemy_king", True))):
            if not self.kings[int(enemy)] or (covered and not enemy):
                continue
            # The released reader's choice of bar: one confident King bar of that team near the King's HP.
            x, y, width, height = ROIS[TOWER_TEXT_ROIS[i]]
            bars = [box for box in hud if box["class_name"] == "king-tower-bar" and box["confidence"] >= .65
                    and box["team"] == ("enemy" if enemy else "ally")
                    and abs(box["center_x"] - x - width / 2) < 65 and abs(box["center_y"] - y - height / 2) < 130
                    and box["x2"] - box["x1"] >= 80 and box["y2"] - box["y1"] >= 20]
            if len(bars) != 1:
                continue
            bar = bars[0]
            digits, confidence = read_king_hp(frame, (bar["x1"], bar["y1"], bar["x2"], bar["y2"]), enemy)
            ours = hp[i]
            hp[i] = self.king_health.update("enemy" if enemy else "own", ours, digits)
            if hp[i] != ours:
                details[name] = dict(details.get(name) or {}, value=hp[i], released=ours, digits=digits,
                                     digits_confidence=confidence, source="king_digits")

    def _settle_kings(self, frame, hud, before, hp, details):
        """6.9.87: CR-Bot latches a King as active for the rest of the match from one frame of its colour check. A
        deploy clock over the King's head passes that check (LDPlayer Training Camp, recording 2026-12-06 79.7 s:
        a Giant placed behind the enemy King), and an active King whose HP cannot be read rejects every frame. A new
        activation is kept when a King HP bar is detected, or when the check holds on every read for KING_SETTLE_S."""
        if self.now is None:
            return list(self.kings)
        from cr_bot.domain.rois import ROIS

        for i, index in enumerate((1, 4)):
            name = TOWERS[index]
            if before[i] or not self.kings[i]:
                self.king_signal.pop(i, None)
                continue
            if self._tower_bar_crop(frame, hud, name, ROIS[TOWER_TEXT_ROIS[index]]) is not None:
                self.king_signal.pop(i, None)
                continue
            since = self.king_signal.setdefault(i, self.now)
            if self.now - since < KING_SETTLE_S:
                self.kings[i] = False
                hp[index] = None
                details[name] = dict(details.get(name) or {}, value=None, rejection="king_activation_unconfirmed")
            else:
                self.king_signal.pop(i, None)
        return list(self.kings)

    def _towers(self, frame, hud):
        before = list(self.kings)
        hp, active, details = super()._towers(frame, hud)
        active = self._settle_kings(frame, hud, before, hp, details)
        self._king_hp(frame, hud, hp, details)
        # Without the KataCR HUD reader a missing HP bar proves nothing.
        if self.supplement is None or self.now is None:
            return hp, active, details
        from cr_bot.domain.rois import ROIS

        bars = set()
        for i in SUPPORT:
            x, y, width, height = ROIS[TOWER_TEXT_ROIS[i]]
            if any(box["class_name"] == "tower-bar" and abs(box["center_x"] - x - width / 2) < 65
                   and abs(box["center_y"] - y - height / 2) < 130 for box in hud):
                bars.add(i)
        # An emote over our side stops the released reader from looking there.
        covered = any(box["class_name"] == "emote" and box["center_y"] > 1000 for box in hud)
        judged = self.fallen.update(self.now, hp, bars, active, hidden=(0, 2) if covered else ())
        for i in SUPPORT:
            if hp[i] is None and judged[i] == 0:
                details[TOWERS[i]] = dict(value=0, source="fallen_tower_evidence")
        return judged, active, details

    def read(self, img, elapsed, cards, ready, units, hud_boxes, next_card, row):
        self.now = elapsed
        if img is not None and (getattr(self, "layout", None) is None or self.layout.source != img.shape[:2]):
            self.layout = PhoneLayout(img.shape[1], img.shape[0])
            self.layout.source = img.shape[:2]
        if self.supplement is not None:
            units = self._corrected_teams(img, units, row)
            # After the team corrections: a troop its badge shows ours never takes an opponent's clock.
            units = self._split_spawns(img, elapsed, units, row)
            guard_clock_claims(self.tracker, self.spawns.born_at)
            ours = {track for track, enemy in self.team_marks.teams.items() if not enemy}
            withdrawn = withdraw_plays(self.tracker, self.play_ages.fresh(ours, elapsed))
            if withdrawn:
                row["farmer_withdrawn_plays"] = [[play.card, play.track_id] for play in withdrawn]
        self.farmer_health = {}
        # 6.9.87: also live. Until the opening is confirmed nothing can be played, so the OCR's time costs no play;
        # live LDPlayer Training Camp (2026-12-06) showed only disputed clocks from 2:59 to 2:52 without it, so the
        # opening was never confirmed and CR-Bot never played.
        if self.opening_ocr is not None and self.history_status == "match_opening_not_observed":
            self.clock.sample = img, self.opening_ocr
        self.clock.corroborated = None
        try:
            if not self.elixir_guard.accept(row["elixir"], elapsed):
                row["farmer_elixir_doubted"] = row["elixir"]
            telemetry, tracker = super().read(img, elapsed, cards, ready, units, hud_boxes, next_card, row)
            # The meter check answers with a numpy bool and the policy gate asks `is True`.
            telemetry["elixir_bar_verified"] = bool(telemetry["elixir_bar_verified"])
            if "visible_units" in telemetry:
                telemetry["visible_units"], excluded = arena_units(telemetry["visible_units"], img.shape)
                telemetry["visible_units"], furniture = self.furniture.split(telemetry["visible_units"], units, elapsed)
                excluded += [[unit.name, unit.track_id, "still_on_own_tower"] for unit in furniture]
                if excluded:
                    row["farmer_excluded_units"] = excluded
                self._contract(telemetry, cards, row, img.shape)
            if "farmer_elixir_doubted" in row:
                raise ValueError("elixir: rose faster than the game fills it")
            return telemetry, tracker
        except ValueError:
            self._confirm_opening(elapsed, units, hud_boxes, row)
            raise
        finally:
            if self.supplement is not None:
                self.play_ages.update(self.tracker, elapsed)
                # Plays are recorded inside the read above, also on frames it then rejects (an unreadable hand), so
                # this runs either way; a relabel reaches the policy's input from the next frame on.
                relabelled = self.swarms.update(self.tracker, elapsed, units, img.shape[1])
                if relabelled:
                    row["farmer_swarm_relabels"] = [list(change) for change in relabelled]
            row["farmer_visible_health"] = self.farmer_health
            if self.partial and self.history_status == "screen_since_opening":
                row["public_history_status"] = self.partial
            if self.clock.corroborated is not None:
                row["farmer_fixed_timer"] = self.clock.corroborated
            self.clock.sample = None

    def _contract(self, telemetry, cards, row, shape):
        """6.9.97: what was not read, as CR-Bot's own live rules give it to the policy (royale.crbot_contract)."""
        from cr_bot.domain.card_metadata import CARD_METADATA
        from clashai.neural import DECK, UNIT_ALIASES

        unread = {}
        known = [card for card in cards if card is not None]
        if not known:
            raise ValueError("hand: no card is read")
        if len(known) < 4:
            unread["hand_slots"] = [i for i, card in enumerate(cards) if card is None]
        if telemetry["next_card"] not in DECK or telemetry["next_card"] in cards:
            unread["next_card"], telemetry["next_card"] = telemetry["next_card"], None
        telemetry["tower_hp"], filled = self.last_seen.fill_towers(telemetry["tower_hp"])
        if filled:
            unread["tower_hp_last_seen"] = [TOWERS[i] for i in filled]
        units, unknown, beyond = [], [], []
        for unit in telemetry["visible_units"]:
            name = known_unit(unit.name, CARD_METADATA, UNIT_ALIASES)
            if name is None:
                unknown.append(unit.name)
            elif not self._on_grid(unit, shape):
                beyond.append(unit.name)
            else:
                units.append(unit if name == unit.name else replace(unit, name=name))
        if unknown:
            unread["units_unknown_to_cr_bot"] = unknown
        if beyond:
            unread["units_beyond_the_grid"] = beyond
        telemetry["visible_units"] = units
        telemetry["unit_hp_fraction"], source = self.last_seen.fill_units(
            [(unit.track_id, unit.name, unit.enemy) for unit in units], telemetry["unit_hp_fraction"])
        if source:
            unread["unit_hp"] = source
        if unread:
            row["farmer_unread"] = unread

    @staticmethod
    def _on_grid(unit, shape):
        """Has the policy's board a place for it? One at the very edge (behind a King) has none until it walks in."""
        from cr_bot.features.action_space import ACTION_GRID
        from clashai.tiles import PHONE

        x1, _, x2, y2 = CrBotBoard(shape[1], shape[0]).policy_box(unit.box)
        x = neural_module._position((x1 + x2) / 2 / shape[1], PHONE.x0, PHONE.tw * 18, ACTION_GRID.x0, ACTION_GRID.width)
        y = neural_module._position(y2 / shape[0], PHONE.y0, PHONE.th * 32, ACTION_GRID.y0, ACTION_GRID.height)
        return ACTION_GRID.norm_to_cell(x, y) is not None

    def _join_late(self, elapsed, row):
        """6.9.97: the opening went by unseen: the match is followed from here, as CR-Bot's own session does from its first
        visible clock. Before, CR-Bot did nothing to the end of the match (5 of 9 sessions, 2026-12-06/07)."""
        seconds = row.get("public_time_left_s")
        overtime = bool(row.get("raw_overtime"))
        if (not isinstance(seconds, int) or (not overtime and seconds >= OPENING_LATEST_S)
                or self.clock.anchor is None or self.clock.anchor[1] != elapsed):
            return
        from cr_bot.vision.timer import total_remaining_seconds

        # One misread clock must not start a match: the same countdown a second later must agree.
        total = total_remaining_seconds(seconds, overtime)
        if self.late is None or abs((self.late[1] - total) - (elapsed - self.late[0])) > 1.3:
            self.late = elapsed, total
        if elapsed - self.late[0] < LATE_STEADY_S:
            return
        # Overtime is over two minutes in, where the opponent's estimate is the full bar either way.
        self.tracker.start_match(0 if overtime else seconds, total, now_s=elapsed)
        self.history_status = "screen_since_opening"
        self.partial = "joined_late"
        self.last_history_frame, self.pending_opening = elapsed, None
        row.update(public_opening_evidence="joined_late", public_history_status=self.partial)

    def _confirm_opening(self, elapsed, units, hud_boxes, row):
        if self.history_status == "match_opening_not_observed":
            self._clear_opening(elapsed, units, hud_boxes, row)
        if self.history_status == "match_opening_not_observed":
            self._join_late(elapsed, row)

    def _clear_opening(self, elapsed, units, hud_boxes, row):
        previous = self.pending_opening
        self.pending_opening = None
        activity = {"clock", "clock-unknown", "goblin-barrel"}
        if (row.get("raw_overtime") or opening_activity(units)
                or any(item.name in activity for item in hud_boxes)
                or any(item["name"] in activity for item in row.get("katacr_hud", ()))):
            return
        candidates = row.get("timer_candidates_s") or []
        if len(candidates) == 1 and OPENING_LATEST_S <= candidates[0] <= 180:
            self.pending_opening = (elapsed, candidates[0])
        current = row.get("public_time_left_s")
        if (previous is None or not 0 < elapsed - previous[0] <= MAX_HISTORY_GAP
                or not isinstance(current, int) or not previous[1] - 1 <= current <= previous[1]
                or self.clock.anchor is None or self.clock.anchor[1] != elapsed):
            return
        from cr_bot.vision.timer import total_remaining_seconds

        seen_at, time_left = previous
        self.tracker.start_match(time_left, total_remaining_seconds(time_left, False), now_s=seen_at)
        self.history_status = "screen_since_opening"
        self.last_history_frame = elapsed
        self.pending_opening = None
        evidence = ("confirmed_3_00_then_clear_arena" if time_left == 180
                    else f"confirmed_clear_arena_from_{time_left // 60}_{time_left % 60:02d}")
        row.update(public_opening_evidence=evidence, public_history_status=self.history_status)

    def _health(self, frame, units, hud):
        """6.9.86: a troop reads only the bar drawn in its own seat (royale.perception.unit_health.seated_bars; the
        released pairing reached 120 px aside and 220 px up and gave 44 + 54 troops of two recordings another troop's
        bar), then the badge rule, then a troop never seen with a bar and with none over its head now is unhurt: the
        game draws a troop's bar from its first damage on (our troops show nothing before it, checked on whole tracks)."""
        from cr_bot.vision.health import estimate_health

        bars = [box for box in hud if box["class_name"] == "bar"
                and box["x2"] - box["x1"] >= 6 and box["y2"] - box["y1"] >= 9]
        measured = {}
        for key, bar in seated_bars(units, bars).items():
            # Enemy fill in this phone's pink-red first (unit_health.ENEMY_FILL); CR-Bot's reader for ours and for a
            # bar flashing white on a hit.
            fill = enemy_fill(frame, bar) if bar["team"] == "enemy" else 0.0
            if fill > 0:
                measured[key] = fill
                continue
            try:
                estimate_health(frame, [bar])
            except cv2.error:
                continue
            if bar["estimated_hp"] > 0:
                measured[key] = bar["estimated_hp"]
            elif bar["confidence"] >= .75:
                unit = next(unit for unit in units if str(unit["track_id"]) == key)
                box = tuple(unit[k] for k in ("x1", "y1", "x2", "y2"))
                fraction = bar_fraction(frame[..., ::-1], box, theirs=unit["team"] == "enemy")
                if fraction is not None and 0 < fraction < 1:
                    measured[key] = fraction
                    self.farmer_health[key] = fraction
        full = full_health(frame, units, hud, measured)
        self.farmer_health.update(full)
        unhurt = {}
        for unit in units:
            key = str(unit["track_id"])
            if unit["track_id"] is None:
                continue
            # Its own bar marks a troop for good; a bar anywhere over its head only holds it back this frame.
            if ((key in measured and measured[key] < 1) or any(seated(unit, bar) for bar in bars)
                    or bar_paint(frame, unit, seat) >= PAINT_PIXELS):
                self.marked.add(key)
            elif (key not in measured and key not in full and key not in self.marked and unit["confidence"] >= .75
                  and unit_kind(unit["class_name"]) == "troop" and unmarked(frame, unit, hud)):
                unhurt[key] = 1.0
        self.farmer_health.update({key: "unmarked" for key in unhurt})
        return {**measured, **full, **unhurt}


def observe_contract(cards, ready, elixir, units, image_shape, *args, shadow=False, **options):
    """The released observation with its own rules for what was not read (its shadow mode); FarmerTelemetry._contract has
    already refused or noted each. Units are placed on the frame's own board (royale.perception.board_space)."""
    units = CrBotBoard(image_shape[1], image_shape[0]).policy_units(units)
    return _released_observation(cards, ready, elixir, units, image_shape, *args, shadow=True, **options)


def board_decision(row, shape):
    """CR-Bot's chosen cell tapped at its centre on this frame's own board; the PHONE point it had is kept in the row."""
    board = CrBotBoard(shape[1], shape[0])
    if not board.active:
        return
    for key in ("decision", "diagnostic_decision"):
        decision = row.get(key)
        if not isinstance(decision, dict) or decision.get("tile") is None:
            continue
        col, cell_row = decision["tile"]
        x, y = board.cell_point(col, cell_row)
        row["farmer_board"] = {"profile": board.board.profile, "phone_point": [decision["x"], decision["y"]]}
        decision["x"], decision["y"] = x, y
        preview = row.get("execution_preview")
        if key == "decision" and isinstance(preview, dict) and preview.get("target") is not None:
            preview["target"] = (int(x * shape[1]), int(y * shape[0]))


def meter_elixir(frame, measured):
    """The digit is not read: the meter's fill stands alone when there is one (FarmerTelemetry's ElixirGuard watches it)."""
    return bool(measured > 0 or _released_bar(frame, measured))


class FarmerNeural(NeuralAnalysis):
    """6.9.97: the policy's memory is kept through looks that were not used (royale.crbot_contract)."""
    _elapsed = None

    def analyze(self, img, number, elapsed, slots, elixir, units, row, hud_boxes=()):
        self._elapsed, self._kept = elapsed, False
        try:
            super().analyze(img, number, elapsed, slots, elixir, units, row, hud_boxes)
            if img is not None:
                board_decision(row, img.shape)
        finally:
            self._elapsed = None
            if self._kept:
                row.pop("recurrent_reset", None)

    def reset_recurrent(self):
        before = self.policy.previous_time
        if self._elapsed is not None and before is not None and 0 < self._elapsed - before <= MEMORY_GAP_S:
            self._kept = True
            return
        super().reset_recurrent()


def run_automatic(args, stop, update):
    neural_module.visual_observation = observe_contract
    neural_telemetry._verified_bar_elixir = meter_elixir
    neural_telemetry._visible_timer = visible_timer
    neural_telemetry._visible_elixir = shared_elixir.read_digit_scored   # upstream digit checks use the same reader
    battle.read_elixir = visible_elixir
    update(f"Vision runtime ready · {verify_models()}")
    policy = CrBotPolicy(args.policy_device)
    hud_worker = LevelHud(args.katacr_hud, args.hud_device) if args.katacr_hud else nullcontext()
    with hud_worker as hud:
        telemetry = FarmerTelemetry(hud, args.opening_ocr)
        recognizer = FarmerRecognition()
        neural = FarmerNeural(policy, ReviewedTelemetry(None, args.source), recognizer, telemetry)
        detector = Detector(weights=str(args.root / "models/yolo/clashai_yolo11s.pt"), track=True,
                            own_names=None, observe_hud=True)
        class ScreenAnalysis(Analysis):
            def _analyze(self, img, elapsed, row):
                row["offline"] = args.source is not None
                if hud is not None and battle.in_battle(img):
                    telemetry.supplement.begin(img, row["frame"])
                return super()._analyze(img, elapsed, row)

        telemetry.identities = lambda: detector.ident
        telemetry.hand_bar = lambda img: recognizer.cards.find_hand(recognizer.cards.reference(img)) is not None
        analyzer = ScreenAnalysis(recognizer, neural=neural, detector=detector)
        if args.source:
            frames = offline_frames(args.source, policy.interval, args.duration, args.folder_fps)
        elif getattr(args, "phone_feed", False):
            import sys
            from phone_feed import pipe_frames

            telemetry.warmup(args.resolution)
            frames = pipe_frames(sys.stdin.buffer, stop, args.duration)
        elif args.mumu_manager:
            from mumu_capture import capture_mumu

            telemetry.warmup(args.resolution)
            frames = capture_mumu(args.mumu_manager, args.mumu_instance, stop, update, args.duration,
                                  policy.interval, max_size=args.resolution, scrcpy=bool(args.scrcpy))
        else:
            devices = list(usb_devices().values())
            if len(devices) != 1:
                raise RuntimeError("Connect exactly one authorized USB device for read-only analysis.")
            telemetry.warmup(args.resolution)
            frames = live_frames(devices[0], args.resolution, policy.interval, stop, update, args.duration)
        counts, reasons = Counter(), Counter()
        start = time.perf_counter()
        args.out.mkdir(parents=True, exist_ok=True)
        try:
            with (args.out / "frames.jsonl").open("x", encoding="utf-8") as log:
                for img, number, elapsed, received in frames:
                    if stop.is_set():
                        break
                    row = analyzer.process(img, number, elapsed, received)
                    counts[row["outcome"]] += 1
                    if row["outcome"] == "observation_rejected":
                        reasons[row.get("wait_reason") or "unknown"] += 1
                    log.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                    update(row)
                log.write(json.dumps({"event": "summary", "counts": dict(counts),
                                      "rejections": dict(reasons), "actions_executed": 0,
                                      "elapsed_s": time.perf_counter() - start}) + "\n")
        finally:
            frames.close()
        reason = reasons.most_common(1)
        result = f"{sum(counts.values())} frames · {counts['proposal']} proposals · {counts['observation_rejected']} rejections"
        if reason:
            result += f" · {reason[0][0]} ({reason[0][1]})"
        update(result)
