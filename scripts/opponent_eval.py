"""Measures royale.abi.deck_guess against pro.json's guess (OpponentModel.unseen_guess), leave-one-out.

  python scripts/opponent_eval.py OUT.json [--orders 3]

Every deck of the meta set is the opponent once; it is taken out of the library (every variant with the same eight
base cards), its cards are revealed in `--orders` seeded random orders, and after 2, 3, 4 and 5 cards seen each method
names the cards still hidden (as many as are hidden). Reported per number seen: the share of those names that are in
the deck (precision), how often the top archetype is the deck's own, and how often the library had a fit at all.
"combined" takes deck_guess's names first and fills the rest from pro.json (when few or no library decks fit). Offline: no battle, no game.
"""
import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--orders", type=int, default=3)
    a = ap.parse_args()
    from royale import deck_library, pro
    from royale.abi import deck_guess
    from royale.card_intel import key
    meta = json.loads((ROOT / "assets/royale/decks/meta_decks.json").read_text(encoding="utf-8"))["decks"]
    truths = {}
    for d in meta:
        if not d["problems"]:
            truths.setdefault(frozenset(key(c) for c in d["cards"]), d["cards"])
    res = {n: {"guess": [], "pro": [], "combined": [], "arch": [], "fit": []} for n in (2, 3, 4, 5)}
    for base, cards in truths.items():
        arch = deck_library.archetype(cards)[0]
        for order in range(a.orders):
            seq = sorted(base)
            random.Random(f"{sorted(base)}/{order}").shuffle(seq)
            for n in res:
                seen, hidden = seq[:n], base - set(seq[:n])
                odds = deck_guess.card_odds(seen, exclude=base)
                mine = list(odds)[:len(hidden)]
                theirs = [c for c, p in pro.predict_deck(seen, k=24) if c not in seen][:len(hidden)]
                fitted = deck_guess.fit(seen, exclude=base) > 0
                comb = (mine + [c for c, p in pro.predict_deck(seen, k=24)
                                if c not in seen and c not in mine])[:len(hidden)]
                r = res[n]
                r["guess"].append(len(set(mine) & hidden) / len(hidden))
                r["pro"].append(len(set(theirs) & hidden) / len(hidden))
                r["combined"].append(len(set(comb) & hidden) / len(hidden))
                arches = deck_guess.archetypes(seen, exclude=base)
                r["arch"].append(bool(arches) and next(iter(arches)) == arch)
                r["fit"].append(fitted)
    summary = {"decks": len(truths), "orders": a.orders, "library": len(deck_guess.library())}
    for n, r in res.items():
        m = lambda v: round(sum(v) / len(v), 3)
        summary[f"seen_{n}"] = {"precision_deck_guess": m(r["guess"]), "precision_pro_json": m(r["pro"]),
                                "precision_combined": m(r["combined"]), "archetype_top1": m(r["arch"]),
                                "library_fit_share": m(r["fit"]), "n": len(r["fit"])}
    Path(a.out).write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
