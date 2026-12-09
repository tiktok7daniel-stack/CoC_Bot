"""One deck library for the app: every deck source, custom decks, favourites, card pictures and deck facts.

It adds what the app lacked and repeats nothing that exists:

- decks the AI models play come from ``royale.model_manager`` (``models()``, ``compatible_decks``);
- the catalogue (featured deck and the IL_Replay archive) comes from ``royale.deck_catalog``;
- the meta deck set (``assets/royale/decks/meta_decks.json``, compositions only, ``scripts/import_deck_set.py``);
- how well each deck is supported comes from ``royale.deck_support`` (never from being listed here);
- card facts (id, cost, kind, rarity) come from the one card knowledge base ``royale.card_intel``; the brain's
  ``cards.json`` adds the air / ground flags;
- the game's copy-deck link is ``royale.deck_pick.deck_link``.

New here: one card key for the three spellings in use ("hog-rider", "hog_rider", "hogrider"), card pictures with
their evolution / hero form and a clear missing state, average elixir and 4-card cycle, an archetype read from the
cards (rules written for this app), parsing a pasted copy-deck link, custom decks and favourites saved on this PC,
and which local models a deck can be played by. Nothing here touches the game.
"""
import json
import re
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CARD_ART = ROOT / "assets" / "royale" / "cards"
STORE = Path.home() / ".CoC_Bot" / "royale_decks.json"
FORM_SUFFIX = {"": "", "evo": "_ev1", "ev1": "_ev1", "ev2": "_ev2", "hero": "_hero"}

_lock = threading.Lock()


def key(name):
    """Any spelling of a card -> one key: 'Hog Rider', 'hog-rider', 'hog_rider' -> 'hogrider'."""
    base = str(name or "").split(":")[0]
    base = re.sub(r"[-_](ev[12]|evo|hero)$", "", base.strip().lower())
    return "".join(ch for ch in base if ch.isalnum())


def form_of(name):
    """'cannon:evo' / 'cannon-ev1' / 'cannon_hero' -> 'evo' / 'evo' / 'hero'; '' for the base card."""
    text = str(name or "").lower()
    if ":" in text:
        tail = text.split(":", 1)[1]
        return "hero" if "hero" in tail else "evo" if tail.startswith("ev") else ""
    m = re.search(r"[-_](ev[12]|evo|hero)$", text)
    if not m:
        return ""
    return "hero" if m.group(1) == "hero" else "evo"


def _brain_cards():
    from royale.brain import cards_db
    return cards_db() or {}


def card(name):
    """Facts of one card (None when the card knowledge base has no such card)."""
    from royale import card_intel
    row = card_intel.get(name)
    if not row:
        return None
    extra = _brain_cards().get(row.get("vision_name") or "", {})
    return {"key": row["key"], "name": row["name"], "id": row["id"],
            "cost": int(row["cost"]) if isinstance(row.get("cost"), float) and row["cost"].is_integer()
            else row.get("cost"),
            "kind": row.get("kind"), "rarity": row.get("rarity"), "air": extra.get("air"),
            "hits_air": row.get("attacks_air") if row.get("attacks_air") is not None else extra.get("hits_air"),
            "buildings_only": extra.get("buildings_only"), "form": form_of(name), "playable": row.get("playable"),
            "has_evo": any(f["variant"] == "evo" for f in card_intel.forms(name)),
            "has_hero": any(f["variant"] == "hero" for f in card_intel.forms(name)),
            "file": row.get("vision_name")}


def picture(name):
    """(path or None, form shown). The form's own picture when the app has it, else the base card's picture.

    None means no picture: the caller shows a plain placeholder with the card's name, never another card's art.
    """
    c = card(name)
    if not c or not c["file"]:
        return None, ""
    stem, form = c["file"], form_of(name)
    for f in ([form] if form else []) + [""]:
        path = CARD_ART / f"{stem}{FORM_SUFFIX.get(f, '')}.jpg"
        if path.exists():
            return path, f
    return None, ""


def average_elixir(cards):
    costs = [c["cost"] for c in (card(n) for n in cards) if c and isinstance(c.get("cost"), (int, float))]
    return round(sum(costs) / len(costs), 1) if costs else None


def cycle_cost(cards):
    """Elixir of the four cheapest cards: what it costs to see a card again."""
    costs = sorted(c["cost"] for c in (card(n) for n in cards) if c and isinstance(c.get("cost"), (int, float)))
    return sum(costs[:4]) if len(costs) >= 4 else None


