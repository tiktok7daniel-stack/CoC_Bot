"""The opponent's deck as hypotheses: which known decks fit the cards seen, and how sure that is.

Library: every full deck the app knows (the meta set, the IL_Replay archive, the featured deck, the models' decks:
royale.deck_library), one entry per eight base cards. A deck that holds every card seen fits; once three or more
cards are seen, a deck one card off fits a little (a swapped card is common); further off does not. The prior of a deck grows with the games it was seen
in (archive), so a deck played often is believed sooner. From the posterior:

  hypotheses(seen)      the decks that fit best, each with its probability, archetype and the cards not yet seen;
  card_odds(seen)       for every unseen card, the probability it is in their deck (sum over the decks holding it);
  archetypes(seen)      the probability of each archetype.

When nothing in the library fits (an off-meta deck) every answer says so with `fit == 0` and the caller keeps its
other guess (OpponentModel.unseen_guess, from pro.json). Measured leave-one-out: scripts/opponent_eval.py.
"""
import math
import threading

SWAP = 0.05                             # weight of a deck one card away from what was seen
_lock = threading.Lock()
_lib = {}


def _key(c):
    from royale.card_intel import key
    return key(c)


def library():
    """[(frozenset of base keys, prior weight, archetype, win condition, name)] one per distinct deck."""
    with _lock:
        if "decks" in _lib:
            return _lib["decks"]
        from royale import deck_library
        decks, _ = deck_library._read_all()
        out = {}
        for d in decks:
            base = frozenset(_key(c) for c in d["cards"] if not str(c).startswith("tower:"))
            if len(base) != 8:
                continue
            w = 1.0 + math.log1p(d.get("games") or 0)
            old = out.get(base)
            if old is None or w > old[1]:
                out[base] = (base, w, d["archetype"], d["win_condition"], d["name"])
        _lib["decks"] = list(out.values())
        return _lib["decks"]


def set_library(decks):
    """Replace the library (tests, leave-one-out evaluation): [(base keys, prior, archetype, win, name)]."""
    with _lock:
        _lib["decks"] = [(frozenset(b), w, a, wc, n) for b, w, a, wc, n in decks]


def posterior(seen, exclude=None):
    """[(probability, deck)] over the library, best first; empty when nothing fits."""
    s = {_key(c) for c in seen}
    rows = []
    for deck in library():
        if exclude is not None and deck[0] == exclude:
            continue
        miss = len(s - deck[0])
        like = 1.0 if miss == 0 else SWAP if miss == 1 and len(s) >= 3 else 0.0
        if like:
            rows.append((deck[1] * like, deck))
    total = sum(w for w, _ in rows)
    return sorted(((w / total, d) for w, d in rows), key=lambda r: -r[0]) if total else []


def hypotheses(seen, k=5, exclude=None):
    s = {_key(c) for c in seen}
    out = []
    for p, (base, _, arch, win, name) in posterior(seen, exclude)[:k]:
        out.append({"probability": round(p, 3), "cards": sorted(base), "unseen": sorted(base - s),
                    "off_by": len(s - base), "archetype": arch, "win_condition": win, "name": name})
    return out


def card_odds(seen, exclude=None):
    """{card key: P(in their deck)} for cards not seen, from the decks that fit."""
    s = {_key(c) for c in seen}
    odds = {}
    for p, deck in posterior(seen, exclude):
        for c in deck[0] - s:
            odds[c] = odds.get(c, 0.0) + p
    return dict(sorted(((c, round(min(1.0, v), 3)) for c, v in odds.items()), key=lambda kv: -kv[1]))


def archetypes(seen, exclude=None):
    out = {}
    for p, deck in posterior(seen, exclude):
        out[deck[2]] = out.get(deck[2], 0.0) + p
    return {a: round(v, 3) for a, v in sorted(out.items(), key=lambda kv: -kv[1])}


def fit(seen, exclude=None):
    """How much of the posterior holds every card seen (1.0: exact fits only; 0: nothing in the library fits)."""
    s = {_key(c) for c in seen}
    return round(sum(p for p, d in posterior(seen, exclude) if s <= d[0]), 3)
