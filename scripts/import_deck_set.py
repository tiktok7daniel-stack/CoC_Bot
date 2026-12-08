"""Imports a list of deck compositions into assets/royale/decks/meta_decks.json.

  python scripts/import_deck_set.py <showcase-decks.json>

What is taken: each deck's eight card ids and which slot is played as the evolution (1) or the hero (2): facts of
the game, nothing else. Names, ranks, notes and the simulator win rates of the source are NOT copied: the name,
archetype, win condition and every statistic the app shows are this app's own (deck_library, deck_eval).
Every deck is checked against the card knowledge base (royale.card_intel): an unknown id or a repeated card is a
"problem" (the deck is kept out of play); a form the 16.635 data does not have (it may be newer: CRForge 17.456 has
hero rows for most cards) or a slot mix this app cannot verify is a "note" (the deck stays, marked not verified).
"""
import hashlib
import json
import sys
from pathlib import Path

HERO_ROWS = Path("C:/AI/crforge-cache/tables/17.456.261209/spells_hero_form.json")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "assets" / "royale" / "decks" / "meta_decks.json"


def main(path):
    from royale import card_intel
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    decks, seen = [], set()
    newer_heroes = set()
    if HERO_ROWS.exists():
        newer_heroes = {card_intel.key(n.rsplit("_hero", 1)[0]) for n in json.loads(HERO_ROWS.read_text(
            encoding="utf-8"))["rows"]}
    for d in raw["decks"]:
        ids, slots = [int(i) for i in d["ids"]], list(d.get("slots") or [0] * 8)
        cards, problems, notes = [], [], []
        for cid, slot in zip(ids, slots):
            row = card_intel.by_id(cid)
            if not row:
                problems.append(f"unknown card id {cid}")
                cards.append(str(cid))
                continue
            form = {1: "evo", 2: "hero"}.get(slot, "")
            if form == "evo" and not row.get("evolution"):
                notes.append(f"{row['name']}: no evolution in the {card_intel.meta()['version']} data")
            if form == "hero" and not row.get("hero"):
                newer = card_intel.key(row["internal"]) in newer_heroes
                notes.append(f"{row['name']}: no hero form in the {card_intel.meta()['version']} data"
                             + (" (a hero row exists in CRForge 17.456)" if newer else ""))
            cards.append(row["key"] + (":" + form if form else ""))
        if len(set(ids)) != 8:
            problems.append("a deck holds 8 different cards")
        evo, hero = slots.count(1), slots.count(2)
        if evo + hero > 3 or evo > 2 or hero > 2:
            problems.append(f"{evo} evolutions / {hero} heroes is more than a deck may hold")
        elif hero > 1:
            notes.append(f"{evo} evolution(s) with {hero} heroes: slot rule not verified by this app")
        deck_id = "meta:" + hashlib.sha1(",".join(f"{i}/{s}" for i, s in zip(ids, slots)).encode()).hexdigest()[:12]
        if deck_id in seen:
            continue
        seen.add(deck_id)
        decks.append({"id": deck_id, "cards": cards, "card_ids": ids, "slots": slots,
                      "base": "+".join(str(i) for i in sorted(ids)), "problems": problems, "notes": notes})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out = {"version": 1, "game_version": card_intel.meta()["version"],
           "source": "deck compositions (card ids and evolution / hero slots) of a public meta list as shipped in "
                     "a third-party app's showcase file; only the compositions are kept, none of its results",
           "source_file_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16],
           "count": len(decks), "unique_base_decks": len({d["base"] for d in decks}),
           "with_evolution": sum(1 for d in decks if 1 in d["slots"]),
           "with_hero": sum(1 for d in decks if 2 in d["slots"]),
           "with_problems": sum(1 for d in decks if d["problems"]),
           "with_notes": sum(1 for d in decks if d["notes"]), "decks": decks}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print({k: v for k, v in out.items() if k != "decks"})


if __name__ == "__main__":
    main(sys.argv[1])