WIN_CONDITIONS = {
    "hogrider": "Hog", "ramrider": "Ram", "battleram": "Ram", "royalgiant": "Royal Giant", "giant": "Giant",
    "golem": "Golem", "lavahound": "LavaLoon", "balloon": "Balloon", "goblinbarrel": "Bait", "miner": "Miner",
    "graveyard": "Graveyard", "xbow": "X-Bow", "mortar": "Mortar", "pekka": "P.E.K.K.A", "megaknight": "Mega Knight",
    "electrogiant": "E-Giant", "goblingiant": "Goblin Giant", "elixirgolem": "Elixir Golem", "royalhogs": "Hogs",
    "wallbreakers": "Wall Breakers", "threemusketeers": "3M", "sparky": "Sparky", "goblindrill": "Drill",
    "skeletonbarrel": "Skeleton Barrel", "miniongiant": "Minion Giant", "runegiant": "Rune Giant",
    "giantbuffer": "Rune Giant", "furnace": "Furnace", "royalrecruits": "Recruits",
}


def archetype(cards):
    """(archetype, win condition) from the cards alone. The rules are this app's own:

    siege: X-Bow or Mortar; beatdown: average elixir >= 4.0 with a tank; cycle: average elixir <= 3.0;
    bait: Goblin Barrel with another bait card; control: anything else that has a building or two spells;
    else midrange.
    """
    keys = [key(c) for c in cards]
    avg = average_elixir(cards) or 0
    wins = [WIN_CONDITIONS[k] for k in keys if k in WIN_CONDITIONS]
    kinds = [(card(c) or {}).get("kind") for c in cards]
    tanks = {"golem", "giant", "lavahound", "electrogiant", "goblingiant", "royalgiant", "pekka", "megaknight",
             "elixirgolem", "miniongiant", "runegiant"}
    if {"xbow", "mortar"} & set(keys):
        name = "Siege"
        wins = ["X-Bow" if "xbow" in keys else "Mortar"]
    elif "goblinbarrel" in keys and {"princess", "goblingang", "dartgoblin", "skeletonarmy", "goblinhut",
                                       "speargoblins", "rascals", "goblins"} & set(keys):
        name = "Bait"
    elif avg >= 4.0 and tanks & set(keys):
        name = "Beatdown"
    elif avg and avg <= 3.0:
        name = "Cycle"
    elif kinds.count("building") >= 1 or kinds.count("spell") >= 2:
        name = "Control"
    else:
        name = "Midrange"
    return name, (wins[0] if wins else None)


def describe(cards, name=None, source=None, deck_id=None, **extra):
    """One deck as the app shows it."""
    cards = list(cards)
    found = [card(c) for c in cards]
    kind, win = archetype(cards)
    ids = [c.get("id") if c else None for c in found]
    link = None
    if len(cards) == 8 and all(ids):
        from royale.deck_pick import deck_link
        link = deck_link(ids, scheme=False)
    return dict({"id": deck_id or "cards:" + "+".join(sorted(key(c) + (":" + form_of(c) if form_of(c) else "")
                                                         for c in cards)),
                 "name": name or (f"{win} {kind} {average_elixir(cards)}" if win else
                                  " · ".join((c or {}).get("name", str(n)) for c, n in zip(found[:2], cards[:2]))),
                 "cards": cards, "card_ids": ids, "unknown_cards": [n for n, c in zip(cards, found) if not c],
                 "average_elixir": average_elixir(cards), "cycle": cycle_cost(cards),
                 "archetype": kind, "win_condition": win, "source": source or "custom", "copy_url": link}, **extra)


def parse_link(text):
    """Cards of a pasted copy-deck link or a list of card ids -> list of card keys, or raises ValueError."""
    m = re.search(r"deck=([0-9;%3Bb]+)", str(text or ""))
    raw = m.group(1).replace("%3B", ";").replace("%3b", ";") if m else str(text or "")
    ids = [int(x) for x in re.findall(r"\d{8}", raw)]
    if len(ids) != 8 or len(set(ids)) != 8:
        raise ValueError("a deck link holds 8 different card ids (26xxxxxx / 27xxxxxx / 28xxxxxx)")
    from royale import card_intel
    by_id = {r["id"]: r["key"] for r in card_intel.cards(playable=False)}
    try:
        from royale.deck_catalog import EXTRA_CARD_IDS
        by_id.update({v: k for k, v in EXTRA_CARD_IDS.items()})
    except ImportError:
        pass
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise ValueError("cards this app does not know yet: " + ", ".join(map(str, missing)))
    return [by_id[i] for i in ids]


# --- custom decks and favourites -------------------------------------------------------------------------------

def _load():
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
        return {"custom": list(data.get("custom", [])), "favorites": list(data.get("favorites", [])),
                "active": data.get("active")}
    except (OSError, ValueError):
        return {"custom": [], "favorites": []}


