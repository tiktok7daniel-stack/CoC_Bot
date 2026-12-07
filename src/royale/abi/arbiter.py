"""One decision path around a base model: keep its decision unless an alternative is better by a margin the forks
agree on; reject what the game cannot take; fall back to the model whenever anything fails or runs out of time.

Outcomes of a decision (`record["outcome"]`):
  accept          the model's play (or wait) stands: nothing to check, or nothing was better enough
  reject_invalid  the model's play cannot be made (not in hand, no elixir, illegal tile): wait instead
  tile / card / timing / wait / plan
                  an alternative won: another tile for the same card, another card, the same play later, keeping
                  the elixir, or a multi-step plan (its later steps are re-checked when due, cancelled if stale)
  abstain         the check could not finish (budget, fork refused, error): the model's play stands, reason logged

Configurations (`PRESETS`) switch components on one at a time, so each one's effect is measured on its own.
"""
import random
import time
from dataclasses import dataclass, field, replace

from royale.abi import candidates as cand
from royale.abi import cards as cardinfo
from royale.abi import evaluate
from royale.abi.counterfactual import ForkError, Lookahead
from royale.abi.state import StateTracker
from royale.perception import battle_memory as contract
from royale.spatial import tactics

CONFIRM_S = 3.0


@dataclass(frozen=True)
class Config:
    name: str
    validate: bool = True
    spatial: bool = False          # pick the model card's tile by tactics alone (no look-ahead)
    lookahead: bool = False
    tiles: bool = True             # look-ahead candidates: other tiles for the model's card
    cards: bool = False            # ... other cards of the hand
    timing: bool = False           # ... the same play a second later
    plans: bool = False            # ... two-step plans
    wait: bool = True              # ... keeping the elixir
    strategy: bool = False         # strategy-dependent weights
    margin: float = 0.06           # tower life: the alternative must beat the model by this much...
    agree: float = 1.0             # ... in this share of the forks
    forks: int = 2
    horizon_s: float = 8.0
    budget_ms: float = 600.0
    limit: int = 8
    shadow: bool = False           # decide and log everything, return the model's own decision
    robust: bool = False           # half the forks' enemies play the model, half stop playing (opponent unknown)
    # (a, b): observed ~ a * expected + b, fitted on held-out games (scripts/fork_calibration.py, Phase D). A gain is
    # a difference of two values, so it is scaled by a; None keeps 6.12.0's raw gains.
    calibration: tuple = None


CALIBRATION = (0.5637, -0.0601)    # fork_calibration.json: fit = even-seed held-out games of 6.12.0, 2,098 pairs

PRESETS = {
    "base": None,
    "validated": Config("validated"),
    "spatial": Config("spatial", spatial=True),
    "predictive": Config("predictive", lookahead=True),
    "planning": Config("planning", lookahead=True, cards=True, timing=True, plans=True),
    "full": Config("full", lookahead=True, cards=True, timing=True, plans=True, strategy=True),
    "robust": Config("robust", lookahead=True, cards=True, timing=True, plans=True, robust=True),
    "robust4": Config("robust4", lookahead=True, cards=True, timing=True, plans=True, robust=True, forks=4,
                      limit=6),
    "calibrated": Config("calibrated", lookahead=True, cards=True, timing=True, plans=True, robust=True,
                         calibration=CALIBRATION),
    "shadow": Config("shadow", lookahead=True, cards=True, timing=True, plans=True, strategy=True, shadow=True),
}


@dataclass
class Pending:
    plan: object
    start: float
    next_step: int
    enemy_plays: int


