"""Where a recorded CR-Bot play went wrong, from a Live session's own logs (read only; nothing is sent anywhere).

Input: ~/.CoC_Bot/royale_sessions/<session>/events.jsonl (one row per look the model answered) and plays.jsonl (what
the player sent). Each PLAYED row is joined to the look it answered and gets:
  intended   the cell CR-Bot chose (its decision "tile": col, row from the top)
  landed     the cell its tap point falls in on that frame's own measured board (royale.perception.board_space)
  legal      whether each cell is a deploy cell for that card (CR-Bot's own deploy masks from the installed runtime,
             called, not copied; towers down are taken from the look's public tower HP)
  confirmed  the game took the card: another card showed in that slot within CONFIRM_S (as royale.crbot_play.observe)
Causes are only those the logs prove. A play that landed where the model aimed and was confirmed has none: whether the
choice itself was good is not knowable from a log and is left to counterfactual evaluation, never guessed here.
"""
from dataclasses import dataclass, field
import json
from pathlib import Path

from royale.perception.board_space import Board

CONFIRM_S = 4.0


def action_lifecycle(folder, limit=500):
    """Persisted transitions joined by action ID, including confirmation evidence."""
    path = Path(folder) / 'actions.jsonl'
    if not path.is_file():
        return []
    from collections import deque
    return list(deque(_rows(path), maxlen=max(1, min(int(limit), 2000))))
TOWER_ORDER = ("own_left", "own_king", "own_right", "enemy_left", "enemy_king", "enemy_right")

COORDINATE = "coordinate_transform"      # the tap fell in another cell than the one chosen
LANDED_ILLEGAL = "landed_on_illegal_cell"  # chosen cell legal, the cell actually tapped is not
CHOSE_ILLEGAL = "chose_illegal_cell"      # the model's own cell is not a deploy cell (contract/mask problem)
UNCONFIRMED = "not_confirmed_by_game"     # no new card in that slot within CONFIRM_S
OFF_BOARD = "tap_off_board"               # the tap point is outside the board entirely
NOT_TAKEN = "touch_not_taken"             # unconfirmed AND the elixir never dropped: the game ignored the input


@dataclass
class Play:
    frame: int
    elapsed: float
    card: str
    slot: int
    intended: tuple
    point: tuple
    landed: tuple | None
    intended_legal: bool | None = None
    landed_legal: bool | None = None
    confirmed: bool = False
    causes: list = field(default_factory=list)


def _rows(path):
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                yield json.loads(line)
            except ValueError:
                continue


def _frame_size(row):
    """(width, height) of the frame a decision answered, from its preview pixel and fraction."""
    decision, preview = row["decision"], row.get("execution_preview") or {}
    pixel = preview.get("frame_pixel") or preview.get("target")
    if not pixel or not decision.get("x") or not decision.get("y"):
        return None
    width = round(pixel[0] / decision["x"] / 8) * 8
    height = round(pixel[1] / decision["y"] / 8) * 8
    return (width, height) if width > 0 and height > 0 else None


def _towers_down(row):
    towers = (row.get("battle_evidence") or {}).get("towers") or ()
    return {name: value == 0 for name, value in zip(TOWER_ORDER, towers) if isinstance(value, (int, float))}


def _slot_card(row, slot):
    hand = (row.get("battle_evidence") or {}).get("hand") or ()
    if len(hand) != 4 or not isinstance(hand[slot], (list, tuple)) or not hand[slot]:
        return None
    return hand[slot][0]


def diagnose(session_dir, deploy_mask=None):
    """-> [Play] for every play sent in a session. deploy_mask(card, towers_down) -> 32x18 bool array, or None to skip
    the legality checks."""
    session_dir = Path(session_dir)
    events = [row for row in _rows(session_dir / "events.jsonl") if "frame" in row]
    by_frame = {row["frame"]: row for row in events if isinstance(row.get("decision"), dict)}
    plays = []
    for sent in _rows(session_dir / "plays.jsonl"):
        row = by_frame.get(sent.get("frame"))
        if sent.get("result") != "PLAYED" or row is None:
            continue
        decision = row["decision"]
        size = _frame_size(row)
        if size is None or decision.get("tile") is None:
            continue
        board = Board(*size)
        point = (decision["x"], decision["y"])
        play = Play(row["frame"], row.get("elapsed_s", 0.0), decision["card"], decision["slot"],
                    tuple(decision["tile"]), point, board.cell_of(*point) if board.supported else None)
        if play.landed is None:
            play.causes.append(OFF_BOARD)
        elif play.landed != play.intended:
            play.causes.append(COORDINATE)
        if deploy_mask is not None:
            mask = deploy_mask(play.card, _towers_down(row))
            col, cell_row = play.intended
            play.intended_legal = bool(mask[cell_row, col])
            if play.landed is not None:
                play.landed_legal = bool(mask[play.landed[1], play.landed[0]])
            if not play.intended_legal:
                play.causes.append(CHOSE_ILLEGAL)
            elif play.landed_legal is False:
                play.causes.append(LANDED_ILLEGAL)
        before = _slot_card(row, play.slot)
        spent_before = (row.get("battle_evidence") or {}).get("elixir")
        lowest = None
        for later in events:
            if play.elapsed < later.get("elapsed_s", -1) <= play.elapsed + CONFIRM_S:
                now = _slot_card(later, play.slot)
                elixir = (later.get("battle_evidence") or {}).get("elixir")
                if isinstance(elixir, (int, float)):
                    lowest = elixir if lowest is None else min(lowest, elixir)
                if now is not None and before is not None and now != before:
                    play.confirmed = True
                    break
        if not play.confirmed:
            play.causes.append(UNCONFIRMED)
            # Neither the card nor the elixir moved: the game never took the touch (execution), as opposed to a play
            # the game took whose card the reader did not see change.
            if isinstance(spent_before, (int, float)) and lowest is not None and lowest >= spent_before - 0.5:
                play.causes.append(NOT_TAKEN)
        plays.append(play)
    return plays


def crbot_deploy_mask():
    """CR-Bot's own deploy masks from the installed runtime (needs clashai on sys.path)."""
    from clashai.neural_telemetry import _load_upstream
    _load_upstream()
    from cr_bot.features.action_space import get_card_deploy_mask

    names = {"log": "the-log"}

    def mask(card, down):
        return get_card_deploy_mask(
            names.get(card, card) if _known(names.get(card, card)) else card,
            own_left_princess_down=down.get("own_left", False), own_right_princess_down=down.get("own_right", False),
            enemy_left_princess_down=down.get("enemy_left", False),
            enemy_right_princess_down=down.get("enemy_right", False))
    return mask


def _known(card):
    from cr_bot.domain.card_metadata import CARD_METADATA
    return card in CARD_METADATA


def summary(plays):
    """Counts per cause and per card, and the displacement of the taps that left their cell."""
    from collections import Counter

    causes = Counter(cause for play in plays for cause in play.causes)
    cards = {}
    for play in plays:
        entry = cards.setdefault(play.card, Counter())
        entry["plays"] += 1
        entry.update(play.causes)
    shifts = [(play.landed[0] - play.intended[0], play.landed[1] - play.intended[1])
              for play in plays if play.landed is not None and play.landed != play.intended]
    return {"plays": len(plays), "confirmed": sum(play.confirmed for play in plays),
            "causes": dict(causes), "cards": {card: dict(count) for card, count in sorted(cards.items())},
            "cell_shift_counts": {f"{dx:+d} col {dy:+d} row": n for (dx, dy), n in Counter(shifts).most_common(8)}}
