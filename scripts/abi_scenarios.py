"""Short scripted situations in CRForge: the opponent plays a fixed script, our seat is the model under test.

  python scripts/abi_scenarios.py OUT.json --configs base full ... --seeds 7 8 9 [--decks hog native golem_beatdown]

None of these situations was used to tune the engine (it was tuned on whole matches, seeds 1-5). The opponent's
script uses tiles of OUR side of the board (Farmer tiles); its seat sees them mirrored. A seed is kept only when the
script's cards are in the opponent's hand when due, which depends on the script alone, so every configuration plays
the same situations. Score: royale.abi.evaluate.score (default weights) from the scenario's start to its end, plus
tower life lost and taken and elixir spent.
"""
import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.abi.runtime import ensure_crforge  # noqa: E402

if ensure_crforge():
    sys.exit(ensure_crforge())
from royale import simulation as sim  # noqa: E402
from royale.abi import cards as cardinfo  # noqa: E402
from royale.abi import evaluate  # noqa: E402
from royale.abi.arbiter import PRESETS, Arbiter  # noqa: E402
from royale.abi.counterfactual import Lookahead  # noqa: E402

FILLER = ["knight", "archers", "valkyrie", "minions", "arrows", "zap", "bomber", "spear_goblins", "goblins",
          "musketeer", "skeletons", "the_log"]
# name: (script [(battle second, card, our-side tile)], seconds to play, start second, our elixir spend first)
SCENARIOS = {
    "hog_left": ([(6, "hog_rider", (3, 17))], 16, 0, False),
    "hog_right": ([(6, "hog_rider", (14, 17))], 16, 0, False),
    "giant_back": ([(6, "giant", (3, 28))], 24, 0, False),
    "balloon": ([(6, "balloon", (14, 19))], 18, 0, False),
    "pekka": ([(6, "pekka", (3, 18))], 20, 0, False),
    "minion_horde": ([(6, "minion_horde", (14, 20))], 16, 0, False),
    "spell_value": ([(6, "goblin_gang", (3, 18)), (6.5, "archers", (3, 20))], 16, 0, False),
    "two_card_push": ([(6, "giant", (14, 28)), (9, "musketeer", (13, 29))], 24, 0, False),
    "both_lanes": ([(6, "hog_rider", (3, 17)), (8, "valkyrie", (14, 18))], 18, 0, False),
    "sudden_change": ([(6, "knight", (3, 18)), (10, "hog_rider", (14, 17))], 20, 0, False),
    "low_elixir": ([(9, "hog_rider", (3, 17))], 16, 0, True),
    "endgame": ([(172, "hog_rider", (14, 17))], 14, 168, False),
    "free_attack": ([], 20, 0, False),
}


class Script:
    """The opponent: plays each step of its script from its second on, as soon as the card is in its hand and ready
    (up to WINDOW_S late), waits otherwise. Its hand and elixir depend on the script alone, so every configuration
    of our seat meets the same plays at the same moments."""
    WINDOW_S = 3.0

    def __init__(self, steps):
        self.steps, self.done, self.missed, self.played = list(steps), set(), [], []

    def __call__(self, view, rng):
        for i, (t, card, (x, y)) in enumerate(self.steps):
            if i in self.done or view.seconds + 1e-6 < t:
                continue
            for c in view.hand:
                if c.card == card and c.ready and view.legal(c.slot, 17 - x, 31 - y):
                    self.done.add(i)
                    self.played.append((card, round(view.seconds, 2)))
                    return sim.Play(c.slot, 17 - x, 31 - y)
            if view.seconds > t + self.WINDOW_S:
                self.done.add(i)
                self.missed.append(card)
            return None                       # keep the order: a later step waits for this one
        return None


class Spend:
    """Our seat before the scenario: drops cheap cards in the back corner to empty the elixir bar."""

    def __init__(self, then):
        self.then, self.until = then, 8.5

    def begin(self, fight, seat):
        self.then = self.then.begin(fight, seat) if hasattr(self.then, "begin") else self.then
        return self

    def __call__(self, view, rng):
        if view.seconds < self.until:
            for c in sorted(view.playable, key=lambda c: -c.cost):
                if cardinfo.card(c.card).kind == "troop" and view.legal(c.slot, 0, 0):
                    return sim.Play(c.slot, 0, 0)
            return None
        return self.then(view, rng)


