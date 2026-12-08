"""How well the app can play a deck: the compatibility matrix of the deck library.

A deck is never "supported" because it is in the library. Its level comes from facts on this PC:

  Fully Supported           a model that plays live ("ready") was trained on this deck's eight base cards and the
                            deck asks for no evolution / hero form the model was not trained with;
  Experimentally Supported  a model was trained on these base cards but is experimental here, or the deck adds forms
                            the model never saw;
  Requires Training         no model plays it, but every card is in the training engine, so the Training Lab can
                            train one;
  Unsupported               a card is not in this app's card set or not in the training engine.

The evidence is a separate column, never mixed into the level:
  "CRForge: W-L-D"  battles a model played with this deck in CRForge (assets/royale/deck_eval.json);
  "simulates"       CRForge plays the deck exactly and a random-play battle ran to the end
                    (assets/royale/decks/meta_decks_crforge.json): the deck works in the simulator, no strength;
  "not tested"      nothing measured.
No result here comes from a real match: real results are in Match History.
"""
import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FULL, EXPERIMENTAL, TRAIN, UNSUPPORTED = ("Fully Supported", "Experimentally Supported", "Requires Training",
                                          "Unsupported")
LEVELS = (FULL, EXPERIMENTAL, TRAIN, UNSUPPORTED)
_lock = threading.Lock()
_state = {}


def _base(cards):
    from royale.card_intel import key
    return frozenset(key(c) for c in cards if not str(c).startswith("tower:"))


def _forms(cards):
    return {(_k(c), str(c).split(":", 1)[1]) for c in cards if ":" in str(c) and not str(c).startswith("tower:")}


def _k(c):
    from royale.card_intel import key
    return key(c)


def _facts():
    with _lock:
        if _state:
            return _state
        from royale import model_manager
        trained = []
        for m in model_manager.models():
            if m.cards:
                trained.append((m, _base(m.cards), _forms(m.cards)))
        try:
            from royale import engine
            engine_cards = {_k(n) for n in engine.card_ids()}
        except Exception:                          # no C++ engine here: fall back on the app's card set
            engine_cards = None
        if not engine_cards:
            from royale.brain import cards_db
            engine_cards = {_k(n) for n in cards_db()}
        evals = {}
        path = ROOT / "assets/royale/deck_eval.json"
        if path.is_file():
            from royale.simulation import decks as sim_decks
            known = sim_decks()
            for model, rows in json.loads(path.read_text(encoding="utf-8")).items():
                for name, wld in rows.items():
                    if name in known:
                        evals.setdefault(_base(known[name]), []).append((model, wld))
        smoke = {}
        path = ROOT / "assets/royale/decks/meta_decks_crforge.json"
        if path.is_file():
            smoke = json.loads(path.read_text(encoding="utf-8")).get("decks", {})
        _state.update(trained=trained, engine_cards=engine_cards, evals=evals, smoke=smoke)
        return _state


def form_models(card, variant="base"):
    """Names of the models trained with this card in this form (the base card for "base"). Empty: no model plays it."""
    k = _k(card)
    out = []
    for m, base, forms in _facts()["trained"]:
        if k in base and (variant == "base" or (k, variant) in forms):
            out.append(m.name)
    return out


def reset():
    with _lock:
        _state.clear()


def support(cards, deck_id=None):
    """-> {"level", "models", "evidence", "why"} of one deck (list of card names with optional ':evo' / ':hero')."""
    from royale import card_intel
    f = _facts()
    base, forms = _base(cards), _forms(cards)
    unknown = [c for c in cards if not str(c).startswith("tower:") and not card_intel.get(c)]
    full, experimental = [], []
    for m, mb, mf in f["trained"]:
        if mb != base:
            continue
        ready = m.status == "ready"
        (full if ready and forms <= mf else experimental).append(m.name)
    no_engine = [c for c in base if c not in f["engine_cards"]]
    if unknown:
        level, why = UNSUPPORTED, "not in the card knowledge base: " + ", ".join(map(str, unknown))
    elif full:
        level, why = FULL, "a live model was trained on these cards"
    elif experimental:
        level, why = EXPERIMENTAL, "trained on these base cards; experimental here or other forms"
    elif no_engine:
        level, why = UNSUPPORTED, "not in the training engine: " + ", ".join(sorted(no_engine))
    else:
        level, why = TRAIN, "every card is in the training engine; no model trained on it yet"
    evidence = "not tested"
    rows = f["evals"].get(base)
    if rows:
        evidence = "; ".join(f"CRForge {m}: {w}-{lo}-{d}" for m, (w, lo, d) in rows)
    elif deck_id and deck_id in f["smoke"]:
        s = f["smoke"][deck_id]
        evidence = "simulates" if s["crforge"] == "playable" and s["battles"] and not s["faults"] else \
            f"CRForge: {s['crforge']}"
    return {"level": level, "models": full + experimental, "evidence": evidence, "why": why}


def matrix(decks):
    """{level: count} over a list of library decks (each with 'cards' and 'id')."""
    out = {lv: 0 for lv in LEVELS}
    for d in decks:
        out[support(d["cards"], d.get("id"))["level"]] += 1
    return out
