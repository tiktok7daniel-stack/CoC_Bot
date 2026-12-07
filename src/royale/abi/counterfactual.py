"""Counterfactual look-ahead in CRForge: every candidate played out in forks of the battle as OUR seat knows it.

How a fork is made (crforge_env VectorBattle.fork_from, seat = ours): the enemy's commands we have not seen are
withdrawn, the enemy's cards we have never seen played are replaced by OUR guess (opponent model, pro.json
statistics) and dealt in a random order, and the fork's random numbers start from a seed of its own. So a fork
holds nothing the screen could not have told us about their deck or hand. Known limit (INFERRED from CRForge's
docs, which say nothing about it): the fork keeps the enemy's real elixir.

Fork k of every candidate uses the same seed and the same deal (common random numbers), so candidates are compared
on the same futures. During a candidate's plan window our seat plays only the plan's steps; after it, and for the
whole horizon for the enemy, the base model plays (policy rollout): the comparison is "this first move, then
the model as usual" against "the model's own move, then the model as usual".
"""
import time
import weakref
from dataclasses import dataclass, field

from royale.abi import evaluate
from royale.abi.runtime import ensure_crforge

FRAME, DECISION = 5, 20


class ForkError(RuntimeError):
    """The look-ahead could not be made: the decision goes back to the base model."""


@dataclass
class Step:
    delay_s: float
    card: str
    tile: tuple
    condition: str = ""                     # human-readable: what must still hold when the step is due


@dataclass
class Plan:
    name: str
    goal: str
    steps: list                             # [] = wait
    kind: str = "play"                      # base / wait / tile / card / timing / plan
    prior: float = 0.0
    notes: dict = field(default_factory=dict)

    @property
    def cost(self):
        from royale.abi.cards import card
        return sum(card(s.card).cost for s in self.steps)

    @property
    def window_s(self):
        return max((s.delay_s for s in self.steps), default=0.0) + 1.0


def _search_class():
    from royale.simulation import CRForgeBattle

    class SearchBattle(CRForgeBattle):
        """Forked battles of the look-ahead's own vector (kept apart from the battles being played)."""
        _vectors, _owner = {}, {}
    return SearchBattle


class Lookahead:
    def __init__(self, width=24, rollout_factory=None):
        why = ensure_crforge()
        if why:
            raise ForkError(why)
        self.Search = _search_class()
        self.width = width
        self.vector = self.Search._vector(width)
        self.rollout_factory = rollout_factory          # () -> a base policy object (one per seat of each fork)
        self._policies = None

    def _rollouts(self, count):
        """One loaded base model for every seat of every fork (it keeps no state between calls; loading one per
        fork cost 1.2 s on the first decision)."""
        if self._policies is None:
            shared = self.rollout_factory()
            self._policies = [(shared, shared)] * self.width
        return self._policies

    def unseen(self, fight, seat, opponent):
        """CRForge names for the enemy's unseen deck places, from the opponent model's guess (never their real cards)."""
        slots = fight.v.enemy_unseen_slots(fight.i, seat)
        if not slots:
            return []
        cards, rows = fight._cards, self.vector.vocabulary
        seen = set(fight.v.enemy_seen(fight.i, seat))
        guess = [cards.row.get(c) for c, _ in opponent.unseen_guess(k=24)]
        fill = [cards.row.get(c) for c in ("knight", "archers", "musketeer", "valkyrie", "minions", "fireball",
                                             "zap", "skeletons", "baby_dragon", "arrows", "goblins", "bomber")]
        out = []
        for name in guess + fill:
            if name and name in rows and name not in seen and name not in out:
                out.append(name)
            if len(out) == len(slots):
                return out
        raise ForkError(f"cannot fill {len(slots)} unseen enemy deck places")

    def run(self, fight, seat, plans, opponent, horizon_s=8.0, forks=2, seed=0, budget_ms=None, enemies=None):
        """-> (values per plan [list over forks of (score, parts)], info). Never touches `fight`.

        `enemies`: one policy per fork index (None = the rollout model), so every candidate meets the same set of
        opponent behaviours; the real opponent is not the rollout model, and a choice that only wins against it is
        not robust."""
        started = time.perf_counter()
        count = len(plans) * forks
        if count > self.width:
            raise ForkError(f"{count} forks asked, the look-ahead holds {self.width}")
        unseen = self.unseen(fight, seat, opponent)
        targets = list(range(count))
        shuffles = [seed * 1000 + k % forks for k in targets]
        try:
            self.vector.fork_from(fight.v, fight.i, seat, targets, shuffles=shuffles, seeds=shuffles,
                                  unseen_cards=[unseen] * count if unseen else None)
        except (ValueError, RuntimeError) as error:
            raise ForkError(f"fork refused: {error}") from None
        battles = []
        for k in targets:
            b = self.Search.__new__(self.Search)
            b._open(self.vector, k)
            battles.append(b)
        self.Search._owner[self.width] = [weakref.ref(b) for b in battles] + [lambda: None] * (self.width - count)
        before = evaluate.snapshot(fight, seat)
        rollouts = self._rollouts(count)
        import random
        rngs = [random.Random(seed * 7919 + k) for k in targets]
        ticks = int(horizon_s * 20) // FRAME * FRAME
        failed = [[] for _ in targets]
        for tick in range(0, ticks, FRAME):
            if budget_ms is not None and (time.perf_counter() - started) * 1000 > budget_ms:
                raise ForkError(f"look-ahead over its budget ({budget_ms} ms) at {tick / 20:.1f}s of {horizon_s}s")
            live = [b for b in battles if not b.done and b.fault is None]
            if not live:
                break
            acts = []
            for k, b in enumerate(battles):
                if b.done or b.fault is not None:
                    continue
                plan = plans[k // forks]
                ours = theirs = None
                in_window = tick / 20.0 < plan.window_s
                if in_window:
                    for step in plan.steps:
                        if int(step.delay_s * 20) // FRAME * FRAME == tick:
                            ours = _step_play(b, seat, step)
                            if ours is None:
                                failed[k].append(step.card)
                elif tick % DECISION == 0:
                    ours = rollouts[k][0](b.view(seat), rngs[k])
                if tick % DECISION == 0:
                    enemy = (enemies[k % forks] if enemies and enemies[k % forks] is not None else rollouts[k][1])
                    theirs = enemy(b.view(1 - seat), rngs[k])
                acts.append([ours, theirs] if seat == 0 else [theirs, ours])
            self.Search.step_many(live, acts, FRAME)
        values = []
        for p in range(len(plans)):
            values.append([evaluate.snapshot(battles[p * forks + f], seat) for f in range(forks)])
        info = {"forks": count, "horizon_s": horizon_s, "ms": round((time.perf_counter() - started) * 1000, 1),
                "unseen_dealt": unseen, "failed_steps": {plans[k // forks].name: failed[k] for k in targets
                                                         if failed[k]}}
        return before, values, info


def _step_play(battle, seat, step):
    from royale.simulation import Play
    view = battle.view(seat)
    for c in view.hand:
        if c.card == step.card and c.ready and view.legal(c.slot, *step.tile):
            return Play(c.slot, *step.tile)
    return None
