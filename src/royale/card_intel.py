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
            raw = json.loads(PATH.read_text(encoding="utf-8"))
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