class Arbiter:
    """A simulation policy (royale.simulation.play calls begin(fight, seat), then the object with each view)."""

    def __init__(self, base, deck, config, lookahead=None, seed=0, audit=0.0, log=None):
        self.base, self.config, self.seed, self.audit = base, config, seed, audit
        self.profile = cardinfo.profile(deck)
        self.lookahead = lookahead
        self.log = log if log is not None else []
        self.name = f"abi:{config.name}:{getattr(base, 'name', 'model')}"
        self.period = None
        self.fight = None
        self._rng = random.Random(seed)

    def begin(self, fight, seat):
        self.fight, self.seat = fight, seat
        self.tracker = StateTracker(seat)
        self.pending = None
        self.actions = []
        self._open = []
        self._watch = []                 # (record, real snapshot at the decision, second the outcome is read)
        self.decision = 0
        return self

    # ------------------------------------------------------------------------------------------------ helpers
    def _valid(self, state, play):
        if play is None:
            return True, ""
        hand = {s: (n, c, r) for s, n, c, r in state.hand}
        if play.slot not in hand:
            return False, f"slot {play.slot} is not in the hand"
        name, cost, ready = hand[play.slot]
        if not ready or cost > state.elixir + 1e-6:
            return False, f"{name} costs {cost}, elixir {state.elixir:.1f}"
        if state.legal is not None and not state.legal(play.slot, play.x, play.y):
            return False, f"{name} cannot be placed on {(play.x, play.y)}"
        return True, ""

    def _play_of(self, state, step):
        from royale.simulation import Play
        for slot, name, cost, ready in state.hand:
            if name == step.card and ready and cost <= state.elixir + 1e-6 and \
                    (state.legal is None or state.legal(slot, *step.tile)):
                return Play(slot, *step.tile)
        return None

    def _feedback(self, state):
        """Evidence for the actions sent and not settled: refused by the engine -> failed (execution); the engine
        holds it as a pending play, the card left the hand, the elixir dropped or the unit appeared -> confirmed;
        nothing within CONFIRM_S -> failed (execution). Sending is never proof."""
        still = []
        pending = {p["card"] for p in self.fight.seat_state(self.seat)["pending"]}
        for action, refused, hand, elixir in self._open:
            if self.fight.refused[self.seat] > refused:
                action.fail(state.t, "execution", "the engine refused the play")
                continue
            evidence = []
            if cardinfo.card(action.card) and any(cardinfo.name_of(c) == action.card for c in pending):
                evidence.append("pending in the engine")
            if [h[1] for h in state.hand] != hand:
                evidence.append("hand changed")
            if state.elixir < elixir - 0.5:
                evidence.append(f"elixir {elixir:.1f} -> {state.elixir:.1f}")
            if any(u.side == "own" and u.card == action.card and u.deploying for u in state.units):
                evidence.append(f"{action.card} deploying on the board")
            if evidence:
                action.confirm(state.t, evidence)
            elif state.t - action.at > CONFIRM_S:
                action.fail(state.t, "execution", "no change in hand, elixir or board")
            else:
                still.append((action, refused, hand, elixir))
        self._open = still

    def _observe(self, state):
        """What really happened `horizon_s` after each looked-ahead decision, scored like the forks scored it: the
        expected-versus-observed pair the knowledge store keeps (royale.abi.knowledge)."""
        if not self._watch or state.t < self._watch[0][2]:
            return
        now = evaluate.snapshot(self.fight, self.seat)
        while self._watch and state.t >= self._watch[0][2]:
            record, before, _ = self._watch.pop(0)
            record["observed"] = round(evaluate.score(before, now)[0], 4)

    def _send(self, state, play, why):
        if play is None:
            return None
        name = next(n for s, n, c, r in state.hand if s == play.slot)
        action = contract.Action(name, (play.x, play.y), state.t)
        action.move(contract.VALIDATED, state.t, why)
        action.move(contract.EXECUTED, state.t)
        self.actions.append(action)
        self._open.append((action, self.fight.refused[self.seat], [h[1] for h in state.hand], state.elixir))
        return play

    # ------------------------------------------------------------------------------------------------ decide
    def __call__(self, view, rng):
        timings, record = {}, {"decision": self.decision}
        self.decision += 1
        t0 = time.perf_counter()
        state = self.tracker.from_crforge(self.fight)
        timings["state_ms"] = (time.perf_counter() - t0) * 1000
        self._feedback(state)
        self._observe(state)
        t1 = time.perf_counter()
        base = self.base(view, rng)
        timings["model_ms"] = (time.perf_counter() - t1) * 1000
        record.update(t=round(state.t, 2), base=_describe(state, base), elixir=round(state.elixir, 1))
        try:
            play, outcome, why = self._decide(state, view, base, timings, record)
        except Exception as error:                        # any failure of the engine: the model decides
            play, outcome, why = base, "abstain", f"{type(error).__name__}: {error}"
            ok, _ = self._valid(state, base)
            if not ok:
                play = None
        if self.config.shadow:
            record["would"] = [outcome, _describe(state, play)]
            play, outcome, self.pending = base, "shadow", None
        timings["total_ms"] = (time.perf_counter() - t0) * 1000
        record.update(outcome=outcome, why=why, chosen=_describe(state, play),
                      ms={k: round(v, 2) for k, v in timings.items()})
        self.log.append(record)
        return self._send(state, play, why)

    def _decide(self, state, view, base, timings, record):
        c = self.config
        ok, why = self._valid(state, base)
        if not ok and c.validate:
            return None, "reject_invalid", why
        if self.pending is not None:
            out = self._continue_plan(state, record)
            if out is not None:
                return out
        if not (c.spatial or c.lookahead):
            return base, "accept", "no checks in this configuration"
        threats = state.threats()
        record["threats"] = [[u.card, round(u.x, 1), round(u.y, 1)] for u in threats[:3]]
        if base is None and not threats and state.elixir < 9.5:
            return base, "accept", "the model waits and nothing threatens"
        mode, mode_why = evaluate.strategy(state, self.profile) if c.strategy else ("build", "")
        record["strategy"] = [mode, mode_why]
        if c.spatial and not c.lookahead:
            return self._spatial(state, base, threats)
        t = time.perf_counter()
        plans = cand.generate(state, base, self.profile, limit=c.limit)
        plans = [p for p in plans if p.kind in ("base",) or (p.kind == "wait" and c.wait) or
                 (p.kind == "tile" and c.tiles) or (p.kind == "card" and c.cards) or
                 (p.kind == "timing" and c.timing) or (p.kind == "plan" and c.plans)]
        timings["candidates_ms"] = (time.perf_counter() - t) * 1000
        if len(plans) < 2:
            return base, "accept", "no alternative to check"
        t = time.perf_counter()
        before, outcomes, info = self.lookahead.run(self.fight, self.seat, plans, state.opponent, c.horizon_s,
                                                    c.forks, seed=self._rng.randrange(10 ** 6),
                                                    budget_ms=c.budget_ms, enemies=self._enemies())
        timings["lookahead_ms"] = (time.perf_counter() - t) * 1000
        t = time.perf_counter()
        weights = evaluate.MODES[mode] if c.strategy else evaluate.Weights()
        lane = threats[0].lane if threats else None
        scored = [[evaluate.score(before, after, weights, lane)[0] for after in forks] for forks in outcomes]
        values = [evaluate.combine(v, weights.risk) for v in scored]
        timings["evaluate_ms"] = (time.perf_counter() - t) * 1000
        record["candidates"] = [{"name": p.name, "kind": p.kind, "value": round(v, 4),
                                 "forks": [round(x, 4) for x in s]} for p, v, s in zip(plans, values, scored)]
        record["lookahead"] = {k: v for k, v in info.items() if k != "unseen_dealt"}
        best = max(range(len(plans)), key=lambda i: values[i])
        neutral = [evaluate.combine([evaluate.score(before, a)[0] for a in forks], 0.0) for forks in outcomes]
        self._watch.append((record, before, state.t + c.horizon_s))
        record["expected"] = round(neutral[0], 4)        # default weights, so it compares with "observed"
        if best == 0:
            return base, "accept", "the model's play scored best"
        diffs = [a - b for a, b in zip(scored[best], scored[0])]
        agree = sum(d > 0 for d in diffs) / len(diffs)
        gain = values[best] - values[0]
        record["gain"] = round(gain, 4)
        if c.calibration:
            gain *= c.calibration[0]
            record["gain_calibrated"] = round(gain, 4)
        if gain < c.margin or agree < c.agree:
            return base, "accept", f"best alternative {plans[best].name} +{gain:.3f} (agree {agree:.0%}) under margin"
        plan = plans[best]
        record["expected"] = round(neutral[best], 4)
        if self.audit and self._rng.random() < self.audit:
            record["audit"] = self._audit(state, plans[0], plan, weights, lane)
        if not plan.steps:
            return None, "wait", f"waiting scored +{gain:.3f} over {plans[0].name}"
        play = self._play_of(state, plan.steps[0]) if plan.steps[0].delay_s == 0 else None
        if len(plan.steps) > 1 or plan.steps[0].delay_s > 0:
            first_now = plan.steps[0].delay_s == 0
            self.pending = Pending(plan, state.t, 1 if first_now else 0, len(state.opponent.plays))
            record["planned"] = [[s.delay_s, s.card, list(s.tile)] for s in plan.steps]
        if plan.steps[0].delay_s == 0 and play is None:
            self.pending = None
            return base, "abstain", f"{plan.name} cannot be played now"
        return play, plan.kind, f"{plan.name} scored +{gain:.3f} over the model in {agree:.0%} of forks"

    def _continue_plan(self, state, record):
        p = self.pending
        if len(state.opponent.plays) > p.enemy_plays:
            record["cancelled_plan"] = p.plan.name
            self.pending = None
            return None                                    # the opponent played: decide afresh
        if p.next_step >= len(p.plan.steps):
            self.pending = None
            return None
        step = p.plan.steps[p.next_step]
        if state.t - p.start < step.delay_s:
            return None, "plan_wait", f"{p.plan.name}: next step at +{step.delay_s}s"
        play = self._play_of(state, step)
        if play is None or (p.plan.kind == "plan" and "threat" in step.condition and not state.threats()):
            record["cancelled_plan"] = p.plan.name
            self.pending = None
            return None, "plan_cancelled", f"{p.plan.name}: step {step.card} no longer possible or needed"
        p.next_step += 1
        if p.next_step >= len(p.plan.steps):
            self.pending = None
        return play, "plan_step", f"{p.plan.name}: step {step.card} at +{step.delay_s}s"

    def _enemies(self):
        if not self.config.robust:
            return None
        from royale.simulation import policy
        return [None if f % 2 == 0 else policy("wait") for f in range(self.config.forks)]

    def _spatial(self, state, base, threats):
        """Tactics alone: for a defending troop/building, the tile among the spatial candidates that scores best on
        pull / reach / tower cover. No look-ahead: this is what geometry knows without predicting."""
        if base is None or not threats:
            return base, "accept", "spatial: nothing to defend"
        card = next(n for s, n, c, r in state.hand if s == base.slot)
        threat = threats[0]
        options = [((base.x, base.y), "model")] + cand._tiles_for(state, card, threat)

        def points(tile):
            d = tactics.describe(card, *tile, enemies=[{"name": u.card, "x": u.x, "y": u.y} for u in state.enemies()],
                                 threat={"name": threat.card, "x": threat.x, "y": threat.y})
            reach = cardinfo.card(card).range + 1.5
            return (2.0 * bool(d.get("pulls_threat")) + 1.0 * bool(d["covered_by"]) +
                    1.0 * (tactics.dist(tactics.centre(*tile), threat.at(1.5)) <= reach))
        scored = sorted(options, key=lambda o: -points(o[0]))
        tile, why = scored[0]
        if tile == (base.x, base.y) or points(tile) <= points((base.x, base.y)):
            return base, "accept", "spatial: the model's tile is as good"
        return replace(base, x=tile[0], y=tile[1]), "tile", f"spatial: {why} tile {tile} scores higher"

    def _audit(self, state, base_plan, plan, weights, lane):
        """The chosen plan against the model's on NEW forks (other seeds): an unbiased check of the gain."""
        try:
            before, outcomes, _ = self.lookahead.run(self.fight, self.seat, [base_plan, plan], state.opponent,
                                                     self.config.horizon_s, 4, seed=self._rng.randrange(10 ** 6) + 1,
                                                     enemies=self._enemies() and [None, self._enemies()[1]] * 2)
        except ForkError as error:
            return {"error": str(error)}
        a = [evaluate.score(before, x, weights, lane)[0] for x in outcomes[0]]
        b = [evaluate.score(before, x, weights, lane)[0] for x in outcomes[1]]
        return {"gain": round(sum(b) / len(b) - sum(a) / len(a), 4), "forks": 4}


def _describe(state, play):
    if play is None:
        return None
    name = next((n for s, n, c, r in state.hand if s == play.slot), None)
    return [name, play.x, play.y]
