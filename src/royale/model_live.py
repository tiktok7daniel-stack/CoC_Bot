"""
6.9.70: what a playing model is doing, for the "playing now" panel under AI Live.

The model worker sends one event per looked-at frame (outcome, wait_reason, decision, inference_ms,
battle_evidence = clock / elixir / hand / next card) and the play gate (crbot_play.CrBotPlayer.offer) answers each
proposal with "PLAYED · ...", "DRY · ..." or "SKIP · <reason>". ModelLive keeps the last state and a short action
history so the panel shows the battle as the model sees it. Nothing here decides or taps: display only.
Missing readings stay None (shown as "—"), never guessed.
"""
from collections import Counter, deque
import time

HISTORY = 10          # recent actions in the panel
WINDOW = 30           # frames behind "observation confidence"
QUIET_S = 6.0         # no event for this long: the panel says the model is not looking any more

# the worker's outcomes that mean "this frame was not a usable battle observation"
NOT_OBSERVED = {"observation_rejected", "stale_frame", "not_battle", "no_battle", "menu"}

# action kinds in the history (kept apart on purpose: a proposal is not a play)
PROPOSED, REJECTED, SIMULATED, PLAYED = "proposed", "rejected", "simulated", "played"


def _clock(seconds):
    if not isinstance(seconds, (int, float)):
        return None
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


class ModelLive:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.reset()

    def reset(self, *, model="", deck="", device=""):
        self.model, self.deck, self.device = model, deck, device
        self.active = bool(model)
        self.started = self.clock()
        self.last_t = None
        self.frames = 0
        self.outcomes = Counter()
        self.recent = deque(maxlen=WINDOW)            # True = the frame gave a battle observation
        self.history = deque(maxlen=HISTORY)
        self.counts = Counter()                       # proposed / rejected / simulated / played
        self.rejections = Counter()
        self.battle = None
        self.clock_text = None
        self.elixir = None
        self.hand = ()
        self.next_card = None
        self.outcome = None
        self.reason = None
        self.decision = None
        self.latency_ms = None
        self.status = ""
        self.mode = ""                                # "play", "dry" or "watch": does a proposal tap?
        self.mode_note = ""                           # why it does not tap (shown with every proposal)

    def stop(self):
        self.active = False

    # ------------------------------------------------------------------ input
    def update(self, event, played=None):
        """One worker event (+ the play gate's answer to it, or None). Returns self."""
        if "status" in event and "outcome" not in event:
            self.status = str(event["status"])[:160]
            return self
        if "outcome" not in event:
            return self
        now = self.clock()
        self.last_t = now
        self.frames += 1
        outcome = str(event.get("outcome"))
        self.outcome = outcome
        self.outcomes[outcome] += 1
        evidence = event.get("battle_evidence") or {}
        observed = outcome not in NOT_OBSERVED
        self.recent.append(observed)
        self.battle = True if observed else (False if outcome in ("not_battle", "no_battle", "menu") else self.battle)
        if observed or evidence.get("clock_s") is not None:
            self.clock_text = _clock(evidence.get("clock_s")) or self.clock_text
        if isinstance(evidence.get("elixir"), (int, float)):
            self.elixir = float(evidence["elixir"])
        hand = evidence.get("hand")
        if isinstance(hand, (list, tuple)) and hand:
            self.hand = tuple((slot[0], slot[1]) if isinstance(slot, (list, tuple)) and len(slot) == 2
                              else (None, None) for slot in hand)
        if evidence.get("next_card") is not None:
            self.next_card = evidence["next_card"]
        if isinstance(event.get("inference_ms"), (int, float)):
            self.latency_ms = float(event["inference_ms"])
        self.reason = event.get("wait_reason") or (None if outcome == "proposal" else outcome)
        decision = event.get("decision") if outcome == "proposal" else None
        self.decision = None
        if isinstance(decision, dict):
            self.decision = {"card": decision.get("card"), "slot": decision.get("slot"),
                             "target": decision.get("tile") or (decision.get("x"), decision.get("y"))}
            self._action(decision, played)
        if outcome == "proposal_rejected":
            self.rejections[str(self.reason or outcome)] += 1
        return self

    def _action(self, decision, played):
        card = decision.get("card")
        target = decision.get("tile") or (decision.get("x"), decision.get("y"))
        if played is None:
            kind, why = PROPOSED, "" if self.mode == "play" else self.mode_reason()
        elif played.startswith("PLAYED"):
            kind, why = PLAYED, ""
        elif played.startswith("DRY"):
            kind, why = SIMULATED, played.rsplit(" · ", 1)[-1]
        else:
            kind, why = REJECTED, played.split(" · ", 1)[-1]
            self.rejections[why] += 1
        self.counts[kind] += 1
        self.history.append({"t": self.clock_text, "kind": kind, "card": card, "target": target, "why": why})

    def mode_reason(self):
        return self.mode_note or {"dry": "dry run", "watch": "playing is off"}.get(self.mode, "")

    # ------------------------------------------------------------------ read by the panel
    @property
    def quiet(self):
        return self.last_t is None or self.clock() - self.last_t > QUIET_S

    @property
    def confidence(self):
        """Share of the last WINDOW frames that gave a battle observation (not accuracy: no ground truth live)."""
        return sum(self.recent) / len(self.recent) if self.recent else None

    @property
    def hand_read(self):
        """How many of the four hand slots carry a card name in the last observation."""
        return sum(1 for card, _ready in self.hand if isinstance(card, str) and card.strip()) if self.hand else 0

    def summary(self):
        """Counts for the knowledge-base report and tests."""
        return {"model": self.model, "deck": self.deck, "device": self.device, "frames": self.frames,
                "outcomes": dict(self.outcomes), "actions": dict(self.counts),
                "rejections": dict(self.rejections), "confidence": self.confidence,
                "latency_ms": self.latency_ms}
