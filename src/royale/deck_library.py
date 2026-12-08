"""One deck library for the app: every deck source, custom decks, favourites, card pictures and deck facts.

It adds what the app lacked and repeats nothing that exists:

- decks the AI models play come from ``royale.model_manager`` (``models()``, ``compatible_decks``);
- the catalogue (featured deck and the IL_Replay archive) comes from ``royale.deck_catalog``;
- card facts (id, cost, kind, rarity) come from ``assets/royale/cards.json`` (``royale.brain.cards_db``);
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


def _cards():
    from royale.brain import cards_db
    return {key(n): dict(c, file=n) for n, c in (cards_db() or {}).items()}


def card(name):
    """Facts of one card (None when the card is not in the app's card table)."""
    c = _cards().get(key(name))
    if not c:
        return None
    return {"key": key(name), "name": c["file"].replace("_", " ").title(), "id": c.get("id"), "cost": c.get("cost"),
            "kind": c.get("kind"), "rarity": c.get("rarity"), "air": c.get("air"), "hits_air": c.get("hits_air"),
            "buildings_only": c.get("buildings_only"), "form": form_of(name)}


def picture(name):
    """(path or None, form shown). The form's own picture when the app has it, else the base card's picture.

    None means no picture: the caller shows a plain placeholder with the card's name, never another card's art.
    """
    c = _cards().get(key(name))
    if not c:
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
    "skeletonbarrel": "Skeleton Barrel", "miniongiant": "Giant", "runegiant": "Giant",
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
                 "name": name or " · ".join((c or {}).get("name", str(n)) for c, n in zip(found[:2], cards[:2])),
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
    by_id = {c.get("id"): k for k, c in _cards().items() if c.get("id")}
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
        return {"custom": list(data.get("custom", [])), "favorites": list(data.get("favorites", []))}
    except (OSError, ValueError):
        return {"custom": [], "favorites": []}


def _save(data):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(STORE)


def save_custom(name, cards):
    cards = list(cards)
    if len(cards) != 8 or len({key(c) for c in cards}) != 8:
        raise ValueError("a deck has 8 different cards")
    unknown = [c for c in cards if not card(c)]
    if unknown:
        raise ValueError("unknown cards: " + ", ".join(unknown))
    deck = describe(cards, name=name.strip() or None, source="custom")
    with _lock:
        data = _load()
        data["custom"] = [d for d in data["custom"] if d.get("id") != deck["id"]] + [
            {"id": deck["id"], "name": deck["name"], "cards": cards, "saved": time.time()}]
        _save(data)
    return deck


def delete_custom(deck_id):
    with _lock:
        data = _load()
        data["custom"] = [d for d in data["custom"] if d.get("id") != deck_id]
        data["favorites"] = [f for f in data["favorites"] if f != deck_id]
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


def all_decks(query="", source=None, max_age=300):
    """Every deck: the models' decks first, custom decks, then the catalogue. -> (decks, notes).

    The sources are read once and kept max_age seconds (reading them takes seconds); a custom deck or favourite
    saved through this module is seen at once."""
    with _lock:
        if _CACHE["decks"] is None or time.time() - _CACHE["at"] > max_age:
            _CACHE["decks"], _CACHE["notes"] = _read_all()
            _CACHE["at"] = time.time()
        base, notes = _CACHE["decks"], list(_CACHE["notes"])
    custom = [describe(d["cards"], name=d["name"], source="custom", deck_id=d["id"]) for d in _load()["custom"]]
    fav = favorites()
    model_ids = {frozenset(key(c) for c in d["cards"]): d["models"] for d in base if d.get("models")}
    seen, out = set(), []
    for d in [x for x in base if x["source"] == "model"] + custom + [x for x in base if x["source"] != "model"]:
        if d["id"] in seen:
            continue
        seen.add(d["id"])
        d = dict(d, favorite=d["id"] in fav)
        d["models"] = d.get("models") or model_ids.get(frozenset(key(c) for c in d["cards"]), [])
        out.append(d)
    q = (query or "").casefold().strip()
    if q:
        out = [d for d in out if q in d["name"].casefold() or q in d["archetype"].casefold()
               or any(q in str(c).casefold() for c in d["cards"])]
    if source == "favorites":
        out = [d for d in out if d["favorite"]]
    elif source == "supported":
        out = [d for d in out if d["models"]]
    elif source:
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
    return decks, notes