def enemy_deck(script):
    cards = list(dict.fromkeys(card for _, card, _ in script))
    return cards + [c for c in FILLER if c not in cards][: 8 - len(cards)]


def run(name, deck, config, seed, lookahead):
    script, length, start, spend = SCENARIOS[name]
    base = sim.policy("board")
    ours = base if config is None else Arbiter(base, deck, config, lookahead, seed=seed)
    if spend:
        ours = Spend(ours)
    if start:
        ours = Delay(ours, start)
    them = Script(script)
    holder, marks = [], {}

    def bind(fight):
        holder.append(fight)

    def frame(fight):
        if "start" not in marks and fight.tick >= max(start, 4.5) * 20:
            marks["start"] = evaluate.snapshot(fight, 0)
    t = time.perf_counter()
    stop_at = (max(start, 4.5) + length) * 20
    fight = sim.play((ours, them), (deck, enemy_deck(script)), seed, engine="crforge", bind=bind, on_frame=frame,
                     stop=lambda: holder and holder[0].tick >= stop_at)
    fight = fight or holder[0]
    end = evaluate.snapshot(fight, 0)
    value, parts = evaluate.score(marks["start"], end)
    arb = getattr(ours, "then", ours)
    arb = getattr(arb, "inner", arb)
    log = getattr(arb, "log", [])
    return {"scenario": name, "seed": seed, "value": round(value, 4),
            "lost": round(sum(marks["start"]["towers"][k] - end["towers"][k] for k in end["towers"]
                              if k.startswith("own_")), 4),
            "taken": round(sum(marks["start"]["towers"][k] - end["towers"][k] for k in end["towers"]
                               if k.startswith("enemy_")), 4),
            "refused": fight.refused[0], "script_missed": them.missed, "script_played": them.played, "ms": round((time.perf_counter() - t), 2),
            "interventions": sum(r["outcome"] in ("tile", "card", "timing", "wait", "plan") for r in log)}


class Delay:
    """Our seat waits (keeps its elixir) until the scenario starts late in the match."""

    def __init__(self, inner, start):
        self.inner, self.start = inner, start

    def begin(self, fight, seat):
        self.inner = self.inner.begin(fight, seat) if hasattr(self.inner, "begin") else self.inner
        return self

    def __call__(self, view, rng):
        return self.inner(view, rng) if view.seconds >= self.start - 1 else None


def valid_seeds(name, deck, count, start, tries=60):
    """The first seeds on which the opponent can play its whole script (decided by the script alone)."""
    out = []
    for seed in range(start, start + tries):
        if not run(name, deck, None, seed, None)["script_missed"]:
            out.append(seed)
            if len(out) == count:
                break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--configs", nargs="+", default=["base", "spatial", "predictive", "planning", "full"])
    ap.add_argument("--seed-from", type=int, default=1000, help="first seed tried; held out from tuning (1-5)")
    ap.add_argument("--per", type=int, default=3, help="situations (seeds) per scenario and deck")
    ap.add_argument("--decks", nargs="+", default=["hog"])
    ap.add_argument("--scenarios", nargs="+", default=list(SCENARIOS))
    a = ap.parse_args()
    decks = sim.decks()
    lookahead = Lookahead(24, rollout_factory=lambda: sim.policy("board"))
    rows = []
    for deck in a.decks:
        for name in a.scenarios:
            seeds = valid_seeds(name, decks[deck], a.per, a.seed_from)
            for seed in seeds:
                for config in a.configs:
                    row = run(name, decks[deck], PRESETS[config], seed, lookahead)
                    row.update(config=config, deck=deck)
                    rows.append(row)
                Path(a.out).write_text(json.dumps(rows), encoding="utf-8")
            summary = defaultdict(list)
            for r in rows:
                if r["deck"] == deck and r["scenario"] == name and not r["script_missed"]:
                    summary[r["config"]].append(r["value"])
            print(deck, name, {k: round(sum(v) / len(v), 3) for k, v in summary.items() if v}, flush=True)


if __name__ == "__main__":
    main()