def _save(data):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(STORE)


def active():
    deck = _load().get("active")
    return deck if isinstance(deck, dict) and len(deck.get("cards") or ()) == 8 else None


def _selection(deck, model=None):
    return {**{key: deck[key] for key in ("id", "name", "cards")}, "model": model}


def select(deck, model=None):
    with _lock:
        data = _load()
        data["active"] = _selection(deck, model)
        _save(data)


def save_custom(name, cards, *, activate=False):
    cards = list(cards)
    if len(cards) != 8 or len({key(c) for c in cards}) != 8:
        raise ValueError("a deck has 8 different cards")
    unknown = [c for c in cards if not card(c)]
    if unknown:
        raise ValueError("unknown cards: " + ", ".join(unknown))
    deck = describe(cards, name=name.strip() or None, source="custom")
    with _lock:
        data = _load()
        ordered = tuple((key(c), form_of(c)) for c in cards)
        existing = next((d for d in data["custom"]
                         if tuple((key(c), form_of(c)) for c in d["cards"]) == ordered), None)
        deck["id"] = existing["id"] if existing else "preset:" + "+".join(
            name + (":" + form if form else "") for name, form in ordered)
        data["custom"] = [d for d in data["custom"] if d.get("id") != deck["id"]] + [
            {"id": deck["id"], "name": deck["name"], "cards": cards, "saved": time.time()}]
        if activate:
            data["active"] = _selection(deck)
        _save(data)
    return deck


def delete_custom(deck_id):
    with _lock:
        data = _load()
        data["custom"] = [d for d in data["custom"] if d.get("id") != deck_id]
        data["favorites"] = [f for f in data["favorites"] if f != deck_id]
        if (data.get("active") or {}).get("id") == deck_id:
            data["active"] = None
        _save(data)


def set_favorite(deck_id, on=True):
    with _lock:
        data = _load()
        fav = [f for f in data["favorites"] if f != deck_id]
        data["favorites"] = fav + ([deck_id] if on else [])
        _save(data)


def favorites():
    return set(_load()["favorites"])


# --- every deck ------------------------------------------------------------------------------------------------

def model_decks():
    """Decks the local AI models play, with the models that play each one."""
    out = {}
    try:
        from royale import deck_catalog, model_manager
        catalogue = deck_catalog.page(limit=10 ** 6)["items"]
        for m in model_manager.models():
            if m.mode == "crforge":                  # CRForge networks list every deck the simulator knows
                continue
            for d in model_manager.compatible_decks(m, catalogue) or []:
                entry = describe(d["cards"], name=d["name"], source="model")
                out.setdefault(entry["id"], entry).setdefault("models", []).append(m.name)
    except Exception as e:                       # the library still lists the other sources; it says why
        return [], f"model decks unavailable: {type(e).__name__}: {e}"
    return list(out.values()), None


_CACHE = {"at": 0.0, "decks": None, "notes": None}


def composition(cards):
    """The identity of a deck: its 8 cards with their forms ('knight:hero'), order ignored."""
    return tuple(sorted(key(c) + (":" + form_of(c) if form_of(c) else "") for c in cards))


# Crownlab 8.0: the old prebuilt decks (meta set, featured links, pro-replay catalogue) are ARCHIVED: kept unchanged
# and still read (source="archived" lists them, the forms registry and evidence still use them), but not in the active
# list. Active sources: decks the models were trained on, simulation decks (CRForge / FirstLight), the user's own.
ARCHIVED = ("meta", "featured", "archive")
LABELS = ("Trained", "Compatible", "Simulation", "Custom", "Untested")


def label(d):
    """One honest word for a deck: Trained (a model was trained on it), Custom, Compatible (a model can play it),
    Simulation (a CRForge / FirstLight deck), else Untested. No win rate is implied by any of them."""
    from royale.deck_support import EXPERIMENTAL, FULL
    if d.get("models"):
        return "Trained"
    if d["source"] == "custom":
        return "Custom"
    if (d.get("support") or {}).get("level") in (FULL, EXPERIMENTAL) or d.get("sim_models"):
        return "Compatible"
    if d["source"] == "simulation":
        return "Simulation"
    return "Untested"


