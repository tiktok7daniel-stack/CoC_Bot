"""A handful of plays worth checking, never every tile: the model's own, waiting, its card on other tiles, other cards
of the hand that can hit the threat, the same play a second later, and two-step plans (defend then support / counter).

Tiles come from the spatial sources (pro.json frequency, atlas.json, tactics: pulls, reach, tower cover) and are
only kept when the battle says the card can be placed there. `prior` orders candidates when the budget cuts the
list: the model's play and waiting always stay.
"""
from royale.abi import cards as cardinfo
from royale.abi.counterfactual import Plan, Step
from royale.spatial import knowledge, tactics

PULL_TILES = {"left": [(8, 9), (7, 10), (5, 10)], "right": [(9, 9), (10, 10), (12, 10)]}


def _legal(state, card, tile):
    for slot, name, cost, ready in state.hand:
        if name == card:
            return state.legal is None or state.legal(slot, *tile)
    return False


def _tiles_for(state, card, threat=None):
    """Tiles to try for `card`: answers to the threat, else attack tiles; mirrored into the right lane."""
    c = cardinfo.card(card)
    out = []
    if threat is not None:
        lane = threat.lane
        t_tile = (int(threat.x), int(threat.y))
        for a in knowledge.atlas_value(card, threat.card, t_tile, lane)[:1]:
            out.append((tuple(a["tile"]), "atlas"))
        common = knowledge.pro_frequency(card, lane, threat.card, t_tile[1])
        if common:
            out += [(tuple(t), "players") for t, _ in common["tiles"][:2]]
        if c.kind == "building":
            out += [(t, "pull") for t in PULL_TILES[lane]
                    if tactics.pulls(t, threat.card, (threat.x, threat.y))[0]][:2]
        elif c.kind == "spell":
            ahead = threat.at(1.0)
            out.append(((int(ahead[0]), max(0, int(ahead[1]))), "spell_ahead"))
        else:
            x, y = threat.at(1.5)
            out.append(((min(17, max(0, int(x))), max(0, min(14, int(y) - 2))), "in_front"))
    else:
        for lane in ("left", "right"):
            common = knowledge.pro_frequency(card, lane)
            if common:
                out += [(tuple(t), "players") for t, _ in common["tiles"][:1]]
    seen, keep = set(), []
    for tile, why in out:
        if tile not in seen and _legal(state, card, tile):
            seen.add(tile)
            keep.append((tile, why))
    return keep


def _spell_target(state, card):
    """The best point for a damage spell: the most enemy elixir inside its radius, 0.5 s ahead; None below its cost."""
    c = cardinfo.card(card)
    radius = max(c.splash, 1.0)
    best = None
    for u in state.enemies():
        cx, cy = u.at(0.5)
        hit = sum(v.value for v in state.enemies() if tactics.dist((cx, cy), v.at(0.5)) <= radius)
        if best is None or hit > best[0]:
            best = (hit, (min(17, max(0, int(cx))), min(31, max(0, int(cy)))))
    if best and best[0] >= c.cost:
        return best[1]
    return None


def generate(state, base_play, profile, limit=8):
    """-> [Plan] with the model's own first and waiting second."""
    hand = {name: (slot, cost, ready) for slot, name, cost, ready in state.hand}
    playable = [h[1] for h in state.playable()]
    threats = state.threats()
    threat = threats[0] if threats else None
    plans = []
    base_card = None
    if base_play is not None:
        base_card = next((n for s, n, c, r in state.hand if s == base_play.slot), None)
        plans.append(Plan("model", "the model's own play", [Step(0.0, base_card, (base_play.x, base_play.y))],
                          "base", prior=10.0))
        plans.append(Plan("wait", "keep the elixir", [], "wait", prior=9.0))
        plans.append(Plan("model+1s", "the model's play one second later",
                          [Step(1.0, base_card, (base_play.x, base_play.y), "card still in hand and legal")],
                          "timing", prior=6.0))
        for tile, why in _tiles_for(state, base_card, threat)[:3]:
            if tile != (base_play.x, base_play.y):
                plans.append(Plan(f"{base_card}@{tile[0]},{tile[1]}", f"same card, {why} tile",
                                  [Step(0.0, base_card, tile)], "tile", prior=5.0, notes={"source": why}))
    else:
        plans.append(Plan("model", "the model waits", [], "base", prior=10.0))
    if threat is not None:
        for name in cardinfo.answers(threat.card, playable)[:3]:
            if name == base_card:
                continue
            for tile, why in _tiles_for(state, name, threat)[:1]:
                plans.append(Plan(f"{name}@{tile[0]},{tile[1]}", f"answer {threat.card} ({why})",
                                  [Step(0.0, name, tile)], "card", prior=4.0, notes={"source": why}))
    for name in playable:
        c = cardinfo.card(name)
        if c.kind == "spell" and "big_spell" in c.roles or name in ("the_log", "zap", "arrows", "barbarian_barrel"):
            target = _spell_target(state, name)
            if target and _legal(state, name, target):
                plans.append(Plan(f"{name}@{target[0]},{target[1]}", "spell on the most enemy elixir",
                                  [Step(0.0, name, target)], "card", prior=3.5))
    # two-step plans: answer now, then the deck's follow-up when the elixir is there
    first = next((p for p in plans if p.kind in ("card", "tile", "base") and p.steps), None)
    if first and threat is not None:
        follow = [c for c in cardinfo.answers(threat.card, playable) if c != first.steps[0].card]
        if follow:
            name = follow[0]
            tiles = _tiles_for(state, name, threat)
            if tiles and hand[name][1] + first.cost <= state.elixir + 2.0:
                plans.append(Plan(f"{first.name}+{name}", "answer, then support the answer",
                                  first.steps + [Step(2.0, name, tiles[0][0], "elixir and the threat still there")],
                                  "plan", prior=3.0))
    wins = [c for c in profile.win_conditions if c in hand] if profile else []
    if first and wins and threat is not None and wins[0] != first.steps[0].card:
        win = wins[0]
        lane_tiles = _tiles_for(state, win, None)
        same_lane = [t for t, _ in lane_tiles if tactics.lane(t[0]) == threat.lane]
        if same_lane:
            plans.append(Plan(f"{first.name}+counter:{win}", "defend, then counter-attack in the same lane",
                              first.steps + [Step(4.0, win, same_lane[0], "defence held, elixir for it")],
                              "plan", prior=2.5))
    seen, out = set(), []
    for p in sorted(plans, key=lambda p: -p.prior):
        key = tuple((s.card, s.tile, s.delay_s) for s in p.steps)
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out[:limit]
