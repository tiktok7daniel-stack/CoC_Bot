"""The app's one card knowledge base: ``assets/royale/card_intel.json`` (built by ``scripts/build_card_intel.py``).

Every system that needs a card fact (deck library, card database page, projectile and spell intelligence, opponent
deck guesses) reads it here, so they all see the same numbers. The table is version-aware: ``version`` is the game
data it was built from, ``checked_against`` the newer CRForge tables it was compared with; a cost the newer version
changed is kept at the newer value with both in ``cost_by_version``; every disagreement between sources is in
``conflicts()`` with the value kept and why.

Lookups accept any spelling: the app's key ("dart_goblin"), the game's internal name ("BlowdartGoblin"), the display
name ("Dart Goblin"), a form suffix ("dart_goblin:evo", "knight-ev1", "archer_queen_hero"), or the card id.
"""
import json
import re
import threading
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "assets" / "royale" / "card_intel.json"
_lock = threading.Lock()
_data = None


def key(name):
    base = str(name or "").split(":")[0]
    base = re.sub(r"[-_](ev[12]|evo|hero)$", "", base.strip().lower())
    return "".join(ch for ch in base if ch.isalnum())


def _load():
    global _data
    with _lock:
        if _data is None:
            if not PATH.exists():
                raise FileNotFoundError(f"card knowledge base missing: {PATH} (run scripts/build_card_intel.py)")
            raw = json.loads(PATH.read_text(encoding="utf-8-sig"))
            index, by_id = {}, {}
            for row in raw["cards"].values():
                by_id[int(row["id"])] = row
                for alias in (row["key"], row["internal"], row["name"], row.get("vision_name")):
                    if alias:
                        index.setdefault(key(alias), row)
            _data = (raw, index, by_id)
        return _data


def get(name):
    """The card's row (a dict; do not change it), or None when the knowledge base has no such card."""
    if isinstance(name, int) or (isinstance(name, str) and name.isdigit()):
        return _load()[2].get(int(name))
    return _load()[1].get(key(name))


def by_id(card_id):
    return _load()[2].get(int(card_id))


def cards(playable=True):
    """Every card (only those the game shows, by default), sorted by name."""
    rows = _load()[0]["cards"].values()
    return sorted((r for r in rows if r.get("playable") or not playable), key=lambda r: r["name"])


def cost(name):
    row = get(name)
    return row.get("cost") if row else None


def conflicts():
    return list(_load()[0].get("conflicts") or ())


def meta():
    raw = _load()[0]
    return {"version": raw.get("version"), "checked_against": raw.get("checked_against"),
            "sources": raw.get("sources"), "count": raw.get("count"),
            "playable": sum(1 for r in raw["cards"].values() if r.get("playable")),
            "conflicts": len(raw.get("conflicts") or ())}


# ------------------------------------------------------------------------------------------------ forms and deck rules
# Observed in the 184 meta decks (game data 16.635.1): up to 2 evolutions, up to 2 heroes, up to 3 of them together.
# INFERRED from real decks, not an official rule; check_deck() reports it as such.
DECK_RULES = {"cards": 8, "evo_max": 2, "hero_max": 2, "special_max": 3,
              "source": "inferred from the 184 meta decks (16.635.1 era); not an official rule"}
META_DECKS = PATH.parent / "decks" / "meta_decks.json"
_seen = None


def _forms_in_meta():
    """{(card key, form)} used by real meta decks: a form newer than the card data still shows up here."""
    global _seen
    if _seen is None:
        seen = set()
        try:
            for d in json.loads(META_DECKS.read_text(encoding="utf-8")).get("decks") or []:
                for c in d.get("cards") or []:
                    if ":" in c:
                        seen.add((key(c), c.split(":", 1)[1]))
        except (OSError, ValueError):
            seen = set()
        _seen = seen
    return _seen


FORMS_PATH = PATH.parent / "card_forms.json"
_registry = None


def _forms_registry():
    """assets/royale/card_forms.json (scripts/build_card_forms.py): the forms of each card with their evidence."""
    global _registry
    if _registry is None:
        try:
            _registry = json.loads(FORMS_PATH.read_text(encoding="utf-8")).get("cards") or {}
        except (OSError, ValueError):
            _registry = {}
    return _registry


def forms(name):
    """The forms one card has: [{"variant", "verified", "why", ...}], base first.

    From assets/royale/card_forms.json when it lists the card: a form is "verified" only when the game files have it
    as a real card AND public decks or published art use it ("release": "confirmed"); otherwise it is listed with
    verified=False ("unverified": shown, marked, never used for automatic play). Each row also says, separately, the
    art ("original" / "unavailable" / "capture" / "missing"), vision support and the evidence. A Champion's ability
    is part of the card, never a hero form.
    Without the registry: the card data's own forms, and forms seen only in meta decks as unverified.
    """
    row = get(name)
    if not row:
        return []
    k = row["key"]
    reg = _forms_registry().get(k)
    if reg:
        return [dict(f, verified=f["release"] == "confirmed") for f in reg["forms"]]
    out = [{"variant": "base", "verified": True, "why": ""}]
    if row.get("evolution"):
        out.append({"variant": "evo", "verified": True, "why": f"evolution in the {meta()['version']} data"})
    elif (k, "evo") in _forms_in_meta():
        out.append({"variant": "evo", "verified": False, "why": f"used in meta decks; not in the {meta()['version']} data"})
    if row.get("hero") and row.get("rarity") != "Champion":
        out.append({"variant": "hero", "verified": True, "why": f"hero form in the {meta()['version']} data"})
    elif (k, "hero") in _forms_in_meta() and row.get("rarity") != "Champion":
        out.append({"variant": "hero", "verified": False, "why": f"used in meta decks; not in the {meta()['version']} data"})
    return out


def check_deck(cards_):
    """Problems (block) and notes (allowed, said) of 8 card names with forms ('knight:hero')."""
    problems, notes = [], []
    keys = [key(c) for c in cards_]
    if len(cards_) != DECK_RULES["cards"]:
        problems.append(f"a deck holds {DECK_RULES['cards']} cards ({len(cards_)} chosen)")
    if len(set(keys)) != len(keys):
        problems.append("the same card twice")
    evo = hero = 0
    for c in cards_:
        form = c.split(":", 1)[1] if ":" in c else ""
        row = get(c)
        if not row:
            problems.append(f"unknown card '{c}'")
            continue
        if form:
            have = {f["variant"]: f for f in forms(c)}
            if form not in have:
                problems.append(f"{row['name']} has no {form} form")
            elif not have[form]["verified"]:
                notes.append(f"{row['name']} {form} is unverified ({have[form]['why']}): not used for automatic play")
        evo += form == "evo"
        hero += form == "hero"
    if evo > DECK_RULES["evo_max"]:
        problems.append(f"{evo} evolutions (at most {DECK_RULES['evo_max']} seen in real decks)")
    if hero > DECK_RULES["hero_max"]:
        problems.append(f"{hero} heroes (at most {DECK_RULES['hero_max']} seen in real decks)")
    if evo + hero > DECK_RULES["special_max"]:
        problems.append(f"{evo + hero} evolution/hero cards (at most {DECK_RULES['special_max']} seen in real decks)")
    return {"problems": problems, "notes": notes, "evo": evo, "hero": hero, "rules": DECK_RULES}