def all_decks(query="", source=None, max_age=300):
    """Every deck: the models' decks first, custom decks, then the catalogue. -> (decks, notes).

    The sources are read once and kept max_age seconds (reading them takes seconds); a custom deck or favourite
    saved through this module is seen at once."""
    with _lock:
        if _CACHE["decks"] is None or time.time() - _CACHE["at"] > max_age:
            _CACHE["decks"], _CACHE["notes"] = _read_all()
            _CACHE["at"] = time.time()
        base, notes = _CACHE["decks"], list(_CACHE["notes"])
    from royale import deck_support
    custom = [describe(d["cards"], name=d["name"], source="custom", deck_id=d["id"],
                       support=deck_support.support(d["cards"], d["id"]), variants=1) for d in _load()["custom"]]
    fav = favorites()
    model_ids = {frozenset(key(c) for c in d["cards"]): d["models"] for d in base if d.get("models")}
    # one row per composition (8 cards with their forms): a model's deck, then custom, meta, featured, archive.
    # A different evolution / hero arrangement of the same cards is a different deck and stays.
    order = {"model": 0, "custom": 1, "simulation": 2, "meta": 3, "featured": 4, "archive": 5}
    seen, out, first = set(), [], {}
    for d in sorted([x for x in base if x["source"] == "model"] + custom + [x for x in base if x["source"] != "model"],
                    key=lambda x: order.get(x["source"], 5)):
        # the active list and the archive each keep their own row: an archived meta deck with the cards of an active
        # simulation deck is not lost from the archive
        comp = (composition(d["cards"]), d["source"] in ARCHIVED)
        if d["id"] in seen or (comp in first and d["source"] != "custom"):
            if comp in first and d["source"] not in first[comp]["also_in"] and d["source"] != first[comp]["source"]:
                first[comp]["also_in"].append(d["source"])
            continue
        seen.add(d["id"])
        d = dict(d, favorite=d["id"] in fav, also_in=[])
        first.setdefault(comp, d)
        d["models"] = d.get("models") or model_ids.get(frozenset(key(c) for c in d["cards"]), [])
        out.append(d)
    for d in out:
        d["label"] = label(d)
    if source == "archived":
        out = [d for d in out if d["source"] in ARCHIVED]
    elif source not in ("everything", *ARCHIVED):         # an archived source asked for by name is still read
        out = [d for d in out if d["source"] not in ARCHIVED]
    q = (query or "").casefold().strip()
    if q:
        out = [d for d in out if q in d["name"].casefold() or q in d["archetype"].casefold()
               or any(q in str(c).casefold() for c in d["cards"])]
    if source == "favorites":
        out = [d for d in out if d["favorite"]]
    elif source == "supported":
        from royale.deck_support import EXPERIMENTAL, FULL
        out = [d for d in out if d["support"]["level"] in (FULL, EXPERIMENTAL)]
    elif source in LABELS:
        out = [d for d in out if d["label"] == source]
    elif source and source not in ("archived", "everything"):
        out = [d for d in out if d["source"] == source]
    return out, notes


def _read_all():
    notes = []
    decks, why = model_decks()
    if why:
        notes.append(why)
    try:
        from royale import deck_catalog
        for row in deck_catalog.page(limit=500)["items"]:
            src = "featured" if str(row.get("source", "")).startswith("http") else "archive"
            decks.append(describe(row["cards"], name=row["name"], source=src, link_source=row.get("source"),
                                  deck_id=row["id"], games=row.get("games"), win_rate=row.get("win_rate")))
    except Exception as e:
        notes.append(f"catalogue unavailable: {type(e).__name__}: {e}")
    try:                                          # the decks CRForge / FirstLight play here
        from royale import bridge
        hog = None
        for name, cards in bridge.decks().items():
            entry = describe(list(cards), name=bridge.deck_title(name), source="simulation", sim_key=name)
            if name == "hog":
                hog = entry
            decks.append(entry)
        if hog is not None:                       # the FirstLight Hog 2.6 specialists play this one deck
            hog["sim_models"] = ["FirstLight V4 Hog 2.6 Specialist 1", "FirstLight V4 Hog 2.6 Specialist 2",
                                 "RoyaleFish Hog 2.6 v1881"]
    except Exception as e:
        notes.append(f"simulation decks unavailable: {type(e).__name__}: {e}")
    meta = ROOT / "assets" / "royale" / "decks" / "meta_decks.json"
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
        for row in data["decks"]:
            if not row["problems"]:
                decks.append(describe(row["cards"], source="meta", deck_id=row["id"], notes=row["notes"],
                                      game_version=data["game_version"]))
    except (OSError, ValueError, KeyError) as e:
        notes.append(f"meta deck set unavailable: {type(e).__name__}: {e}")
    from royale import deck_support
    variants = {}
    for d in decks:
        variants.setdefault(frozenset(key(c) for c in d["cards"]), []).append(d["id"])
    for d in decks:
        d["support"] = deck_support.support(d["cards"], d["id"])
        d["variants"] = len(variants[frozenset(key(c) for c in d["cards"])])
        d.setdefault("game_version", None)
    return decks, notes
