"""The action contract (royale.perception.battle_memory.Action) kept in step with CR-Bot's live move records.

royale.crbot_play.CrBotPlayer owns the card control (gates, select, deploy, let go) and records every move as a dict
with a state: planned, doing, done, cancelled, unconfirmed, dry. MoveContract only WATCHES those changes (CrBotPlayer
calls it from `_state`); it never taps, never gates and never changes a move. Mapping (docs/integration-6.11.0-with-abi.md):

  a move appears (it passed check())   -> validated
  planned (card selected)              -> planned
  doing (target tapped)                -> executed
  done (the game took the card)        -> confirmed, evidence: the slot shows another card
  unconfirmed                          -> still executed; failed (layer execution) only when no late confirmation
                                          came within LATE_S (CrBotPlayer.observe accepts one up to 4 s after sending)
  cancelled before the target tap      -> cancelled (its why kept)
  cancelled after it (input failed)    -> failed, layer execution
  dry                                  -> not part of the contract (nothing was meant to be played)
"""
import time
from collections import OrderedDict

from royale.perception import battle_memory as contract

LATE_S = 4.0


class MoveContract:
    def __init__(self, keep=64, clock=time.time):
        self.actions = OrderedDict()            # id(move) -> Action
        self._unconfirmed = {}                  # id(move) -> when it became unconfirmed
        self.keep, self.clock = keep, clock
        self.errors = 0

    def __call__(self, move, state, why=""):
        try:
            self._apply(move, state, why)
        except (ValueError, KeyError, TypeError):        # a move the contract cannot follow: counted, never raised
            self.errors += 1

    def _apply(self, move, state, why):
        now = self.clock()
        self.settle(now)
        if state == "dry":
            return
        key = id(move)
        action = self.actions.get(key)
        if action is None:
            tile = move.get("tile") or move.get("target")
            action = contract.Action(str(move.get("card")), tuple(tile) if tile else None, now)
            action.move(contract.VALIDATED, now, "passed CrBotPlayer.check()")
            self.actions[key] = action
            while len(self.actions) > self.keep:
                self.actions.popitem(last=False)
        if action.state in (contract.CONFIRMED, contract.FAILED, contract.CANCELLED):
            return
        if state == "planned" and action.state == contract.VALIDATED:
            action.move(contract.PLANNED, now, "card selected")
        elif state == "doing" and action.state in (contract.VALIDATED, contract.PLANNED):
            action.move(contract.EXECUTED, now, "target tapped")
        elif state == "done":
            if action.state != contract.EXECUTED:
                action.move(contract.EXECUTED, now, "target tapped")
            action.confirm(now, ["the hand slot shows another card"])
            self._unconfirmed.pop(key, None)
        elif state == "unconfirmed":
            self._unconfirmed.setdefault(key, now)
        elif state == "cancelled":
            if action.state == contract.EXECUTED:
                action.fail(now, "execution", why or "cancelled after the target tap")
            else:
                action.move(contract.CANCELLED, now, why)

    def settle(self, now=None):
        now = self.clock() if now is None else now
        for key, since in list(self._unconfirmed.items()):
            action = self.actions.get(key)
            if action is None or action.state != contract.EXECUTED:
                self._unconfirmed.pop(key, None)
            elif now - since > LATE_S:
                action.fail(now, "execution", "the game did not show the card leaving the hand")
                self._unconfirmed.pop(key, None)

    def summary(self):
        out = {}
        for a in self.actions.values():
            out[a.state] = out.get(a.state, 0) + 1
        return out
